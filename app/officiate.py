"""Officiate adapter (gymnastics): preprocessed MediaPipe Pose landmarks become measurements, timestamped evidence events and a
cited draft for a qualified official to review. This module never runs inference; scripts/analyze_gymnastics_footage.py ran
offline and this module reads its stored files.

The draft names no score, deduction or ruling. Without an approved reference there is nothing to grade against, so findings are
'unclear' and the official decides. No claim of official scoring accuracy, certified judging or FIG compliance is made."""
import json
from functools import lru_cache
from pathlib import Path

from .assessment import Draft, Evidence, Observation

ROOT = Path(__file__).resolve().parent.parent / "static" / "media" / "gymnastics"
METHOD = "2D image-plane angle from MediaPipe Pose landmarks; preprocessed offline"
OBSERVER = {"name": "praxis-officiate-import", "version": "1", "kind": "preprocessed-mediapipe-pose"}
PIN = ("gymnastics-v1#limits", "gymnastics-v1#evidence_timeline")
METRICS = ("left_knee", "right_knee", "left_hip", "right_hip", "left_elbow", "right_elbow", "trunk_lean", "shoulder_line_tilt", "hip_line_tilt")


class UnknownClip(ValueError):
    pass


def clip_ids() -> tuple[str, ...]:
    f = ROOT / "index.json"
    return tuple(c["id"] for c in json.loads(f.read_text())["clips"]) if f.exists() else ()


CLIP_IDS = clip_ids()


@lru_cache(maxsize=4)
def load_clip(clip_id: str) -> dict:
    if clip_id not in CLIP_IDS:
        raise UnknownClip(clip_id)
    d = ROOT / clip_id
    index = json.loads((ROOT / "index.json").read_text())
    meta = next(c for c in index["clips"] if c["id"] == clip_id)
    return {"meta": meta, "license": index["license"], "analysis": json.loads((d / "analysis.json").read_text()),
            "angles": json.loads((d / "angles.json").read_text())["records"]}


def phase_at(phases: list[dict], t_ms: int) -> str:
    for p in phases:
        if p["start_ms"] <= t_ms <= p["end_ms"]:
            return p["phase"]
    return "unlabeled"


def query_for_clip(clip: dict) -> str:
    return ("knee extension hip angle trunk line shoulder hip tilt occlusion confidence camera view evidence timeline "
            "official review limits no score no deduction")


def metric_rows(clip: dict) -> list[tuple]:
    phases = clip["analysis"].get("phases", [])
    return [(r["metric"], phase_at(phases, r["t_ms"]), r["value"], "degrees", r["t_ms"], METHOD, r["confidence"]) for r in clip["angles"]]


def event_rows(clip: dict) -> list[tuple]:
    return [(o["timestamp_ms"], o["kind"], o["detail"][:600], o["method"], float(o["confidence"])) for o in clip["analysis"].get("observations", [])]


def input_doc(clip: dict, clip_id: str) -> dict:
    a, m = clip["analysis"], clip["meta"]
    return {"clip": clip_id, "title": m["title"], "view": m["view"], "source_url": m["page"], "license": clip["license"]["name"], "creator": clip["license"]["creator"],
            "preprocessed": True, "inference": a["inference"], "source_sha256": a["video"]["sha256_of_downloaded_file"]}


def _stats(angles: list[dict], metric: str) -> dict | None:
    v = [r["value"] for r in angles if r["metric"] == metric]
    return None if not v else {"n": len(v), "min": min(v), "max": max(v), "mean": round(sum(v) / len(v), 2)}


def draft_for_clip(clip: dict, retrieved: list[dict], rubric: dict) -> tuple[Draft, dict]:
    a, meta = clip["analysis"], clip["meta"]
    ids = [r["source_id"] for r in retrieved]
    have = set(ids)
    base = dict(retrieved_source_ids=ids, rubric=rubric, observer=OBSERVER)
    frames, with_pose = a["video"]["frames"], a["frames_with_pose"]
    if with_pose < 0.5 * frames:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: a person was detected in only {with_pose} of {frames} frames", **base), {}
    summary = {m: _stats(clip["angles"], m) for m in METRICS}
    cov = a["coverage_by_metric"]
    ev = lambda name, v, unit="degrees": Evidence(name=name, value=round(float(v), 3), unit=unit)
    obs: list[Observation] = []
    events = a.get("observations", [])

    for crit, metric in (("gymnastics-v1#knee_extension", "left_knee"), ("gymnastics-v1#knee_extension", "right_knee")):
        s = summary.get(metric)
        if crit in have and s and not any(o.criterion_source_id == crit for o in obs):
            under = [e for e in events if e["kind"].startswith("knee_angle_below")]
            evid = [ev(f"{metric}_min", s["min"]), ev(f"{metric}_max", s["max"]), ev(f"{metric}_coverage", cov[metric], "ratio")]
            if under:
                evid.append(ev("intervals_below_160", len(under), "count"))
            obs.append(Observation(criterion_source_id=crit, finding="unclear", evidence=evid,
                                   note=(f"{metric} was measured in {cov[metric]:.0%} of frames, from {s['min']:.0f} to {s['max']:.0f} degrees. "
                                         f"{len(under)} interval(s) fall under 160 degrees and are on the timeline. No approved reference, so no finding.")[:500]))
    for metric in ("left_hip", "right_hip"):
        s = summary.get(metric)
        if "gymnastics-v1#hip_angle" in have and s:
            obs.append(Observation(criterion_source_id="gymnastics-v1#hip_angle", finding="unclear",
                                   evidence=[ev(f"{metric}_min", s["min"]), ev(f"{metric}_max", s["max"]), ev(f"{metric}_coverage", cov[metric], "ratio")],
                                   note=f"{metric} ranged from {s['min']:.0f} to {s['max']:.0f} degrees in the image plane, measured in {cov[metric]:.0%} of frames."))
            break
    s = summary.get("trunk_lean")
    if "gymnastics-v1#trunk_alignment" in have and s:
        obs.append(Observation(criterion_source_id="gymnastics-v1#trunk_alignment", finding="unclear",
                               evidence=[ev("trunk_lean_min", s["min"]), ev("trunk_lean_max", s["max"]), ev("trunk_lean_coverage", cov["trunk_lean"], "ratio")],
                               note=f"The hip-to-shoulder line ranged from {s['min']:.0f} to {s['max']:.0f} degrees against vertical. When the body is inverted this describes the picture, so an official decides what it means."))
    sh, hp = summary.get("shoulder_line_tilt"), summary.get("hip_line_tilt")
    if "gymnastics-v1#shoulder_hip_lines" in have and (sh or hp):
        evid = []
        if sh:
            evid += [ev("shoulder_tilt_min", sh["min"]), ev("shoulder_tilt_max", sh["max"])]
        if hp:
            evid += [ev("hip_tilt_min", hp["min"]), ev("hip_tilt_max", hp["max"])]
        obs.append(Observation(criterion_source_id="gymnastics-v1#shoulder_hip_lines", finding="unclear", evidence=evid,
                               note="Line tilts describe how level the body looks from this camera. A turning body changes them too."))
    if "gymnastics-v1#occlusion" in have:
        low = {k: v for k, v in cov.items() if v < 0.7}
        evid = [ev(f"coverage_{k}", v, "ratio") for k, v in sorted(low.items(), key=lambda kv: kv[1])[:6]] or [ev("min_coverage", min(cov.values()), "ratio")]
        note = ("Metrics dropped when their landmarks fell below the visibility floor: " + ", ".join(f"{k} {v:.0%}" for k, v in sorted(low.items())) + ". Nothing was interpolated."
                if low else "Every metric was measured in at least 70% of frames.")
        obs.append(Observation(criterion_source_id="gymnastics-v1#occlusion", finding="unclear" if low else "meets", evidence=evid[:8], note=note[:500]))
    if "gymnastics-v1#view" in have:
        obs.append(Observation(criterion_source_id="gymnastics-v1#view", finding="unclear", evidence=[ev("frames_with_pose", with_pose, "count"), ev("frames", frames, "count")],
                               note=f"Filmed {meta['view']}. Findings hold only for this view."[:500]))
    if "gymnastics-v1#evidence_timeline" in have:
        obs.append(Observation(criterion_source_id="gymnastics-v1#evidence_timeline", finding="meets" if events else "unclear", evidence=[ev("timeline_events", len(events), "count")],
                               note=(f"{len(events)} timestamped observation(s) are stored for the official to confirm or reject." if events else "No timeline observation was detected in this clip.")))
    if "gymnastics-v1#limits" in have:
        obs.append(Observation(criterion_source_id="gymnastics-v1#limits", finding="meets", evidence=[ev("scores_produced", 0, "count")],
                               note="No score, deduction or ruling was produced. This is evidence assistance and the qualified official keeps final authority."))
    if not obs:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no retrieved criterion is assessable from this clip", **base), summary
    return Draft(observations=obs, **base), summary
