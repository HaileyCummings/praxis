import numpy as np
import pytest
from app import samples
from app.assessment import Draft, InvalidImage, Observation, Evidence, draft_assessment, observe_image, validate_references
from app.embeddings import DIM, embed


def test_embedding_is_deterministic_unit_norm_and_semantic():
    a, b, c = embed("golden brown crust"), embed("golden brown crust"), embed("elbow angle at impact")
    assert a == b and len(a) == DIM and abs(np.linalg.norm(a) - 1) < 1e-6
    near = embed("brown golden sear crust colour")
    assert np.dot(a, near) > np.dot(a, c) + 0.2


def test_embedding_rejects_empty():
    with pytest.raises(ValueError): embed("the and of")


def test_observer_distinguishes_samples():
    m = {n: observe_image(samples.make(n)) for n in samples.SAMPLES}
    assert m["even_golden"]["browning_ratio"] > 0.9 and m["pale"]["browning_ratio"] < 0.1
    assert m["burnt"]["burnt_ratio"] > 0.9 and m["patchy"]["evenness_spread"] > 0.05
    assert m["dark_photo"]["mean_brightness"] < 40 and m["blurred"]["sharpness"] < 30


@pytest.mark.parametrize("bad", [b"", b"not an image", b"\x89PNG\r\n\x1a\n" + b"0" * 50, b"x" * 5_000_001])
def test_observer_rejects_invalid_input(bad):
    with pytest.raises(InvalidImage): observe_image(bad)


def _retrieved(): return [{"source_id": s} for s in ("culinary-v1#browning", "culinary-v1#evenness", "culinary-v1#seasoning")]


def test_findings_follow_measurements():
    r = _retrieved(); rub = {"id": 1}
    f = lambda n: {o.criterion_source_id: o.finding for o in draft_assessment(observe_image(samples.make(n)), r, rub).observations}
    assert f("even_golden")["culinary-v1#browning"] == "meets"
    assert f("pale")["culinary-v1#browning"] == "below"
    assert f("burnt")["culinary-v1#browning"] == "above"
    assert f("patchy")["culinary-v1#evenness"] == "below"
    assert f("even_golden")["culinary-v1#seasoning"] == "unclear"      # never invents a seasoning grade


def test_abstains_when_no_retrieved_criterion_is_assessable():
    d = draft_assessment(observe_image(samples.make("even_golden")), [{"source_id": "culinary-v1#plating"}], {})
    assert d.abstain and "insufficient evidence" in d.abstain_reason


def test_reference_validation_and_draft_invariants():
    ob = Observation(criterion_source_id="x#1", finding="meets", evidence=[Evidence(name="a", value=1)], note="n")
    d = Draft(observations=[ob])
    with pytest.raises(ValueError): validate_references(d, {"y#1"})
    validate_references(d, {"x#1"})
    with pytest.raises(ValueError): Draft(observations=[])                                  # not abstaining, no observations
    with pytest.raises(ValueError): Draft(observations=[ob], abstain=True, abstain_reason="r")  # abstain with observations
    with pytest.raises(ValueError): Observation(criterion_source_id="x#1", finding="meets", evidence=[], note="n")
