"""API behaviour against real PostgreSQL."""
import asyncio
import uuid
import psycopg
import pytest
from tests.conftest import COACH, SUBMITTER, least_privilege, new_sandbox


def key(): return "key-" + uuid.uuid4().hex


async def run_sample(client, hdr, info, sample="even_golden"):
    r = await client.post("/v1/submissions", headers=hdr, json={
        "rubric_id": info["rubric_ids"]["culinary"], "athlete_id": info["athlete_ids"][0], "request_key": key(), "sample": sample})
    assert r.status_code == 200, r.text
    job = r.json()["job"]["id"]
    for _ in range(100):
        j = (await client.get(f"/v1/jobs/{job}", headers=hdr)).json()
        if j["status"] in ("done", "failed"):
            return j
        await asyncio.sleep(0.1)
    raise AssertionError("job did not finish")


# ---- health -------------------------------------------------------------------------
async def test_ready_and_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    r = await client.get("/ready")
    assert r.status_code == 200 and r.json()["revision"] == "0005"


async def test_ready_fails_on_schema_mismatch(client, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "HEAD_REVISION", "9999")
    r = await client.get("/ready")
    assert r.status_code == 503 and r.json()["reason"] == "schema revision mismatch"


async def test_ready_fails_when_database_unreachable(client, app):
    from app.db import Db
    good = app.state.db
    bad = Db("postgresql://x:y@127.0.0.1:1/none", 1, timeout=1)
    await bad.pool.open(wait=False)
    app.state.db = bad
    try:
        r = await client.get("/ready")
        assert r.status_code == 503 and r.json()["reason"] == "database"
    finally:
        app.state.db = good
        await bad.pool.close()


# ---- authentication and authorization ----------------------------------------------------
async def test_unauthenticated_and_bad_credentials(client):
    assert (await client.get("/v1/me")).status_code == 401
    assert (await client.get("/v1/me", headers={"X-API-Key": "nope"})).status_code == 401
    assert (await client.get("/v1/me", headers={"X-Demo-Session": "nope"})).status_code == 401


async def test_roles_enforced(client):
    hdr, info = COACH, None
    assert (await client.get("/v1/me", headers=COACH)).json()["role"] == "coach"
    # submitter may not list assessments or review
    assert (await client.get("/v1/assessments", headers=SUBMITTER)).status_code == 403
    assert (await client.post("/v1/assessments/1/review", headers=SUBMITTER, json={"decision": "approved", "notes": "x"})).status_code == 403


async def test_sandbox_cannot_ingest_knowledge(client):
    hdr, info = await new_sandbox(client)
    r = await client.post("/v1/knowledge", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary"], "source_id": "x#1", "source_title": "t", "source_license": "l", "content": "abc"})
    assert r.status_code == 403


async def test_tenant_ingestion_provenance_and_shared_rubric_protected(client, su_sql):
    # shared curated rubric: no tenant may add to it
    r = await client.post("/v1/knowledge", headers=COACH, json={"rubric_id": 1, "source_id": "evil#1", "source_title": "t", "source_license": "l", "content": "inject"})
    assert r.status_code == 403
    org = su_sql.execute("SELECT org_id FROM users WHERE handle='coach'").fetchone()[0]
    rid = su_sql.execute("INSERT INTO rubrics (org_id, domain, version, title) VALUES (%s,'culinary',9,'tenant own') RETURNING id", (org,)).fetchone()[0]
    r = await client.post("/v1/knowledge", headers=COACH, json={"rubric_id": rid, "source_id": "tenant#1", "source_title": "House style", "source_license": "Owned by tenant", "content": "Our kitchen prefers a deep mahogany sear."})
    assert r.status_code == 201
    row = su_sql.execute("SELECT source_license, embedding_model, ingested_at IS NOT NULL FROM knowledge WHERE source_id='tenant#1'").fetchone()
    assert row == ("Owned by tenant", "praxis-hash-ngram-256-v1", True)


# ---- the starter's defect, now a regression test ------------------------------------------------
async def test_unknown_rubric_is_422_not_500(client):
    """Starter returned an unhandled ForeignKeyViolation (HTTP 500) for an unknown rubric_id."""
    r = await client.post("/v1/submissions", headers=COACH, json={"rubric_id": 99999, "request_key": key()})
    assert r.status_code == 422


async def test_unknown_athlete_is_422_not_500(client):
    r = await client.post("/v1/submissions", headers=COACH, json={"rubric_id": 1, "athlete_id": 99999, "request_key": key()})
    assert r.status_code == 422


# ---- malformed payloads ----------------------------------------------------------------------
@pytest.mark.parametrize("body", [
    {}, {"rubric_id": "one", "request_key": "abcdefgh"}, {"rubric_id": 1, "request_key": "short"},
    {"rubric_id": 1, "request_key": "x" * 129}, {"rubric_id": 1, "request_key": "abcdefgh", "sample": "../../etc/passwd"},
    {"rubric_id": 1.5, "request_key": "abcdefgh"}, {"rubric_id": 1, "request_key": "abcdefgh", "athlete_id": "NaN"},
])
async def test_malformed_submission_rejected(client, body):
    assert (await client.post("/v1/submissions", headers=COACH, json=body)).status_code == 422


async def test_not_json_rejected(client):
    r = await client.post("/v1/submissions", headers={**COACH, "content-type": "application/json"}, content=b"{not json")
    assert r.status_code == 422


# ---- idempotency --------------------------------------------------------------------------------
async def test_idempotent_submission(client):
    k = key()
    body = {"rubric_id": 1, "request_key": k}
    a = await client.post("/v1/submissions", headers=COACH, json=body)
    b = await client.post("/v1/submissions", headers=COACH, json=body)
    assert a.json()["created"] is True and b.json()["created"] is False
    assert a.json()["submission"]["id"] == b.json()["submission"]["id"]
    c = await client.post("/v1/submissions", headers=COACH, json={"rubric_id": 2, "request_key": k})
    assert c.status_code == 409


async def test_concurrent_identical_submissions_create_one_row(client, su_sql):
    k = key()
    rs = await asyncio.gather(*[client.post("/v1/submissions", headers=COACH, json={"rubric_id": 1, "request_key": k}) for _ in range(10)])
    assert {r.status_code for r in rs} == {200}
    assert len({r.json()["submission"]["id"] for r in rs}) == 1
    assert sum(r.json()["created"] for r in rs) == 1
    assert su_sql.execute("SELECT count(*) FROM submissions WHERE request_key=%s", (k,)).fetchone()[0] == 1


# ---- assessment pipeline + human review --------------------------------------------------------------
async def test_pipeline_draft_then_coach_review_preserves_original(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.1.1")
    job = await run_sample(client, hdr, info, "even_golden")
    assert job["status"] == "done"
    aid = job["result"]["assessment_id"]
    a = (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()
    assert a["status"] == "draft" and a["final"] is None          # the machine cannot finalize
    draft = a["ai_draft"]
    assert draft["observer"]["kind"] == "classical-cv" and draft["input"]["synthetic_image"] is True
    assert {o["criterion_source_id"] for o in draft["observations"]} <= set(draft["retrieved_source_ids"])
    # coach edits one finding
    edited = {**draft}
    edited["observations"] = [{**o, "finding": "unclear", "note": "Coach: cannot confirm from photo."} if i == 0 else o for i, o in enumerate(draft["observations"])]
    r = await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "Edited first finding.", "final": edited})
    assert r.status_code == 200 and r.json()["coach_edited"] is True
    done = (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()
    assert done["ai_draft"] == draft and done["final"] != draft and done["status"] == "approved"
    assert (await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "rejected", "notes": "late"})).status_code == 409


async def test_abstains_on_insufficient_evidence(client):
    hdr, info = await new_sandbox(client, "10.0.1.2")
    for sample, reason in (("dark_photo", "exposure"), ("blurred", "blurred")):
        job = await run_sample(client, hdr, info, sample)
        a = (await client.get(f"/v1/assessments/{job['result']['assessment_id']}", headers=hdr)).json()
        assert a["abstained"] is True and a["ai_draft"]["observations"] == [] and reason in a["ai_draft"]["abstain_reason"]


async def test_coach_cannot_cite_unretrieved_source(client):
    hdr, info = await new_sandbox(client, "10.0.1.3")
    job = await run_sample(client, hdr, info, "pale")
    aid = job["result"]["assessment_id"]
    a = (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()
    forged = {**a["ai_draft"], "observations": [{"criterion_source_id": "culinary-v1#invented", "finding": "meets", "evidence": [{"name": "x", "value": 1}], "note": "n"}]}
    r = await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "n", "final": forged})
    assert r.status_code == 422 and "not retrieved" in r.text
    assert (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()["status"] == "draft"   # nothing committed


async def test_ai_draft_is_immutable_in_the_database(database):
    with psycopg.connect(database["app"]) as c:
        oid = c.execute("SELECT id FROM organizations WHERE kind='curated'").fetchone()
    # curated org is invisible without tenant context; set it as the app would
    with psycopg.connect(database["app"]) as c:
        c.execute("SELECT set_config('app.org_id', (SELECT curated_org_id())::text, true)")
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            c.execute("UPDATE assessments SET ai_draft = '{}'::jsonb WHERE id = (SELECT min(id) FROM assessments)")


@least_privilege
async def test_review_rows_cannot_be_rewritten_by_runtime_role(database):
    with psycopg.connect(database["app"]) as c:
        c.execute("SELECT set_config('app.org_id', (SELECT curated_org_id())::text, true)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("UPDATE reviews SET notes = 'tampered'")


async def test_concurrent_review_exactly_one_wins(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.1.4")
    aid = (await run_sample(client, hdr, info))["result"]["assessment_id"]
    rs = await asyncio.gather(*[client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": d, "notes": f"r{i}"})
                                for i, d in enumerate(["approved", "rejected"] * 6)])
    codes = sorted(r.status_code for r in rs)
    assert codes.count(200) == 1 and codes.count(409) == 11
    n = su_sql.execute("SELECT count(*) FROM reviews WHERE assessment_id=%s", (aid,)).fetchone()[0]
    status, dec = su_sql.execute("SELECT a.status, r.decision FROM assessments a JOIN reviews r ON r.assessment_id=a.id WHERE a.id=%s", (aid,)).fetchone()
    assert n == 1 and status == dec                                   # no half-applied review


async def test_review_rolls_back_atomically(client, su_sql, monkeypatch):
    """If the review INSERT fails, the status change must roll back with it."""
    hdr, info = await new_sandbox(client, "10.0.1.5")
    aid = (await run_sample(client, hdr, info))["result"]["assessment_id"]
    su_sql.execute("ALTER TABLE reviews ADD CONSTRAINT boom CHECK (notes <> 'FAIL')")
    try:
        r = await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "FAIL"})
        assert r.status_code == 422
        assert (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()["status"] == "draft"
        assert (await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "ok"})).status_code == 200
    finally:
        su_sql.execute("ALTER TABLE reviews DROP CONSTRAINT boom")


# ---- tenant isolation ---------------------------------------------------------------------------------
async def test_cross_tenant_denial(client, database):
    a_hdr, a = await new_sandbox(client, "10.0.2.1")
    b_hdr, b = await new_sandbox(client, "10.0.2.2")
    aid = (await run_sample(client, a_hdr, a))["result"]["assessment_id"]
    assert (await client.get(f"/v1/assessments/{aid}", headers=a_hdr)).status_code == 200
    assert (await client.get(f"/v1/assessments/{aid}", headers=b_hdr)).status_code == 404
    assert (await client.get(f"/v1/assessments/{aid}", headers=COACH)).status_code == 404
    assert (await client.post(f"/v1/assessments/{aid}/review", headers=b_hdr, json={"decision": "approved", "notes": "x"})).status_code == 404
    # B cannot attach a submission to A's athlete
    r = await client.post("/v1/submissions", headers=b_hdr, json={"rubric_id": 1, "athlete_id": a["athlete_ids"][0], "request_key": key()})
    assert r.status_code == 422
    # B's listings contain only B's data
    assert {x["id"] for x in (await client.get("/v1/athletes", headers=b_hdr)).json()} == set(b["athlete_ids"])


async def test_row_level_security_in_sql_itself(database, client):
    """Bypass the API entirely: with the app role, no tenant context means no rows, and another tenant's context hides this tenant's rows."""
    a_hdr, a = await new_sandbox(client, "10.0.2.3")
    await run_sample(client, a_hdr, a)
    org_a = (await client.get("/v1/me", headers=a_hdr)).json()["org_id"]
    with psycopg.connect(database["app"]) as c:
        assert c.execute("SELECT count(*) FROM assessments").fetchone()[0] == 0
        c.execute("SELECT set_config('app.org_id', %s, true)", (str(org_a),))
        assert c.execute("SELECT count(*) FROM assessments").fetchone()[0] == 1
        c.execute("SELECT set_config('app.org_id', '999999', true)")
        assert c.execute("SELECT count(*) FROM assessments").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # cannot write another tenant's rows
            c.execute("INSERT INTO athletes (org_id, name) VALUES (%s, 'intruder')", (org_a,))


@least_privilege
async def test_runtime_role_cannot_create_orgs_directly(database):
    with psycopg.connect(database["app"]) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("INSERT INTO organizations (name, kind) VALUES ('x','tenant')")


# ---- sandbox lifecycle, quotas, rate limits -------------------------------------------------------
async def test_sandbox_quota_exhaustion(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.3.1")
    su_sql.execute("UPDATE demo_sessions SET actions_used = 150 WHERE org_id = (SELECT org_id FROM demo_sessions ORDER BY created_at DESC LIMIT 1)")
    assert (await client.get("/v1/me", headers=hdr)).status_code == 401


async def test_expired_sandbox_rejected_and_purged(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.3.2")
    org = (await client.get("/v1/me", headers=hdr)).json()["org_id"]
    su_sql.execute("UPDATE organizations SET expires_at = now() - interval '1 minute' WHERE id=%s", (org,))
    assert (await client.get("/v1/me", headers=hdr)).status_code == 401
    await new_sandbox(client, "10.0.3.3")                              # creating a new sandbox purges expired ones
    assert su_sql.execute("SELECT count(*) FROM organizations WHERE id=%s", (org,)).fetchone()[0] == 0
    assert su_sql.execute("SELECT count(*) FROM athletes WHERE org_id=%s", (org,)).fetchone()[0] == 0   # cascade


async def test_sandbox_capacity_cap(client, app):
    from dataclasses import replace
    old = app.state.settings
    app.state.settings = replace(old, demo_cap=1)
    try:
        r = await client.post("/api/public/demo-session", headers={"x-forwarded-for": "10.0.3.9,10.0.3.9"})
        assert r.status_code == 503
    finally:
        app.state.settings = old


async def test_session_creation_rate_limit(client, app):
    from dataclasses import replace
    old = app.state.settings
    app.state.settings = replace(old, session_rate_per_hour=2)
    try:
        h = {"x-forwarded-for": "10.9.9.9,10.9.9.9"}
        codes = [(await client.post("/api/public/demo-session", headers=h)).status_code for _ in range(4)]
        assert codes == [200, 200, 429, 429]
    finally:
        app.state.settings = old


async def test_sandbox_submission_limit(client):
    hdr, info = await new_sandbox(client, "10.0.3.4")
    codes = []
    for _ in range(27):
        codes.append((await client.post("/v1/submissions", headers=hdr, json={"rubric_id": 1, "request_key": key()})).status_code)
    assert codes.count(200) == 25 and codes[-1] == 429


# ---- pagination ------------------------------------------------------------------------------------------
async def test_keyset_pagination(client):
    hdr, info = await new_sandbox(client, "10.0.4.1")
    for s in ("even_golden", "pale", "patchy"):
        await run_sample(client, hdr, info, s)
    seen, after = [], 0
    while True:
        page = (await client.get(f"/v1/assessments?limit=2&after={after}", headers=hdr)).json()
        seen += [i["id"] for i in page["items"]]
        if page["next_cursor"] is None:
            break
        after = page["next_cursor"]
    assert len(seen) == 3 and seen == sorted(seen) and len(set(seen)) == 3
    assert (await client.get("/v1/assessments?limit=0", headers=hdr)).status_code == 422
    assert (await client.get("/v1/assessments?limit=101", headers=hdr)).status_code == 422


# ---- public, anonymous, read-only surface -----------------------------------------------------------------
async def test_public_endpoints_need_no_credentials(client):
    for path in ("/api/public/status", "/api/public/sql", "/api/public/curated", "/api/public/evidence", "/health", "/openapi.json", "/docs"):
        r = await client.get(path)
        assert r.status_code == 200, path
    st = (await client.get("/api/public/status")).json()
    assert st["pgvector"] and st["postgres"].startswith("16")


@pytest.mark.parametrize("name,params", [("review_funnel", ""), ("ai_vs_coach", ""), ("trend_cte_window", "athlete_id=2"),
                                         ("vector_retrieval", "rubric_id=1&query=golden+browning+crust")])
async def test_curated_sql_runs_and_plans(client, name, params):
    r = await client.get(f"/api/public/sql/{name}?plan=true&{params}")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["rows"] and any("Execution Time" in line for line in j["plan"]) and any("Buffers" in line for line in j["plan"])


async def test_curated_sql_rejects_unknown_and_missing(client):
    assert (await client.get("/api/public/sql/drop_table")).status_code == 404
    assert (await client.get("/api/public/sql/trend_cte_window")).status_code == 422
    assert (await client.get("/api/public/sql/vector_retrieval?rubric_id=1&query=%21%21%21")).status_code == 422


async def test_sql_injection_attempt_is_inert(client, su_sql):
    r = await client.get("/api/public/sql/vector_retrieval", params={"rubric_id": 1, "query": "x'); DROP TABLE athletes; --"})
    assert r.status_code == 200
    assert su_sql.execute("SELECT count(*) FROM athletes").fetchone()[0] > 0
    r = await client.get("/api/public/sql/trend_cte_window", params={"athlete_id": "2 OR 1=1"})
    assert r.status_code == 422                                   # typed as int: never reaches SQL
    r = await client.get("/api/public/sql/trend_cte_window", params={"athlete_id": "1; DROP TABLE submissions"})
    assert r.status_code == 422                                   # the application rejects it itself, with or without an edge filter in front
    assert su_sql.execute("SELECT count(*) FROM submissions").fetchone()[0] >= 0


async def test_public_surface_cannot_write(client, database):
    """The curated showcase is read-only even though the same code reads it: writes in a READ ONLY tx fail."""
    from app.main import app as a
    async with a.state.db.tx(readonly=True) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            await c.execute("INSERT INTO athletes (org_id, name) VALUES (%s,'x')", (org,))


async def test_no_secrets_in_public_payloads(client):
    blob = ""
    for path in ("/api/public/status", "/api/public/curated", "/api/public/evidence", "/openapi.json"):
        blob += (await client.get(path)).text
    for needle in ("test-coach-key", "test-submitter-key", "key_hash", "postgresql://", "praxis_test_owner"):
        assert needle not in blob, needle


async def test_knowledge_search_is_scoped_to_rubric(client):
    hdr, info = await new_sandbox(client, "10.0.9.9")
    r = await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "query": "elbow angle"})
    ids = [x["source_id"] for x in r.json()]
    assert ids and all(i.startswith("golf-v1#") for i in ids) and ids[0] == "golf-v1#elbow"
    r = await client.post("/v1/knowledge/search", headers=COACH, json={"rubric_id": 1, "query": "pale grey under-seared surface"})
    assert r.json()[0]["source_id"] == "culinary-v1#browning"


async def test_trends_cte_window_matches_hand_computation(client):
    r = await client.get("/v1/athletes/2/trends", headers=COACH)
    # curated athlete 2 belongs to another organization, so the tenant coach sees nothing (isolation):
    assert r.status_code == 200 and r.json() == []
    r = await client.get("/api/public/sql/trend_cte_window?athlete_id=2")
    elbow = [x for x in r.json()["rows"] if x["metric"] == "left_elbow"]
    assert [float(x["mean_value"]) for x in elbow] == [148, 152, 157, 161, 163, 166]
    assert [x["change_from_previous"] for x in elbow] == [None, "4.0", "5.0", "4.0", "2.0", "3.0"]


async def test_job_status_is_tenant_scoped_even_without_rls(client):
    """jobs is not FORCE-RLS (the worker claims across tenants), so the API filters by org itself."""
    a_hdr, a = await new_sandbox(client, "10.0.5.1")
    b_hdr, b = await new_sandbox(client, "10.0.5.2")
    r = await client.post("/v1/submissions", headers=a_hdr, json={"rubric_id": a["rubric_ids"]["culinary"], "request_key": key(), "sample": "pale"})
    jid = r.json()["job"]["id"]
    assert (await client.get(f"/v1/jobs/{jid}", headers=a_hdr)).status_code == 200
    assert (await client.get(f"/v1/jobs/{jid}", headers=b_hdr)).status_code == 404


async def test_cannot_use_another_tenants_private_rubric(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.5.3")
    org = su_sql.execute("SELECT org_id FROM users WHERE handle='coach'").fetchone()[0]
    rid = su_sql.execute("INSERT INTO rubrics (org_id, domain, version, title) VALUES (%s,'culinary',77,'private') RETURNING id", (org,)).fetchone()[0]
    assert (await client.post("/v1/submissions", headers=hdr, json={"rubric_id": rid, "request_key": key()})).status_code == 422
    assert (await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": rid, "query": "anything"})).json() == []


async def test_sql_catalog_default_athlete_returns_populated_trend(client):
    cat = (await client.get("/api/public/sql")).json()
    trend = next(q for q in cat if q["name"] == "trend_cte_window")
    default = trend["defaults"]["athlete_id"]
    r = await client.get("/api/public/sql/trend_cte_window", params={"athlete_id": default})
    assert r.status_code == 200 and len(r.json()["rows"]) >= 6
