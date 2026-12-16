"""Culinary assessment of real licensed photographs: observer, rules, claim guard, and the API path against real PostgreSQL."""
import asyncio
import json
import uuid
from pathlib import Path

import pytest

from app import samples
from app.assessment import (LIMITS_ID, Draft, Observation, Evidence, draft_photo_assessment, guard_claims, observe_photo, query_for_photo)
from tests.conftest import new_sandbox

ROOT = Path(__file__).resolve().parent.parent


def key(): return "key-" + uuid.uuid4().hex


def _ids(m):
    return [{"source_id": s} for s in ("culinary-v2#dark_regions", "culinary-v2#colour_range", "culinary-v2#visual_busyness", "culinary-v2#composition",
                                         "culinary-v2#focus", LIMITS_ID)]


def _by_id(d: Draft):
    return {o.criterion_source_id: o for o in d.observations}


# ---- register and files ---------------------------------------------------------------
def test_every_photo_has_a_license_record_and_a_file():
    reg = json.loads((ROOT / "static/media/food/register.json").read_text())
    assert len(reg["photos"]) == 6
    for p in reg["photos"]:
        assert p["license"] == "Pexels License" and p["source_url"].startswith("https://www.pexels.com/photo/") and p["creator_handle"]
        assert samples.photo_file(p["key"]).is_file()
    assert set(samples.PHOTO_KEYS) == {p["key"] for p in reg["photos"]}


# ---- observer and rules ----------------------------------------------------------------
def test_dark_toast_reports_dark_region_with_alternatives_not_a_verdict():
    m = observe_photo(samples.photo_bytes("dark_toast"))
    d = _by_id(draft_photo_assessment(m, _ids(m), {}))
    o = d["culinary-v2#dark_regions"]
    assert o.finding == "above" and "char" in o.note and "shadow" in o.note and "dark tableware" in o.note
    assert d[LIMITS_ID].finding == "unclear"


def test_plated_dish_has_no_large_dark_region():
    m = observe_photo(samples.photo_bytes("plated_main"))
    assert _by_id(draft_photo_assessment(m, _ids(m), {}))["culinary-v2#dark_regions"].finding == "meets"


def test_soft_background_photos_are_not_rejected_as_blurry():
    for k in ("plated_main", "sushi_platter"):
        m = observe_photo(samples.photo_bytes(k))
        assert not draft_photo_assessment(m, _ids(m), {}).abstain, k


def test_dry_pasta_gets_no_doneness_claim():
    m = observe_photo(samples.photo_bytes("dry_pasta"))
    d = draft_photo_assessment(m, _ids(m), {})
    guard_claims(d)
    text = " ".join(o.note.lower() for o in d.observations if o.criterion_source_id != LIMITS_ID)
    for w in ("cooked", "done", "raw", "safe", "temperature"):
        assert w not in text


def test_every_photo_draft_ends_with_the_limits_statement():
    for k in samples.PHOTO_KEYS:
        m = observe_photo(samples.photo_bytes(k))
        d = draft_photo_assessment(m, _ids(m), {})
        lim = _by_id(d)[LIMITS_ID]
        assert lim.finding == "unclear" and "cannot be determined" in lim.note


def test_exposure_and_focus_gates_abstain():
    m = observe_photo(samples.photo_bytes("pancakes"))
    assert draft_photo_assessment({**m, "mean_brightness": 12.0}, _ids(m), {}).abstain
    assert draft_photo_assessment({**m, "sharpest_region": 5.0}, _ids(m), {}).abstain


def test_claim_guard_rejects_doneness_and_safety_language():
    bad = Draft(observations=[Observation(criterion_source_id="culinary-v2#dark_regions", finding="above",
                                          evidence=[Evidence(name="burnt_ratio", value=0.5)], note="This looks overcooked and may be unsafe.")])
    with pytest.raises(ValueError):
        guard_claims(bad)


def test_retrieval_query_follows_the_measurements():
    base = {"burnt_ratio": 0.0, "colour_variety": 0.6, "edge_density": 0.05, "centre_weight": 0.3}
    assert "char" not in query_for_photo(base)
    assert "char" in query_for_photo({**base, "burnt_ratio": 0.4})
    assert "clutter" in query_for_photo({**base, "edge_density": 0.2})


# ---- API path -------------------------------------------------------------------------
async def _run_photo(client, hdr, info, photo):
    r = await client.post("/v1/submissions", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary_v2"], "athlete_id": info["athlete_ids"][0],
                                                                 "request_key": key(), "sample": f"photo:{photo}"})
    assert r.status_code == 200, r.text
    job = r.json()["job"]["id"]
    for _ in range(150):
        j = (await client.get(f"/v1/jobs/{job}", headers=hdr)).json()
        if j["status"] in ("done", "failed"):
            return j
        await asyncio.sleep(0.1)
    raise AssertionError("job did not finish")


async def test_photo_assessment_end_to_end_and_review(client, su_sql):
    hdr, info = await new_sandbox(client, "10.0.6.1")
    job = await _run_photo(client, hdr, info, "dark_toast")
    assert job["status"] == "done", job
    aid = job["result"]["assessment_id"]
    a = (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()
    draft = a["ai_draft"]
    assert draft["input"]["synthetic_image"] is False and draft["input"]["photo"]["license"] == "Pexels License"
    ids = {o["criterion_source_id"] for o in draft["observations"]}
    assert LIMITS_ID in ids and ids <= {r["source_id"] for r in draft["retrieved"]}
    assert all(r["source_id"].startswith("culinary-v2#") for r in draft["retrieved"])
    r = await client.post(f"/v1/assessments/{aid}/review", headers=hdr, json={"decision": "approved", "notes": "Agree the dark area needs a look."})
    assert r.status_code == 200
    assert (await client.get(f"/v1/assessments/{aid}", headers=hdr)).json()["ai_draft"] == draft      # original draft untouched


async def test_photo_needs_the_v2_rubric(client):
    hdr, info = await new_sandbox(client, "10.0.6.2")
    r = await client.post("/v1/submissions", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary"], "request_key": key(), "sample": "photo:pancakes"})
    assert r.status_code == 422 and "rubric v2" in r.text


async def test_unknown_photo_key_is_422(client):
    hdr, info = await new_sandbox(client, "10.0.6.3")
    r = await client.post("/v1/submissions", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary_v2"], "request_key": key(), "sample": "photo:../../etc/passwd"})
    assert r.status_code == 422


async def test_knowledge_search_finds_v2_criteria_for_a_dark_region_query(client):
    hdr, info = await new_sandbox(client, "10.0.6.4")
    r = await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary_v2"], "query": "dark sauce shadow char region"})
    assert r.status_code == 200 and r.json()[0]["source_id"] == "culinary-v2#dark_regions"


async def test_public_showcase_lists_real_media_records(client):
    r = await client.get("/api/public/showcase")
    assert r.status_code == 200
    body = r.json()
    refs = [x["media_ref"] for x in body["records"]]
    assert sum(x.startswith("sample:photo:") for x in refs) == 6 and {"clip:6541665", "clip:6541842", "clip:10000-19"} <= {x for x in refs if x.startswith("clip:")}
    assert all(x["reviewer"] == "curated-coach (synthetic)" for x in body["records"])
    assert "synthetic" in body["note"]
