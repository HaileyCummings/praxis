-- Least-privilege runtime role + sandbox lifecycle functions.
-- Role creation needs CREATEROLE; where the host (e.g. a managed free tier) refuses it, the
-- migration continues and the app runs as the owner, protected by FORCE ROW LEVEL SECURITY.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'praxis_app') THEN
    BEGIN
      CREATE ROLE praxis_app NOLOGIN NOBYPASSRLS;
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE NOTICE 'cannot create role praxis_app; runtime will use the owner role under FORCE RLS';
    END;
  END IF;
END $$;

-- Create a disposable sandbox org. Caps the number of live sandboxes (free-tier storage guard).
CREATE FUNCTION create_demo_org(p_ttl interval, p_cap int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n int; new_id bigint;
BEGIN
  DELETE FROM organizations WHERE kind = 'demo' AND expires_at < now();
  SELECT count(*) INTO n FROM organizations WHERE kind = 'demo';
  IF n >= p_cap THEN
    RAISE EXCEPTION 'sandbox capacity reached' USING ERRCODE = 'configuration_limit_exceeded';
  END IF;
  INSERT INTO organizations (name, kind, expires_at)
  VALUES ('Demo sandbox', 'demo', now() + p_ttl) RETURNING id INTO new_id;
  RETURN new_id;
END $$;

-- Read-only lookup of the shared curated organization id (the public, read-only showcase).
CREATE FUNCTION curated_org_id() RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
  $$ SELECT id FROM organizations WHERE kind = 'curated' ORDER BY id LIMIT 1 $$;

-- Resolve an API key hash to a principal without exposing other tenants' users.
CREATE FUNCTION resolve_key(p_hash text) RETURNS TABLE (user_id bigint, org_id bigint, handle text, role text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.key_hash', p_hash, true);
  RETURN QUERY SELECT u.id, u.org_id, u.handle, u.role FROM users u WHERE u.key_hash = p_hash;
END $$;

-- Resolve a demo session token hash to its sandbox, counting the action against its quota.
CREATE FUNCTION resolve_demo(p_hash text, p_max int) RETURNS TABLE (org_id bigint, actions_used int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.token_hash', p_hash, true);
  RETURN QUERY
  UPDATE demo_sessions d SET actions_used = d.actions_used + 1
  FROM organizations o
  WHERE d.token_hash = p_hash AND o.id = d.org_id AND o.expires_at > now() AND d.actions_used < p_max
  RETURNING d.org_id, d.actions_used;
END $$;

REVOKE ALL ON FUNCTION create_demo_org(interval,int), curated_org_id(), resolve_key(text), resolve_demo(text,int) FROM PUBLIC;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'praxis_app') THEN
    GRANT USAGE ON SCHEMA public TO praxis_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO praxis_app;
    REVOKE INSERT, UPDATE, DELETE ON organizations FROM praxis_app;
    REVOKE UPDATE, DELETE ON reviews FROM praxis_app;
    GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO praxis_app;
    GRANT EXECUTE ON FUNCTION create_demo_org(interval,int), curated_org_id(), resolve_key(text),
                              resolve_demo(text,int), current_org() TO praxis_app;
  END IF;
END $$;
