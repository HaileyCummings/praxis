-- Praxis core schema. Applied by Alembic revision 0001 as the owner role.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE organizations (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name       text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  kind       text NOT NULL CHECK (kind IN ('curated','demo','tenant')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz,
  CHECK ((kind='demo') = (expires_at IS NOT NULL))
);

CREATE TABLE users (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id       bigint NOT NULL REFERENCES organizations ON DELETE CASCADE,
  handle       text NOT NULL CHECK (length(handle) BETWEEN 1 AND 60),
  role         text NOT NULL CHECK (role IN ('admin','coach','submitter')),
  key_hash     text NOT NULL UNIQUE,          -- sha256 hex of the API key; the key itself is never stored
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, handle)
);

CREATE TABLE athletes (
  id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id bigint NOT NULL REFERENCES organizations ON DELETE CASCADE,
  name   text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  UNIQUE (org_id, id)
);

-- org_id NULL = shared curated rubric, readable by every tenant, writable by no tenant.
CREATE TABLE rubrics (
  id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id  bigint REFERENCES organizations ON DELETE CASCADE,
  domain  text NOT NULL CHECK (domain IN ('culinary','golf','track')),
  version int  NOT NULL CHECK (version > 0),
  title   text NOT NULL,
  UNIQUE NULLS NOT DISTINCT (org_id, domain, version)
);

CREATE TABLE knowledge (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id          bigint REFERENCES organizations ON DELETE CASCADE,
  rubric_id       bigint NOT NULL REFERENCES rubrics ON DELETE CASCADE,
  source_id       text   NOT NULL,                       -- stable citation id, e.g. culinary-v1#sear
  source_title    text   NOT NULL,
  source_license  text   NOT NULL,
  content         text   NOT NULL CHECK (length(content) BETWEEN 1 AND 4000),
  embedding       vector(256) NOT NULL,
  embedding_model text   NOT NULL,
  ingested_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (rubric_id, source_id)
);

CREATE TABLE submissions (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id      bigint NOT NULL REFERENCES organizations ON DELETE CASCADE,
  athlete_id  bigint,
  rubric_id   bigint NOT NULL REFERENCES rubrics,
  request_key text   NOT NULL CHECK (length(request_key) BETWEEN 8 AND 128),
  media_ref   text,
  recorded_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, request_key),
  UNIQUE (org_id, id),
  FOREIGN KEY (org_id, athlete_id) REFERENCES athletes (org_id, id) ON DELETE CASCADE
);

CREATE TABLE assessments (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id        bigint NOT NULL,
  submission_id bigint NOT NULL,
  status        text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','rejected')),
  ai_draft      jsonb NOT NULL,                 -- original machine draft; immutable (trigger below)
  final         jsonb,                          -- coach-edited result, set at review time
  abstained     boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, submission_id),
  UNIQUE (org_id, id),
  FOREIGN KEY (org_id, submission_id) REFERENCES submissions (org_id, id) ON DELETE CASCADE
);

CREATE TABLE reviews (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id        bigint NOT NULL,
  assessment_id bigint NOT NULL,
  decision      text NOT NULL CHECK (decision IN ('approved','rejected')),
  reviewer_id   bigint,
  reviewer      text NOT NULL,
  notes         text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, assessment_id),
  FOREIGN KEY (org_id, assessment_id) REFERENCES assessments (org_id, id) ON DELETE CASCADE
);

CREATE TABLE metrics (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id        bigint NOT NULL,
  assessment_id bigint NOT NULL,
  metric        text NOT NULL,
  phase         text NOT NULL DEFAULT 'unlabeled',
  value         double precision NOT NULL,
  unit          text NOT NULL,
  timestamp_ms  int  NOT NULL CHECK (timestamp_ms >= 0),
  method        text NOT NULL,
  confidence    double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  source        text NOT NULL CHECK (source IN ('measured','synthetic')),
  FOREIGN KEY (org_id, assessment_id) REFERENCES assessments (org_id, id) ON DELETE CASCADE
);

CREATE TABLE jobs (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id          bigint NOT NULL REFERENCES organizations ON DELETE CASCADE,
  kind            text NOT NULL,
  status          text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
  payload         jsonb NOT NULL DEFAULT '{}',
  result          jsonb,
  error           text,
  attempts        int NOT NULL DEFAULT 0,
  max_attempts    int NOT NULL DEFAULT 3,
  run_at          timestamptz NOT NULL DEFAULT now(),
  locked_at       timestamptz,
  idempotency_key text NOT NULL,
  UNIQUE (org_id, idempotency_key)
);

CREATE TABLE demo_sessions (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id       bigint NOT NULL UNIQUE REFERENCES organizations ON DELETE CASCADE,
  token_hash   text   NOT NULL UNIQUE,
  actions_used int    NOT NULL DEFAULT 0,
  created_at   timestamptz NOT NULL DEFAULT now()
);

-- Evidence captured from real runs (benchmarks, test runs). Written by scripts, read by the evidence page.
CREATE TABLE evidence_runs (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind        text NOT NULL,
  environment jsonb NOT NULL,
  result      jsonb NOT NULL,
  recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX submissions_history ON submissions (org_id, athlete_id, recorded_at DESC);
CREATE INDEX metrics_assessment  ON metrics (org_id, assessment_id);
CREATE INDEX jobs_claim          ON jobs (run_at) WHERE status = 'queued';
CREATE INDEX demo_expiry         ON organizations (expires_at) WHERE kind = 'demo';
CREATE INDEX knowledge_hnsw      ON knowledge USING hnsw (embedding vector_cosine_ops);

-- The machine draft is evidence. Nobody (including the application) may change it after insert.
CREATE FUNCTION forbid_ai_draft_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.ai_draft IS DISTINCT FROM OLD.ai_draft THEN
    RAISE EXCEPTION 'ai_draft is immutable' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER assessments_ai_draft_immutable BEFORE UPDATE ON assessments
  FOR EACH ROW EXECUTE FUNCTION forbid_ai_draft_change();

-- A review row must agree with the assessment it finalizes, in the same transaction.
CREATE FUNCTION review_must_match() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text;
BEGIN
  SELECT status INTO s FROM assessments WHERE org_id = NEW.org_id AND id = NEW.assessment_id;
  IF s IS DISTINCT FROM NEW.decision THEN
    RAISE EXCEPTION 'review decision % does not match assessment status %', NEW.decision, s
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER reviews_match AFTER INSERT ON reviews
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION review_must_match();

-- Row level security -------------------------------------------------------------
-- The request sets app.org_id with set_config(..., is_local => true) inside its transaction.
-- FORCE makes the policy bind the table owner too, so a deployment that only has one
-- database user is still tenant-isolated. (Superusers always bypass RLS; Render's
-- free tier does not hand out a superuser.)
CREATE FUNCTION current_org() RETURNS bigint LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.org_id', true), '')::bigint $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users','athletes','submissions','assessments','reviews','metrics','jobs','demo_sessions']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = current_org()) WITH CHECK (org_id = current_org())', t);
  END LOOP;
END $$;

-- organizations: RLS (not FORCEd) limits the app role to its own row. Sandboxes are created
-- and purged only through the SECURITY DEFINER functions in 0002, never by direct INSERT.
-- Credential lookups happen before any tenant is known. They are allowed only for the single row whose
-- hash the caller already holds, passed through a transaction-local setting by the SECURITY DEFINER
-- functions in 0002. (FORCE RLS binds those functions too, so they need this explicit, narrow path.)
CREATE POLICY key_lookup ON users FOR SELECT USING (key_hash = nullif(current_setting('app.key_hash', true), ''));
CREATE POLICY token_lookup ON demo_sessions FOR ALL
  USING (token_hash = nullif(current_setting('app.token_hash', true), ''))
  WITH CHECK (token_hash = nullif(current_setting('app.token_hash', true), ''));

-- jobs is claimed across tenants by the worker (claim_job/finish_job), so it is ENABLEd but not FORCEd:
-- the non-owner runtime role is tenant-scoped by RLS; the SECURITY DEFINER worker functions are not.
ALTER TABLE jobs NO FORCE ROW LEVEL SECURITY;

ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_org ON organizations FOR SELECT USING (id = current_org());

-- rubrics / knowledge hold SHARED reference rows (org_id NULL). They are ENABLEd but deliberately not
-- FORCEd: the owner (seed/migration role) must be able to maintain shared rows, while the non-owner
-- runtime role is held to the policies below (it can read shared rows but never write them).
ALTER TABLE rubrics ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_shared_or_own ON rubrics FOR SELECT USING (org_id IS NULL OR org_id = current_org());
CREATE POLICY write_own ON rubrics FOR ALL USING (org_id = current_org()) WITH CHECK (org_id = current_org());

ALTER TABLE knowledge ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_shared_or_own ON knowledge FOR SELECT USING (org_id IS NULL OR org_id = current_org());
CREATE POLICY write_own ON knowledge FOR ALL USING (org_id = current_org()) WITH CHECK (org_id = current_org());
