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


# ---------------------------------------------------------------- photo observer (v2) for real food photographs
OBSERVER_V2 = {"name": "praxis-cv-observer", "version": "2", "kind": "classical-cv"}


def observe_photo(data: bytes) -> dict[str, float]:
    """Image statistics for real plated-food photographs. Everything here is a pixel measurement, not a judgement.
    It adds to observe_image(): colour variety, garnish-coloured area, dark area, edge density and composition.
    A dark region can be char, sauce, shadow or dark tableware; the statistics cannot tell them apart."""
    m = observe_image(data)
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    arr = cv2.resize(arr, (480, int(480 * arr.shape[0] / arr.shape[1])), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(arr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    coloured = (s > 60) & (v > 50)
    hist = np.bincount((h[coloured] // 10).clip(0, 17), minlength=18).astype(float)
    p = hist / hist.sum() if hist.sum() else hist
    entropy = float(-(p[p > 0] * np.log2(p[p > 0])).sum() / np.log2(18))
    green = coloured & (h >= 35) & (h <= 85)
    pale = (s < 40) & (v > 200)
    dark = v < 60
    edges = cv2.Canny(gray, 80, 160)
    H, W = gray.shape
    tiles = [float(cv2.Laplacian(gray[gy * H // 3:(gy + 1) * H // 3, gx * W // 3:(gx + 1) * W // 3], cv2.CV_64F).var()) for gy in range(3) for gx in range(3)]
    ys, xs = np.nonzero(coloured)
    third = coloured[H // 3: 2 * H // 3, W // 3: 2 * W // 3]
    m.update({
        "colour_variety": entropy,
        "garnish_green_ratio": float(green.mean()),
        "pale_surface_ratio": float(pale.mean()),
        "dark_pixel_ratio": float(dark.mean()),
        "edge_density": float((edges > 0).mean()),
        "centre_weight": float(third.sum()) / max(int(coloured.sum()), 1),
        "sharpest_region": max(tiles),
    })
    return m


PHOTO_CRITERIA = ("culinary-v2#focus", "culinary-v2#exposure", "culinary-v2#dark_regions", "culinary-v2#colour_range",
                  "culinary-v2#visual_busyness", "culinary-v2#composition", "culinary-v2#limits")
LIMITS_ID = "culinary-v2#limits"
CLAIM_WORDS = ("safe to eat", "unsafe", "undercooked", "overcooked", "raw inside", "cooked through", "internal temperature reached",
               "food poisoning", "pathogen", "well done", "medium rare")


def query_for_photo(m: dict[str, float]) -> str:
    """Keywords from what was measured, so retrieval depends on the image and not on a fixed string."""
    q = ["photograph focus exposure evidence quality plating composition"]
    if m["burnt_ratio"] > 0.3:
        q.append("large dark regions char browning sauce shadow")
    if m["colour_variety"] < 0.3:
        q.append("narrow colour range monochrome")
    if m["edge_density"] > 0.14:
        q.append("busy crowded textured plate table clutter")
    if m["centre_weight"] < 0.1:
        q.append("subject off centre framing")
    return " ".join(q)


def draft_photo_assessment(m: dict[str, float], retrieved: list[dict], rubric: dict) -> Draft:
    """Rule-based draft for real food photographs. It describes pixels, names alternative explanations, and never grades
    doneness, internal temperature, safety or taste. Thresholds are uncalibrated heuristics."""
    ids = [r["source_id"] for r in retrieved]
    have = set(ids)
    base = dict(retrieved_source_ids=ids, rubric=rubric, observer=OBSERVER_V2)
    ev = lambda *names: [Evidence(name=n, value=round(m[n], 4), unit="ratio" if n.endswith(("ratio", "weight", "density", "variety")) else "level") for n in names]
    if m["mean_brightness"] < 40 or m["mean_brightness"] > 240:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: exposure out of range (mean brightness {m['mean_brightness']:.0f})", **base)
    if m["sharpest_region"] < 40:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: no region of the photo is sharp enough to judge texture (sharpest region {m['sharpest_region']:.1f})", **base)
    if m["subject_fraction"] < 0.03:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no food-coloured subject found", **base)
    obs: list[Observation] = []
    if "culinary-v2#dark_regions" in have:
        d = m["burnt_ratio"]
        if d > 0.3:
            f, note = "above", (f"A large part of the coloured area ({d:.0%}) is very dark. That can be char, dark sauce, shadow or dark tableware; "
                               "this measurement cannot tell which, so a reviewer should look.")
        else:
            f, note = "meets", f"Dark regions are a small part of the coloured area ({d:.0%})."
        obs.append(Observation(criterion_source_id="culinary-v2#dark_regions", finding=f, evidence=ev("burnt_ratio", "dark_pixel_ratio"), note=note))
    if "culinary-v2#colour_range" in have:
        c = m["colour_variety"]
        f = "below" if c < 0.3 else "meets"
        obs.append(Observation(criterion_source_id="culinary-v2#colour_range", finding=f, evidence=ev("colour_variety", "garnish_green_ratio"),
                               note="Few distinct hues are present." if f == "below" else "Several distinct hues are present."))
    if "culinary-v2#visual_busyness" in have:
        e = m["edge_density"]
        f = "above" if e > 0.14 else "meets"
        obs.append(Observation(criterion_source_id="culinary-v2#visual_busyness", finding=f, evidence=ev("edge_density"),
                               note=("Many edges in the frame. Table texture, props or the plate can raise this, not only the food." if f == "above"
                                     else "Edge density is moderate.")))
    if "culinary-v2#composition" in have:
        cw = m["centre_weight"]
        f = "below" if cw < 0.1 else "meets"
        obs.append(Observation(criterion_source_id="culinary-v2#composition", finding=f, evidence=ev("centre_weight", "pale_surface_ratio"),
                               note="Little of the coloured area is in the middle third of the frame." if f == "below" else "A fair share of the coloured area is in the middle third."))
    if "culinary-v2#focus" in have:
        obs.append(Observation(criterion_source_id="culinary-v2#focus", finding="meets", evidence=ev("sharpest_region"),
                               note="At least one region is sharp enough to read texture."))
    if LIMITS_ID in have:
        obs.append(Observation(criterion_source_id=LIMITS_ID, finding="unclear", evidence=ev("sharpness"),
                               note="Doneness, internal temperature, food safety and taste cannot be determined from a photograph. This draft makes no claim about them."))
    if not obs:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no retrieved criterion is assessable from this image", **base)
    return Draft(observations=obs, **base)


def guard_claims(draft: Draft) -> Draft:
    """Reject any observation, other than the limits statement, that makes a doneness, temperature or safety claim."""
    for o in draft.observations:
        if o.criterion_source_id != LIMITS_ID and any(w in o.note.lower() for w in CLAIM_WORDS):
            raise ValueError(f"observation for {o.criterion_source_id} makes a claim that an image cannot support")
    return draft
