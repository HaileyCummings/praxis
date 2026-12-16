"""Image assessment pipeline: observe -> retrieve criteria -> draft -> validate -> (coach finalises).

What is and is not "AI" here, stated plainly:
  * observe_image() is classical computer vision (OpenCV) producing numeric measurements.
  * Criteria are retrieved from PostgreSQL by pgvector similarity, scoped to rubric version and tenant.
  * Rules map measurements to findings. Thresholds are uncalibrated heuristics.
  * No generative or vision-language model is called. A model would plug in at draft_assessment()
    and would be subject to the same validators below. None is wired because every hosted option
    is metered, and the project's rule is $0.
  * The machine can only produce a DRAFT. Finalising is a coach action recorded in `reviews`."""
from typing import Literal
import cv2
import numpy as np
from pydantic import BaseModel, Field, model_validator

OBSERVER = {"name": "praxis-cv-observer", "version": "1", "kind": "classical-cv"}


class InvalidImage(ValueError):
    pass


def observe_image(data: bytes) -> dict[str, float]:
    if not data:
        raise InvalidImage("empty input")
    if len(data) > 5_000_000:
        raise InvalidImage("image too large")
    try:
        arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as e:                      # corrupt streams can raise instead of returning None
        raise InvalidImage("not a decodable image") from e
    if arr is None or min(arr.shape[:2]) < 64:
        raise InvalidImage("not a decodable image of at least 64x64")
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(arr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    # "subject" = pixels that are neither near-white plate nor near-grey table (some colour, not black)
    subject = (s > 30) & (v > 25)
    # golden-brown = warm hue AND well saturated AND not dark. Pale food shares the hue but not the saturation.
    brown = subject & (h >= 5) & (h <= 28) & (s >= 90) & (v >= 60)
    dark = subject & (v < 60)
    n = max(int(subject.sum()), 1)
    grid = []
    H, W = gray.shape
    for gy in range(3):
        for gx in range(3):
            sl = (slice(gy * H // 3, (gy + 1) * H // 3), slice(gx * W // 3, (gx + 1) * W // 3))
            sub = subject[sl]
            if sub.sum() > 50:
                grid.append(float(brown[sl].sum()) / float(sub.sum()))
    return {
        "mean_brightness": float(gray.mean()),
        "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "subject_fraction": float(subject.mean()),
        "browning_ratio": float(brown.sum()) / n,
        "burnt_ratio": float(dark.sum()) / n,
        "evenness_spread": float(np.std(grid)) if len(grid) >= 2 else 0.0,
    }


class Evidence(BaseModel):
    name: str
    value: float
    unit: str = "ratio"


class Observation(BaseModel):
    criterion_source_id: str = Field(min_length=3, max_length=120)
    finding: Literal["meets", "below", "above", "unclear"]
    evidence: list[Evidence] = Field(min_length=1, max_length=8)
    note: str = Field(max_length=500)


class Draft(BaseModel):
    observations: list[Observation] = Field(max_length=20)
    abstain: bool = False
    abstain_reason: str | None = None
    retrieved_source_ids: list[str] = Field(default_factory=list)
    observer: dict = OBSERVER
    rubric: dict = Field(default_factory=dict)
    notice: str = "Machine draft. Not a grade. A coach must review it."

    @model_validator(mode="after")
    def _consistent(self):
        if self.abstain and (self.observations or not self.abstain_reason):
            raise ValueError("an abstention carries a reason and no observations")
        if not self.abstain and not self.observations:
            raise ValueError("a non-abstaining draft needs at least one observation")
        return self


def validate_references(draft: Draft, allowed: set[str]) -> Draft:
    """Every observation must cite a criterion that retrieval actually returned (no invented sources)."""
    bad = [o.criterion_source_id for o in draft.observations if o.criterion_source_id not in allowed]
    if bad:
        raise ValueError(f"observation cites sources that were not retrieved: {bad}")
    return draft


def query_for(m: dict[str, float]) -> str:
    return "browning crust colour evenness focus exposure plating"


def draft_assessment(m: dict[str, float], retrieved: list[dict], rubric: dict) -> Draft:
    ids = [r["source_id"] for r in retrieved]
    base = dict(retrieved_source_ids=ids, rubric=rubric)
    ev = lambda *names: [Evidence(name=n, value=round(m[n], 4), unit="ratio" if n.endswith(("ratio", "spread", "fraction")) else "level") for n in names]
    if m["mean_brightness"] < 40 or m["mean_brightness"] > 240:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: exposure out of range (mean brightness {m['mean_brightness']:.0f})", **base)
    if m["sharpness"] < 30:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: image too blurred to judge texture (sharpness {m['sharpness']:.1f})", **base)
    if m["subject_fraction"] < 0.03:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no food-coloured subject found", **base)
    obs: list[Observation] = []
    have = set(ids)
    if "culinary-v1#browning" in have:
        b, burnt = m["browning_ratio"], m["burnt_ratio"]
        if burnt > 0.5:
            f, note = "above", "Large dark area; possible over-browning."
        elif b < 0.35:
            f, note = "below", "Little golden-brown colour; possible under-searing."
        else:
            f, note = "meets", "Golden-brown colour covers most of the subject."
        obs.append(Observation(criterion_source_id="culinary-v1#browning", finding=f, evidence=ev("browning_ratio", "burnt_ratio"), note=note))
    if "culinary-v1#evenness" in have:
        sp = m["evenness_spread"]
        f = "meets" if sp < 0.05 else "below"
        obs.append(Observation(criterion_source_id="culinary-v1#evenness", finding=f, evidence=ev("evenness_spread"),
                               note="Colour is consistent across the 3x3 grid." if f == "meets" else "Colour varies noticeably between regions."))
    if "culinary-v1#seasoning" in have:
        obs.append(Observation(criterion_source_id="culinary-v1#seasoning", finding="unclear", evidence=ev("sharpness"),
                               note="Seasoning cannot be judged from an image; reviewer input required."))
    if not obs:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no retrieved criterion is assessable from this image", **base)
    return Draft(observations=obs, **base)
