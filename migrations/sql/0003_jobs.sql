-- Durable job queue primitives. SECURITY DEFINER because a worker must claim across tenants;
-- the work itself then runs inside the claimed job's own tenant context.
CREATE FUNCTION claim_job(p_stale interval DEFAULT '5 minutes') RETURNS SETOF jobs
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  -- Lock the row in a CTE (SKIP LOCKED), then update it by primary key. This is the conservative form:
  -- the single-statement UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED) can in theory return no
  -- row under READ COMMITTED when a concurrent claimer wins the same row. That was suspected during this
  -- build and then tested (scripts/claim_race_experiment.py): it did NOT reproduce (0/30 trials either way),
  -- so this form is kept as a precaution, not as a fix. See docs/ENGINEERING_JOURNAL.md.
  WITH next AS (
    SELECT id FROM jobs
    WHERE (status = 'queued' AND run_at <= now())
       OR (status = 'running' AND locked_at < now() - p_stale AND attempts < max_attempts)
    ORDER BY run_at, id
    FOR UPDATE SKIP LOCKED LIMIT 1)
  UPDATE jobs j SET status = 'running', attempts = j.attempts + 1, locked_at = now()
  FROM next WHERE j.id = next.id
  RETURNING j.*;
$$;

-- Success, or failure with exponential backoff until max_attempts, then terminal 'failed'.
CREATE FUNCTION finish_job(p_id bigint, p_ok boolean, p_result jsonb, p_error text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE jobs SET
    status    = CASE WHEN p_ok THEN 'done' WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
    result    = CASE WHEN p_ok THEN p_result ELSE result END,
    error     = CASE WHEN p_ok THEN NULL ELSE left(p_error, 500) END,
    run_at    = CASE WHEN p_ok THEN run_at ELSE now() + make_interval(secs => 2 ^ attempts) END,
    locked_at = NULL
  WHERE id = p_id;
$$;
REVOKE ALL ON FUNCTION claim_job(interval), finish_job(bigint,boolean,jsonb,text) FROM PUBLIC;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='praxis_app') THEN
    GRANT EXECUTE ON FUNCTION claim_job(interval), finish_job(bigint,boolean,jsonb,text) TO praxis_app;
  END IF;
END $$;
