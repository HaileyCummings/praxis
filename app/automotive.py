"""Automotive adapter: a preprocessed OpenCV feature-tracking result for a controlled vehicle test becomes measurements,
timestamped evidence events and a cited draft. Nothing here runs computer vision. The tracking ran offline
(scripts/analyze_vehicle_footage.py) and this module reads the stored files.

The draft never states a force, speed, crashworthiness, injury or structural-safety conclusion, and never converts pixels to
metres: there is no calibration. Findings are 'unclear' unless a statement can be checked from the stored numbers alone."""
import json
from functools import lru_cache
from pathlib import Path

from .assessment import Draft, Evidence, Observation

ROOT = Path(__file__).resolve().parent.parent / "static" / "media" / "automotive"
CLIP_IDS = ("10000-19",)
METHOD = "pixel-space OpenCV feature tracking (Shi-Tomasi, pyramidal Lucas-Kanade, RANSAC similarity fit); preprocessed offline"
OBSERVER = {"name": "praxis-vehicle-import", "version": "1", "kind": "preprocessed-opencv-feature-tracking"}
PIN = ("automotive-v1#limits", "automotive-v1#units")


class UnknownClip(ValueError):
    pass


@lru_cache(maxsize=4)
def load_clip(clip_id: str) -> dict:
    if clip_id not in CLIP_IDS:
        raise UnknownClip(clip_id)
    d = ROOT / clip_id
    index = json.loads((ROOT / "index.json").read_text())
    meta = next(c for c in index["clips"] if c["id"] == clip_id)
    return {"meta": meta, "license": index["license"], "analysis": json.loads((d / "analysis.json").read_text()),
            "series": json.loads((d / "series.json").read_text())}


def phase_at(phases: list[dict], t_ms: int) -> str:
    for p in phases:
        if p["start_ms"] <= t_ms <= p["end_ms"]:
            return p["phase"]
    return "unlabeled"


def query_for_clip(clip: dict) -> str:
    return ("tracked feature points survival loss camera motion rigid fit translation pixel units calibration "
            "test provenance simulation roadmap limits no force speed injury")


def metric_rows(clip: dict) -> list[tuple]:
    """(metric, phase, value, unit, timestamp_ms, method, confidence). Only frames where the value exists are written."""
    s, phases = clip["series"], clip["analysis"]["phases"]
    t0 = s["init_frame"]
    n0 = clip["analysis"]["tracking"]["points_initialised"]
    cam0 = max(1, clip["analysis"]["tracking"]["camera_reference_points_initial"])
    rows = []
    for i, t in enumerate(s["t_ms"]):
        if i < t0:
            continue
        ph = phase_at(phases, t)
        conf = s["rigid_inlier_ratio"][i]
        for name, key, unit in (("rigid_translation_x", "rigid_translation_x_px", "px"), ("rigid_translation_y", "rigid_translation_y_px", "px"),
                                ("rigid_fit_deviation_p90", "deviation_p90_px", "px")):
            v = s[key][i]
            if v is not None and conf is not None:
                rows.append((name, ph, v, unit, t, METHOD, conf))
        rows.append(("tracked_points", ph, float(s["tracked_points"][i]), "count", t, "count of points that passed the forward-backward check", 1.0))
        rows.append(("deviating_points", ph, float(s["deviating_points"][i]), "count", t, "points beyond the residual limit for 5 frames", 1.0))
    for i, t in enumerate(s["t_ms"]):
        dx, dy = s["camera_dx_px"][i], s["camera_dy_px"][i]
        alive = s["camera_reference_points_alive"][i] / cam0
        if dx is not None:
            rows.append(("camera_shift_x", "unlabeled", dx, "px", t, "RANSAC similarity fit of static background corners", min(1.0, alive)))
            rows.append(("camera_shift_y", "unlabeled", dy, "px", t, "RANSAC similarity fit of static background corners", min(1.0, alive)))
    return rows


def event_rows(clip: dict) -> list[tuple]:
    """(timestamp_ms, kind, detail, method, confidence) from the offline observations."""
    return [(o["timestamp_ms"], o["kind"], o["detail"][:600], o["method"], float(o["confidence"])) for o in clip["analysis"]["observations"]]


def input_doc(clip: dict, clip_id: str) -> dict:
    a, m = clip["analysis"], clip["meta"]
    return {"clip": clip_id, "title": m["title"], "view": m["view"], "source_url": m["page"], "license": clip["license"]["name"], "creator": clip["license"]["creator"],
            "preprocessed": True, "inference": a["inference"], "source_sha256": a["video"]["sha256_of_downloaded_file"],
            "published_test_metadata": m["published_test_metadata"]}


def draft_for_clip(clip: dict, retrieved: list[dict], rubric: dict) -> tuple[Draft, dict]:
    a, s = clip["analysis"], clip["series"]
    ids = [r["source_id"] for r in retrieved]
    have = set(ids)
    base = dict(retrieved_source_ids=ids, rubric=rubric, observer=OBSERVER)
    tr = a["tracking"]
    n0, n1 = tr["points_initialised"], tr["points_at_end"]
    if n1 < 5:
        return Draft(observations=[], abstain=True, abstain_reason=f"insufficient evidence: only {n1} of {n0} tracked points remain at the end of the clip", **base), {}
    ev = lambda name, v, unit="px": Evidence(name=name, value=round(float(v), 3), unit=unit)
    kinds = {o["kind"]: o for o in a["observations"]}
    obs: list[Observation] = []
    loss = kinds.get("tracking_loss_event")
    if "automotive-v1#tracking_survival" in have:
        evid = [ev("points_initialised", n0, "count"), ev("points_at_end", n1, "count"), ev("survival_at_end", n1 / n0, "ratio")]
        if loss:
            evid.append(ev("loss_event_ms", loss["timestamp_ms"], "ms"))
        obs.append(Observation(criterion_source_id="automotive-v1#tracking_survival", finding="unclear", evidence=evid,
                               note=(f"{n1} of {n0} points are still tracked at the end. " + (loss["detail"] if loss else "No large loss event was found.") +
                                     " Dropped points were not re-detected or interpolated.")[:500]))
    cam = kinds.get("camera_motion_estimate")
    if "automotive-v1#camera_motion" in have and cam:
        cx = max(abs(v) for v in s["camera_dx_px"] + s["camera_dy_px"] if v is not None)
        obs.append(Observation(criterion_source_id="automotive-v1#camera_motion", finding="meets" if cx < 0.01 * a["video"]["width"] else "unclear",
                               evidence=[ev("max_camera_shift_px", cx), ev("source_width_px", a["video"]["width"])],
                               note=f"Apparent camera motion from static background corners stays within {cx:.1f} px at source scale, so a fixed camera is a reasonable assumption for this clip."))
    stop = kinds.get("rigid_fit_stops_advancing")
    if "automotive-v1#rigid_translation" in have and stop:
        tx = [v for v in s["rigid_translation_x_px"] if v is not None]
        obs.append(Observation(criterion_source_id="automotive-v1#rigid_translation", finding="unclear",
                               evidence=[ev("translation_x_min_px", min(tx)), ev("translation_x_last_px", tx[-1]), ev("turning_point_ms", stop["timestamp_ms"], "ms")],
                               note=(stop["detail"] + " Pixels from one view, not a speed or a distance in metres.")[:500]))
    peak = kinds.get("points_departing_rigid_fit_peak")
    if "automotive-v1#rigid_fit_departure" in have and peak:
        obs.append(Observation(criterion_source_id="automotive-v1#rigid_fit_departure", finding="unclear",
                               evidence=[ev("peak_time_ms", peak["timestamp_ms"], "ms"), ev("mean_rigid_inlier_ratio", peak["confidence"], "ratio")],
                               note=peak["detail"][:500]))
    if "automotive-v1#units" in have:
        obs.append(Observation(criterion_source_id="automotive-v1#units", finding="unclear", evidence=[ev("source_width_px", a["video"]["width"]), ev("fps", a["video"]["fps"], "frames per second")],
                               note="Every value is image-plane pixels at the source width. No calibration target or camera model exists, so nothing is converted to metres."))
    if "automotive-v1#provenance" in have:
        m = clip["meta"]["published_test_metadata"]
        obs.append(Observation(criterion_source_id="automotive-v1#provenance", finding="meets", evidence=[ev("nhtsa_test_no", m["test_no"], "id"), ev("frames", a["video"]["frames"], "count")],
                               note=f"NHTSA test {m['test_no']}, {m['date']}, {m['configuration'].lower()}, {m['vehicle']}. Licence checked on {clip['license']['checked_on']}. No manufacturer partnership or endorsement is implied."[:500]))
    if "automotive-v1#simulation_roadmap" in have:
        obs.append(Observation(criterion_source_id="automotive-v1#simulation_roadmap", finding="unclear", evidence=[ev("simulation_results_imported", 0, "count")],
                               note="No finite element output has been imported. Comparison with validated simulation results is planned and is not implemented."))
    summary = {"tracked_points_start": n0, "tracked_points_end": n1, "rigid_translation_x_px": {"min": min(v for v in s["rigid_translation_x_px"] if v is not None),
               "last": [v for v in s["rigid_translation_x_px"] if v is not None][-1]}}
    return Draft(observations=obs, **base), summary
