"""Multi-domain motion sessions (golf, gymnastics, automotive): domain validation, domain-scoped retrieval, measurement integrity,
idempotency, tenant isolation, concurrent review, annotations, the domain SQL, and backward compatibility. Real PostgreSQL, no mocks.

Cases are generated from the adapter registry, so a clip added to a domain is covered without editing this file."""
import asyncio
import json
import math
import uuid

import psycopg
import pytest

from app import motion_sessions
from tests.conftest import new_sandbox

@pytest.fixture(autouse=True)
def release_sandboxes(su_sql):
    """These tests create many sandboxes; expire them afterwards so they don't use up the cap other test files depend on."""
    yield
    su_sql.execute("UPDATE organizations SET expires_at = now() - interval '1 minute' WHERE kind = 'demo'")


CASES = [(d, c) for d, dom in motion_sessions.DOMAINS.items() for c in dom.clips() if d != "golf"]
IDS = [f"{d}:{c}" for d, c in CASES]
BANNED = ("crashworthiness", "injury risk", "star rating", "fig compliant", "fig compliance is", "certified judge", "official score of", "impact speed of")


def key(): return "key-" + uuid.uuid4().hex


def body(info, domain, clip, **kw):
    return {"rubric_id": info["rubric_ids"][domain], "athlete_id": info["athlete_ids"][0], "clip_id": clip, "request_key": kw.pop("k", None) or key(), **kw}


async def start(client, hdr, info, domain, clip, **kw):
    return await client.post("/v1/motion/sessions", headers=hdr, json=body(info, domain, clip, **kw))


# ------------------------------------------------------------------ domain validation
async def test_sandbox_exposes_every_domain_rubric(client):
    _, info = await new_sandbox(client, "10.2.0.1")
    assert {"culinary", "golf", "gymnastics", "automotive"} <= set(info["rubric_ids"])


async def test_unsupported_and_mismatched_domains_are_rejected(client):
    hdr, info = await new_sandbox(client, "10.2.0.2")
    base = body(info, "golf", "6541665")
    assert (await client.post("/v1/motion/sessions", headers=hdr, json={**base, "domain": "basketball"})).status_code == 422       # not a registered domain
    assert (await client.post("/v1/motion/sessions", headers=hdr, json={**base, "domain": "automotive"})).status_code == 422       # registered, but not this rubric's
    assert (await client.post("/v1/motion/sessions", headers=hdr, json={**base, "domain": "Golf;DROP"})).status_code == 422        # fails the pattern
    for dom in ("culinary", "track"):                                                                                               # rubrics with no motion adapter
        r = await client.post("/v1/motion/sessions", headers=hdr, json=body(info, dom, "6541665"))
        assert r.status_code == 422 and "not available" in r.json()["detail"]
    ok = await client.post("/v1/motion/sessions", headers=hdr, json={**base, "domain": "golf"})                                    # explicit and correct
    assert ok.status_code == 200 and ok.json()["domain"] == "golf"


async def test_a_clip_must_belong_to_the_rubrics_domain(client):
    hdr, info = await new_sandbox(client, "10.2.0.3")
    assert (await start(client, hdr, info, "automotive", "6541665")).status_code == 422       # a golf clip on an automotive rubric
    assert (await start(client, hdr, info, "golf", "10000-19")).status_code == 422            # an automotive clip on a golf rubric
    for bad in ("../../etc/passwd", "10000-19; DROP TABLE x", "a", "x" * 60, "not-a-clip"):
        assert (await start(client, hdr, info, "automotive", bad)).status_code == 422


# ------------------------------------------------------------------ valid submissions
@pytest.mark.parametrize("domain,clip", CASES, ids=IDS)
async def test_valid_submission_persists_measurements_events_and_a_cited_draft(client, su_sql, domain, clip):
    hdr, info = await new_sandbox(client, "10.2.1." + str(CASES.index((domain, clip)) + 1))
    r = await start(client, hdr, info, domain, clip)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["created"] and j["domain"] == domain and not j["abstained"] and j["metrics_inserted"] > 100 and j["events_inserted"] >= 1
    a = (await client.get(f"/v1/assessments/{j['assessment_id']}", headers=hdr)).json()
    d = a["ai_draft"]
    assert d["domain"] == domain and d["input"]["preprocessed"] is True
    if domain == "automotive":
        assert d["input"]["inference"]["human_pose_model"] is False
    retrieved = {x["source_id"] for x in d["retrieved"]}
    assert retrieved and all(s.startswith(f"{domain}-v1#") for s in retrieved)                 # domain-scoped retrieval, rubric version 1
    cited = {o["criterion_source_id"] for o in d["observations"]}
    assert cited and cited <= retrieved                                                       # every citation was retrieved
    assert f"{domain}-v1#limits" in retrieved
    blob = json.dumps(d).lower()
    assert not [w for w in BANNED if w in blob]
    n = su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (j["assessment_id"],)).fetchone()[0]
    e = su_sql.execute("SELECT count(*) FROM evidence_events WHERE assessment_id=%s AND source='machine'", (j["assessment_id"],)).fetchone()[0]
    assert (n, e) == (j["metrics_inserted"], j["events_inserted"])


async def test_automotive_draft_states_its_limits_and_pixel_units(client):
    hdr, info = await new_sandbox(client, "10.2.1.20")
    j = (await start(client, hdr, info, "automotive", "10000-19")).json()
    d = (await client.get(f"/v1/assessments/{j['assessment_id']}", headers=hdr)).json()["ai_draft"]
    by = {o["criterion_source_id"]: o for o in d["observations"]}
    assert "not a speed" in by["automotive-v1#rigid_translation"]["note"] and "metres" in by["automotive-v1#units"]["note"]
    assert "interpolated" in by["automotive-v1#tracking_survival"]["note"] and "No finite element output" in by["automotive-v1#simulation_roadmap"]["note"]
    assert "No manufacturer partnership" in by["automotive-v1#provenance"]["note"]
    assert d["input"]["published_test_metadata"]["test_no"] == 10000 and len(d["input"]["source_sha256"]) == 64
    assert not any(o["finding"] in ("below", "above") for o in d["observations"])            # nothing was graded without a reference


# ------------------------------------------------------------------ measurement integrity and low-confidence evidence
@pytest.mark.parametrize("domain,clip", CASES, ids=IDS)
async def test_measurements_are_finite_bounded_ordered_and_marked_measured(client, su_sql, domain, clip):
    hdr, info = await new_sandbox(client, "10.2.2." + str(CASES.index((domain, clip)) + 1))
    j = (await start(client, hdr, info, domain, clip)).json()
    rows = su_sql.execute("SELECT metric, value, unit, timestamp_ms, confidence, source, method FROM metrics WHERE assessment_id=%s ORDER BY timestamp_ms, metric", (j["assessment_id"],)).fetchall()
    assert rows and all(math.isfinite(r[1]) and 0 <= r[4] <= 1 and r[5] == "measured" and r[6] for r in rows)
    seconds = motion_sessions.DOMAINS[domain].load(clip)["analysis"]["video"]["seconds"]
    assert max(r[3] for r in rows) <= seconds * 1000 + 1
    assert {r[2] for r in rows} <= {"degrees", "px", "count"}
    if domain == "automotive":
        assert {r[0] for r in rows} >= {"rigid_translation_x", "tracked_points", "deviating_points", "camera_shift_x"}
        assert all(r[2] == "px" for r in rows if r[0].startswith(("rigid_translation", "camera_shift")))
        tp = [r[1] for r in rows if r[0] == "tracked_points"]
        assert tp[0] > tp[-1] and min(tp) == tp[-1]                                          # points are only ever dropped; none are re-detected


async def test_automotive_loss_of_tracking_is_reported_not_hidden(client, su_sql):
    hdr, info = await new_sandbox(client, "10.2.2.30")
    j = (await start(client, hdr, info, "automotive", "10000-19")).json()
    ev = su_sql.execute("SELECT kind, confidence, source FROM evidence_events WHERE assessment_id=%s ORDER BY timestamp_ms", (j["assessment_id"],)).fetchall()
    kinds = [e[0] for e in ev]
    assert "tracking_loss_event" in kinds and "camera_motion_estimate" in kinds and "tracking_initialised" in kinds
    assert all(e[2] == "machine" and e[1] is not None and 0 <= e[1] <= 1 for e in ev)
    a = motion_sessions.DOMAINS["automotive"].load("10000-19")["analysis"]
    assert a["tracking"]["no_reinitialisation"] and a["tracking"]["no_interpolation"] and a["tracking"]["points_at_end"] < a["tracking"]["points_initialised"]
    assert a["inference"]["human_pose_model"] is False and "Not a deformation" in a["notice"]


# ------------------------------------------------------------------ idempotency
@pytest.mark.parametrize("domain,clip", CASES, ids=IDS)
async def test_idempotent_replay_and_conflicting_replay(client, su_sql, domain, clip):
    hdr, info = await new_sandbox(client, "10.2.3." + str(CASES.index((domain, clip)) + 1))
    k = key()
    a, b = await start(client, hdr, info, domain, clip, k=k), await start(client, hdr, info, domain, clip, k=k)
    assert a.json()["assessment_id"] == b.json()["assessment_id"] and a.json()["created"] and not b.json()["created"]
    assert su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (a.json()["assessment_id"],)).fetchone()[0] == a.json()["metrics_inserted"]   # not doubled
    assert (await start(client, hdr, info, domain, clip, k=k, event="a different event")).status_code == 409
    other = {**body(info, domain, clip, k=k), "athlete_id": info["athlete_ids"][1]}
    assert (await client.post("/v1/motion/sessions", headers=hdr, json=other)).status_code == 409
    wrong_rubric = {**body(info, domain, clip, k=k), "rubric_id": info["rubric_ids"]["golf"]}
    assert (await client.post("/v1/motion/sessions", headers=hdr, json=wrong_rubric)).status_code in (409, 422)


async def test_concurrent_identical_submissions_create_one_session(client, su_sql):
    hdr, info = await new_sandbox(client, "10.2.3.20")
    k = key()
    rs = await asyncio.gather(*[start(client, hdr, info, "automotive", "10000-19", k=k) for _ in range(5)])
    assert {r.status_code for r in rs} == {200} and len({r.json()["assessment_id"] for r in rs}) == 1 and sum(r.json()["created"] for r in rs) == 1
    stored = su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (rs[0].json()["assessment_id"],)).fetchone()[0]
    assert stored == sum(r.json()["metrics_inserted"] for r in rs) > 0                                  # written once, by the request that created the session


# ------------------------------------------------------------------ tenant isolation
@pytest.mark.parametrize("domain,clip", CASES, ids=IDS)
async def test_other_tenants_cannot_read_or_annotate_a_session(client, domain, clip):
    hdr, info = await new_sandbox(client, "10.2.4." + str(CASES.index((domain, clip)) + 1))
    aid = (await start(client, hdr, info, domain, clip)).json()["assessment_id"]
    other, _ = await new_sandbox(client, "10.2.4.9")
    for path in (f"/v1/assessments/{aid}", f"/v1/assessments/{aid}/metrics", f"/v1/assessments/{aid}/events"):
        assert (await client.get(path, headers=other)).status_code == 404
    assert (await client.post(f"/v1/assessments/{aid}/annotations", headers=other, json={"timestamp_ms": 10, "note": "mine now"})).status_code == 404
    assert (await client.post(f"/v1/assessments/{aid}/review", headers=other, json={"decision": "approved", "notes": "not yours to approve"})).status_code == 404


async def test_a_foreign_athlete_id_is_rejected_in_every_domain(client):
    hdr, info = await new_sandbox(client, "10.2.4.20")
    _, oinfo = await new_sandbox(client, "10.2.4.21")
    for domain, clip in [("golf", "6541665")] + CASES:
        r = await client.post("/v1/motion/sessions", headers=hdr, json={**body(info, domain, clip), "athlete_id": oinfo["athlete_ids"][0]})
        assert r.status_code == 422


# ------------------------------------------------------------------ review, annotations, concurrency
async def test_concurrent_reviews_have_exactly_one_winner(client, su_sql):
    hdr, info = await new_sandbox(client, "10.2.5.1")
    aid = (await start(client, hdr, info, "automotive", "10000-19")).json()["assessment_id"]
    rs = await asyncio.gather(*[client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": d, "notes": f"reviewer {i}"})
                                for i, d in enumerate(["approved", "rejected", "approved", "rejected", "approved", "rejected"])])
    codes = sorted(r.status_code for r in rs)
    assert codes == [200] + [409] * 5
    assert su_sql.execute("SELECT count(*) FROM reviews WHERE assessment_id=%s", (aid,)).fetchone()[0] == 1
    status = su_sql.execute("SELECT status FROM assessments WHERE id=%s", (aid,)).fetchone()[0]
    assert su_sql.execute("SELECT decision FROM reviews WHERE assessment_id=%s", (aid,)).fetchone()[0] == status


async def test_annotation_workflow_and_append_only_evidence(client, su_sql):
    hdr, info = await new_sandbox(client, "10.2.5.2")
    aid = (await start(client, hdr, info, "automotive", "10000-19")).json()["assessment_id"]
    r = await client.post(f"/v1/assessments/{aid}/annotations", headers=hdr, json={"timestamp_ms": 2250, "note": "Check the hood region here."})
    assert r.status_code == 201 and r.json()["source"] == "reviewer" and r.json()["author"]
    assert (await client.post(f"/v1/assessments/{aid}/annotations", headers=hdr, json={"timestamp_ms": -5, "note": "x"})).status_code == 422
    assert (await client.post(f"/v1/assessments/{aid}/annotations", headers=hdr, json={"timestamp_ms": 5, "note": ""})).status_code == 422
    ev = (await client.get(f"/v1/assessments/{aid}/events", headers=hdr)).json()
    assert [e["timestamp_ms"] for e in ev] == sorted(e["timestamp_ms"] for e in ev)
    mine = [e for e in ev if e["source"] == "reviewer"]
    assert len(mine) == 1 and mine[0]["confidence"] is None and any(e["source"] == "machine" and e["confidence"] is not None for e in ev)
    only = (await client.get(f"/v1/assessments/{aid}/events", headers=hdr, params={"source": "reviewer"})).json()
    assert [e["id"] for e in only] == [mine[0]["id"]]
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):                               # machine evidence is append-only, even for a superuser session
        su_sql.execute("UPDATE evidence_events SET detail='edited' WHERE assessment_id=%s", (aid,))
    assert (await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "Reviewed the timeline."})).status_code == 200
    late = await client.post(f"/v1/assessments/{aid}/annotations", headers=hdr, json={"timestamp_ms": 100, "note": "too late"})
    assert late.status_code == 409
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):                               # and the database refuses it even if the API were bypassed
        su_sql.execute("INSERT INTO evidence_events (org_id, assessment_id, timestamp_ms, kind, detail, method, source, author) "
                       "SELECT org_id, id, 1, 'reviewer_annotation', 'late', 'x', 'reviewer', 'a' FROM assessments WHERE id=%s", (aid,))


async def test_a_machine_event_needs_a_confidence_and_a_reviewer_note_must_not_have_one(su_sql, client):
    hdr, info = await new_sandbox(client, "10.2.5.3")
    aid = (await start(client, hdr, info, "automotive", "10000-19")).json()["assessment_id"]
    ins = ("INSERT INTO evidence_events (org_id, assessment_id, timestamp_ms, kind, detail, method, confidence, source, author) "
           "SELECT org_id, id, 1, 'k_x', 'd', 'm', %s, %s, %s FROM assessments WHERE id=%s")
    for args in ((None, "machine", None), (0.5, "reviewer", "a"), (1.5, "machine", None), (None, "reviewer", None)):
        with pytest.raises(psycopg.errors.CheckViolation):
            su_sql.execute(ins, (*args, aid))


# ------------------------------------------------------------------ SQL lab: domain-aware queries over the curated data
async def run(client, name, **params):
    r = await client.get(f"/api/public/sql/{name}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_domain_measurements_cover_every_registered_clip_domain(client):
    rows = (await run(client, "domain_measurements"))["rows"]
    assert {"golf", "automotive"} <= {r["domain"] for r in rows}
    auto = [r for r in rows if r["domain"] == "automotive"]
    assert {r["metric"] for r in auto} >= {"rigid_translation_x", "tracked_points"} and all(r["unit"] in ("px", "count") for r in auto)


async def test_evidence_timeline_is_scoped_to_one_domain_and_ordered(client):
    rows = (await run(client, "evidence_timeline", domain="automotive"))["rows"]
    assert len(rows) >= 5 and [r["timestamp_ms"] for r in rows] == sorted(r["timestamp_ms"] for r in rows) and rows[0]["ms_since_previous"] is None
    assert (await run(client, "evidence_timeline", domain="golf"))["rows"] == []                       # golf stores no timeline events
    assert (await run(client, "evidence_timeline", domain="nothing"))["rows"] == []
    assert (await client.get("/api/public/sql/evidence_timeline", params={"domain": "x'; DROP TABLE metrics;--"})).status_code in (403, 422)
    assert (await client.get("/api/public/sql/evidence_timeline")).status_code == 422                    # parameter is required


async def test_comparable_observations_only_where_two_sessions_share_a_metric(client):
    rows = (await run(client, "comparable_observations"))["rows"]
    assert rows and all(r["sessions"] >= 2 for r in rows)
    assert "automotive" not in {r["domain"] for r in rows}                                              # one clip: no invented comparison


async def test_domain_retrieval_never_crosses_domains(client):
    for domain, q in (("automotive", "camera motion and tracking loss"), ("gymnastics", "knee extension and occlusion"), ("golf", "elbow angle")):
        rows = (await run(client, "domain_retrieval", domain=domain, query=q))["rows"]
        assert rows and all(r["domain"] == domain and r["source_id"].startswith(f"{domain}-v1#") for r in rows)


async def test_review_outcomes_by_domain(client):
    rows = {r["domain"]: r for r in (await run(client, "review_outcomes_by_domain"))["rows"]}
    assert rows["automotive"]["sessions"] >= 1 and rows["automotive"]["approved"] >= 1 and rows["golf"]["sessions"] >= 2


# ------------------------------------------------------------------ registry, schema, compatibility
async def test_domain_registry_rows_come_from_postgres(client):
    rows = {r["domain"]: r for r in (await client.get("/api/public/domains")).json()}
    assert set(rows) == {"culinary", "golf", "track", "gymnastics", "automotive"}
    assert rows["track"]["status"] == "planned" and not rows["track"]["motion_adapter_registered"]
    assert rows["automotive"]["adapter"] == "feature-tracking-opencv" and rows["automotive"]["clips"] == ["10000-19"] and rows["automotive"]["events"] >= 3
    assert rows["gymnastics"]["adapter"] == "pose-mediapipe" and rows["gymnastics"]["rubrics"] == 1


def test_unregistered_domain_cannot_have_a_rubric(su_sql):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        su_sql.execute("INSERT INTO rubrics (org_id, domain, version, title) VALUES (NULL, 'basketball', 1, 'x')")


def test_view_and_events_table_keep_row_level_security(su_sql):
    assert su_sql.execute("SELECT reloptions FROM pg_class WHERE relname='v_domain_measurements'").fetchone()[0] == ["security_invoker=true"]
    assert su_sql.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname='evidence_events'").fetchone() == (True, True)


async def test_openapi_keeps_the_original_golf_contract(client):
    spec = (await client.get("/openapi.json")).json()
    mi = spec["components"]["schemas"]["MotionIn"]
    assert set(mi["required"]) == {"rubric_id", "athlete_id", "clip_id", "request_key"}                  # same required fields as before; `domain` is optional
    assert "domain" in mi["properties"] and "domain" not in mi["required"]
    for p in ("/v1/motion/sessions", "/v1/assessments/{aid}/events", "/v1/assessments/{aid}/annotations", "/api/public/domains", "/api/public/motion/{domain}/clips"):
        assert p in spec["paths"]
    hdr, info = await new_sandbox(client, "10.2.6.1")
    old = {"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541665", "request_key": key()}         # a pre-expansion client, unchanged
    r = await client.post("/v1/motion/sessions", headers=hdr, json=old)
    assert r.status_code == 200 and r.json()["created"] and set(r.json()) >= {"submission", "created", "assessment_id", "abstained", "metrics_inserted"}


async def test_existing_culinary_and_golf_paths_still_work(client):
    hdr, info = await new_sandbox(client, "10.2.6.2")
    c = await client.post("/v1/submissions", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary"], "athlete_id": info["athlete_ids"][0], "request_key": key(), "sample": "even_golden"})
    assert c.status_code == 200 and c.json()["created"]
    g = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541842", "request_key": key()})
    assert g.status_code == 200 and g.json()["domain"] == "golf"


async def test_public_domain_clip_indexes_carry_licence_and_provenance(client):
    d = (await client.get("/api/public/motion/automotive/clips")).json()
    assert d["license"]["checked_on"] == "2026-12-16" and "No partnership" in " ".join(d["license"]["limits_noted"])
    c = d["clips"][0]
    assert c["published_test_metadata"]["test_no"] == 10000 and c["tracking"]["no_interpolation"] is True
    assert (await client.get("/api/public/motion/basketball/clips")).status_code == 422
