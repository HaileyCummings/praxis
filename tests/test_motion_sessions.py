"""Motion sessions from preprocessed, licensed footage: persistence, retrieval, review, history, isolation. Real PostgreSQL."""
import json
import uuid
from pathlib import Path

from tests.conftest import new_sandbox

ROOT = Path(__file__).resolve().parent.parent
GOLF = ROOT / "static/media/golf"


def key(): return "key-" + uuid.uuid4().hex


async def start(client, hdr, info, clip="6541665", k=None):
    return await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0],
                                                                      "clip_id": clip, "request_key": k or key()})


def test_stored_analysis_is_complete_and_honest():
    idx = json.loads((GOLF / "index.json").read_text())
    assert idx["license"]["name"] == "Pexels License" and idx["license"]["creator"] == "Kampus Production"
    for c in idx["clips"]:
        a = json.loads((GOLF / c["id"] / "analysis.json").read_text())
        assert a["frames_without_pose"] == 0 and a["inference"]["mediapipe"] == "0.10.21" and "not run on the Render" in a["inference"]["ran_on"]
        lm = json.loads((GOLF / c["id"] / "landmarks.json").read_text())
        assert len(lm["frames"]) == a["video"]["frames"] and all(len(f) == 33 for f in lm["frames"] if f)
    side = json.loads((GOLF / "6541665/analysis.json").read_text())
    assert [p["phase"] for p in side["phases"]] == ["address", "backswing", "downswing", "contact_window", "follow_through_and_finish"]
    behind = json.loads((GOLF / "6541842/analysis.json").read_text())
    assert behind["phases"] == [] and "insufficient evidence" in behind["phase_notes"]["reason"]
    assert behind["coverage_by_metric"]["left_elbow"] == 0.0         # far arm hidden: dropped, not invented


async def test_session_persists_measured_metrics_with_phase_and_provenance(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.7.1")
    r = await start(client, hdr, info)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["created"] and not j["abstained"] and j["metrics_inserted"] > 1500
    n, bad, phases = su_sql.execute(
        """SELECT count(*), count(*) FILTER (WHERE source<>'measured' OR method NOT LIKE '%%MediaPipe%%' OR confidence NOT BETWEEN 0 AND 1),
                  array_agg(DISTINCT phase ORDER BY phase) FROM metrics WHERE assessment_id=%s""", (j["assessment_id"],)).fetchone()
    assert n == j["metrics_inserted"] and bad == 0
    assert set(phases) == {"address", "backswing", "downswing", "contact_window", "follow_through_and_finish"}


async def test_draft_cites_retrieved_golf_criteria_and_claims_no_grade(client):
    hdr, info = await new_sandbox(client, "10.0.7.2")
    j = (await start(client, hdr, info)).json()
    a = (await client.get(f"/v1/assessments/{j['assessment_id']}", headers=hdr)).json()
    d = a["ai_draft"]
    retrieved = {r["source_id"] for r in d["retrieved"]}
    assert all(s.startswith("golf-v1#") for s in retrieved)
    assert {o["criterion_source_id"] for o in d["observations"]} <= retrieved
    assert all(o["finding"] in ("unclear", "meets") for o in d["observations"])         # no grade without an approved reference
    ref = [o for o in d["observations"] if o["criterion_source_id"] == "golf-v1#reference"]
    assert ref and "HYPOTHETICAL" in ref[0]["note"] and "no coach approved" in ref[0]["note"]
    assert d["input"]["license"] == "Pexels License" and d["input"]["preprocessed"] is True
    blob = json.dumps(d).lower().replace("no speed, force or injury claim", "")     # the draft states this limit; assert no other mention
    for w in ("injury risk", "swing speed", "clubhead speed", "force"):
        assert w not in blob


async def test_behind_view_withholds_phases_and_reports_dropped_metrics(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.7.3")
    j = (await start(client, hdr, info, "6541842")).json()
    d = (await client.get(f"/v1/assessments/{j['assessment_id']}", headers=hdr)).json()["ai_draft"]
    by = {o["criterion_source_id"]: o for o in d["observations"]}
    if "golf-v1#phases" in by:
        assert by["golf-v1#phases"]["finding"] == "unclear" and "withheld" in by["golf-v1#phases"]["note"]
    if "golf-v1#occlusion" in by:
        assert "left_elbow" in by["golf-v1#occlusion"]["note"] and "interpolated" in by["golf-v1#occlusion"]["note"]
    assert su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s AND metric='left_elbow'", (j["assessment_id"],)).fetchone()[0] == 0
    assert su_sql.execute("SELECT count(DISTINCT phase) FROM metrics WHERE assessment_id=%s", (j["assessment_id"],)).fetchone()[0] == 1   # 'unlabeled' only


async def test_idempotent_and_conflict(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.7.4")
    k = key()
    a, b = await start(client, hdr, info, k=k), await start(client, hdr, info, k=k)
    assert a.json()["assessment_id"] == b.json()["assessment_id"] and a.json()["created"] and not b.json()["created"]
    assert su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (a.json()["assessment_id"],)).fetchone()[0] == a.json()["metrics_inserted"]
    assert (await start(client, hdr, info, "6541842", k=k)).status_code == 409


async def test_rejects_non_golf_rubric_unknown_clip_and_other_tenants_athlete(client):
    hdr, info = await new_sandbox(client, "10.0.7.5")
    r = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541665", "request_key": key()})
    assert r.status_code == 422
    r = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "../../x", "request_key": key()})
    assert r.status_code == 422
    other, oinfo = await new_sandbox(client, "10.0.7.6")
    r = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": oinfo["athlete_ids"][0], "clip_id": "6541665", "request_key": key()})
    assert r.status_code == 422                                                  # foreign athlete id fails the tenant-scoped foreign key


async def test_review_history_and_isolation(client):
    hdr, info = await new_sandbox(client, "10.0.7.7")
    j = (await start(client, hdr, info)).json()
    aid = j["assessment_id"]
    assert (await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "Reviewed the measured range."})).status_code == 200
    trend = (await client.get(f"/v1/athletes/{info['athlete_ids'][0]}/trends", headers=hdr)).json()
    assert {t["metric"] for t in trend} >= {"trunk_lean", "right_elbow"} and "backswing" in {t["phase"] for t in trend}
    m = (await client.get(f"/v1/assessments/{aid}/metrics", headers=hdr, params=[("metric", "trunk_lean")])).json()
    assert len(m) > 200 and {x["metric"] for x in m} == {"trunk_lean"} and m == sorted(m, key=lambda x: x["timestamp_ms"])
    other, _ = await new_sandbox(client, "10.0.7.8")
    assert (await client.get(f"/v1/assessments/{aid}/metrics", headers=other)).status_code == 404


async def test_public_clip_index_exposes_license_and_inference(client):
    d = (await client.get("/api/public/motion/clips")).json()
    assert d["license"]["checked_on"] == "2026-12-15" and len(d["clips"]) == 2
    assert d["clips"][0]["inference"]["model_complexity"] == 1


async def test_event_label_is_stored_validated_and_returned(client):
    from tests.conftest import new_sandbox
    hdr, info = await new_sandbox(client, "10.0.9.1")
    body = {"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541665", "request_key": "evt-0001-aaaa", "event": "Saturday practice round (fictional)"}
    r = await client.post("/v1/motion/sessions", headers=hdr, json=body)
    assert r.status_code == 200 and r.json()["submission"]["event_label"] == "Saturday practice round (fictional)"
    a = await client.get(f"/v1/assessments/{r.json()['assessment_id']}", headers=hdr)
    assert a.json()["event_label"] == "Saturday practice round (fictional)" and a.json()["media_ref"] == "clip:6541665"
    bad = await client.post("/v1/motion/sessions", headers=hdr, json={**body, "request_key": "evt-0002-aaaa", "event": "<script>alert(1)</script>"})
    assert bad.status_code == 422


async def test_sandbox_motion_sessions_are_capped(client):
    from tests.conftest import new_sandbox
    hdr, info = await new_sandbox(client, "10.0.9.2")
    for i in range(6):
        r = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541842", "request_key": f"cap-{i:04d}-aaaa"})
        assert r.status_code == 200, r.text
    r = await client.post("/v1/motion/sessions", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541842", "request_key": "cap-0007-aaaa"})
    assert r.status_code == 429


# ---- idempotency semantics (release candidate) ----------------------------------------------------------------
import pytest_asyncio


@pytest_asyncio.fixture(scope="module")
async def idem_sandbox(client):
    return await new_sandbox(client, "10.0.9.20")   # one sandbox shared by the idempotency tests: the suite runs close to the live-sandbox cap


async def test_same_key_same_payload_returns_existing_result_without_new_rows(client, su_sql, idem_sandbox):
    hdr, info = idem_sandbox
    body = {"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541665", "request_key": "idem-same-0001", "event": "Round one"}
    a = await client.post("/v1/motion/sessions", headers=hdr, json=body)
    b = await client.post("/v1/motion/sessions", headers=hdr, json=body)
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["created"] is True and b.json()["created"] is False
    assert a.json()["assessment_id"] == b.json()["assessment_id"]
    aid = a.json()["assessment_id"]
    assert su_sql.execute("SELECT count(*) FROM submissions WHERE request_key=%s", ("idem-same-0001",)).fetchone()[0] == 1
    assert su_sql.execute("SELECT count(*) FROM assessments WHERE id=%s", (aid,)).fetchone()[0] == 1
    first = su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (aid,)).fetchone()[0]
    assert first == a.json()["metrics_inserted"]


async def test_same_key_materially_different_payload_is_409_and_changes_nothing(client, su_sql, idem_sandbox):
    hdr, info = idem_sandbox
    for n, change in enumerate([{"event": "A different event"}, {"event": None}, {"clip_id": "6541842"}, {"athlete_slot": 1}]):
        k = f"idem-diff-{n}-" + uuid.uuid4().hex[:8]
        body = {"rubric_id": info["rubric_ids"]["golf"], "athlete_id": info["athlete_ids"][0], "clip_id": "6541665", "request_key": k, "event": "Round one"}
        first = await client.post("/v1/motion/sessions", headers=hdr, json=body)
        if first.status_code == 429:      # sandbox motion-session cap (6) reached: the cap itself is tested elsewhere
            break
        assert first.status_code == 200, first.text
        n_before = su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (first.json()["assessment_id"],)).fetchone()[0]
        altered = {**body}
        if "athlete_slot" in change:
            altered["athlete_id"] = info["athlete_ids"][change["athlete_slot"]]
        else:
            altered.update(change)
        r = await client.post("/v1/motion/sessions", headers=hdr, json=altered)
        assert r.status_code == 409, (change, r.text)
        assert su_sql.execute("SELECT count(*) FROM submissions WHERE request_key=%s", (k,)).fetchone()[0] == 1
        assert su_sql.execute("SELECT count(*) FROM metrics WHERE assessment_id=%s", (first.json()["assessment_id"],)).fetchone()[0] == n_before
    else:
        return
    raise AssertionError("the sandbox motion-session cap stopped the test before all variants ran")


async def test_photo_submission_same_key_different_sample_is_409(client, idem_sandbox):
    hdr, info = idem_sandbox
    k = key()
    body = {"rubric_id": info["rubric_ids"]["culinary"], "athlete_id": info["athlete_ids"][0], "request_key": k, "sample": "even_golden"}
    assert (await client.post("/v1/submissions", headers=hdr, json=body)).status_code == 200
    again = await client.post("/v1/submissions", headers=hdr, json=body)
    assert again.status_code == 200 and again.json()["created"] is False
    assert (await client.post("/v1/submissions", headers=hdr, json={**body, "sample": "burnt"})).status_code == 409
