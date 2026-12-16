-- Domain registry, timestamped evidence and reviewer annotations.
--
-- 1. `domains` replaces a hard-coded CHECK list on rubrics.domain. A new application domain is now one row here plus an adapter
--    in app/domains.py; the foreign key keeps rubrics from naming a domain that does not exist.
-- 2. `evidence_events` holds timestamped observations (machine-detected or written by a reviewer) next to the numeric `metrics`.
--    It is a table, not a JSON blob, so a reviewer can query "what happened at 2.2 s, in which domain, how sure was the method".
-- 3. `v_domain_measurements` joins measurements to their domain and session. security_invoker makes the view run with the
--    caller's privileges, so row-level security still applies through it.

CREATE TABLE domains (
  domain       text PRIMARY KEY CHECK (domain ~ '^[a-z][a-z0-9_]{1,30}$'),
  label        text NOT NULL,
  adapter      text NOT NULL,          -- the offline analysis adapter, for example 'pose-mediapipe'
  status       text NOT NULL CHECK (status IN ('live','planned')),
  media_kind   text NOT NULL CHECK (media_kind IN ('photo','video','none')),
  description  text NOT NULL
);

INSERT INTO domains (domain, label, adapter, status, media_kind, description) VALUES
  ('culinary',   'Culinary',   'image-opencv',             'live',    'photo', 'Plated-dish photo review with classical computer vision measurements.'),
  ('golf',       'Golf',       'pose-mediapipe',           'live',    'video', 'Swing review from preprocessed MediaPipe landmarks (2D, one camera).'),
  ('track',      'Track',      'none',                     'planned', 'none',  'Planned. Exists to show the multi-domain schema; no adapter is implemented.'),
  ('gymnastics', 'Officiate',  'pose-mediapipe',           'live',    'video', 'Evidence-assisted gymnastics review: joint angles and body alignment from preprocessed landmarks.'),
  ('automotive', 'Automotive', 'feature-tracking-opencv',  'live',    'video', 'Evidence-assisted review of a controlled vehicle test: pixel-space feature tracking from one fixed camera.');

ALTER TABLE rubrics DROP CONSTRAINT rubrics_domain_check;
ALTER TABLE rubrics ADD CONSTRAINT rubrics_domain_fk FOREIGN KEY (domain) REFERENCES domains (domain);

CREATE TABLE evidence_events (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id        bigint NOT NULL,
  assessment_id bigint NOT NULL,
  timestamp_ms  int    NOT NULL CHECK (timestamp_ms >= 0),
  kind          text   NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_]{1,59}$'),
  detail        text   NOT NULL CHECK (length(detail) BETWEEN 1 AND 600),
  method        text   NOT NULL CHECK (length(method) BETWEEN 1 AND 160),
  confidence    double precision CHECK (confidence BETWEEN 0 AND 1),
  source        text   NOT NULL CHECK (source IN ('machine','reviewer')),
  author        text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  -- A machine observation states how sure the method was; a reviewer annotation is a person's note and carries no score.
  CHECK ((source = 'machine' AND confidence IS NOT NULL) OR (source = 'reviewer' AND confidence IS NULL AND author IS NOT NULL)),
  FOREIGN KEY (org_id, assessment_id) REFERENCES assessments (org_id, id) ON DELETE CASCADE
);
CREATE INDEX evidence_events_timeline ON evidence_events (org_id, assessment_id, timestamp_ms, id);

ALTER TABLE evidence_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE evidence_events FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON evidence_events USING (org_id = current_org()) WITH CHECK (org_id = current_org());

-- Machine observations are evidence and are never edited. Reviewer annotations may be added while the assessment is a draft.
CREATE FUNCTION evidence_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    RAISE EXCEPTION 'evidence_events rows are append-only' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  IF NEW.source = 'reviewer' THEN
    SELECT status INTO s FROM assessments WHERE org_id = NEW.org_id AND id = NEW.assessment_id;
    IF s IS DISTINCT FROM 'draft' THEN
      RAISE EXCEPTION 'annotations can only be added while the assessment is a draft' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER evidence_events_append_only BEFORE INSERT OR UPDATE ON evidence_events
  FOR EACH ROW EXECUTE FUNCTION evidence_events_guard();

CREATE VIEW v_domain_measurements WITH (security_invoker = true) AS
SELECT r.domain, r.version AS rubric_version, s.id AS session_id, s.media_ref, a.id AS assessment_id, a.status AS review_status,
       m.metric, m.phase, m.timestamp_ms, m.value, m.unit, m.confidence, m.method, m.source
FROM metrics m
JOIN assessments a ON a.org_id = m.org_id AND a.id = m.assessment_id
JOIN submissions s ON s.org_id = a.org_id AND s.id = a.submission_id
JOIN rubrics r     ON r.id = s.rubric_id;

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='praxis_app') THEN
    GRANT SELECT ON domains TO praxis_app;
    GRANT SELECT, INSERT ON evidence_events TO praxis_app;
    GRANT SELECT ON v_domain_measurements TO praxis_app;
    GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO praxis_app;
  END IF;
END $$;
