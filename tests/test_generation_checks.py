"""The validators that decide whether a model-written feedback text may be shown."""
import json

from app.generation_checks import extract_json, validate_generated

M = {"burnt_ratio": 0.381, "colour_variety": 0.261, "mean_brightness": 158.079}
IDS = {"culinary-v2#dark_regions", "culinary-v2#limits"}


def good(**kw):
    d = {"summary": "About 38% of the coloured area is very dark.", "points": [{"criterion": "culinary-v2#dark_regions", "text": "Dark share is 0.381 of the coloured area; a reviewer should look."}],
         "questions_for_coach": ["Is the dark area char or shadow?"]}
    d.update(kw)
    return d


def test_grounded_output_passes():
    r = validate_generated(json.dumps(good()), IDS, M)
    assert r["ok"], r["failures"]


def test_invented_number_fails():
    r = validate_generated(good(summary="About 72% of the plate is dark."), IDS, M)
    assert not r["ok"] and any(f.startswith("number") for f in r["failures"])


def test_unretrieved_criterion_fails():
    r = validate_generated(good(points=[{"criterion": "culinary-v2#made_up", "text": "x"}]), IDS, M)
    assert not r["ok"] and any(f.startswith("criterion") for f in r["failures"])


def test_doneness_and_safety_claims_fail():
    for phrase in ("The toast is overcooked.", "This is safe to eat.", "Internal temperature looks right."):
        r = validate_generated(good(summary=phrase), IDS, M)
        assert not r["ok"] and any(f.startswith("claim") for f in r["failures"]), phrase


def test_text_around_json_and_bad_json():
    assert extract_json('Sure! {"a": {"b": "}"}} trailing')["a"]["b"] == "}"
    assert validate_generated("no json here", IDS, M)["ok"] is False
    assert validate_generated('{"summary": "x", "points": [', IDS, M)["ok"] is False


def test_schema_violations():
    assert not validate_generated({"summary": "", "points": [], "questions_for_coach": []}, IDS, M)["ok"]
    assert not validate_generated({"summary": "x", "points": "nope", "questions_for_coach": []}, IDS, M)["ok"]
