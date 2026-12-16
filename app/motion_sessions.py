"""Persist a preprocessed motion analysis as a real submission, assessment and metrics rows inside the caller's tenant.

The analysis itself (MediaPipe on licensed footage) ran offline: see scripts/analyze_golf_footage.py. This module never runs
inference. It reads the stored result, writes the measurements to PostgreSQL with method, confidence, phase and source,
retrieves the golf criteria by pgvector similarity, and drafts observations that cite them. The draft names no verdict:
without a coach-approved reference there is nothing to grade against, so findings are 'unclear' and the coach decides."""
import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable
from pathlib import Path

from psycopg.types.json import Jsonb

from . import automotive, officiate
from .assessment import Draft, Evidence, Observation, validate_references

GOLF = Path(__file__).resolve().parent.parent / "static" / "media" / "golf"
METHOD = "2D image-plane angle from MediaPipe Pose landmarks; preprocessed offline"
OBSERVER = {"name": "praxis-motion-import", "version": "1", "kind": "preprocessed-mediapipe-pose"}
CLIP_IDS = ("6541665", "6541842")


class UnknownClip(ValueError):
    pass


@lru_cache(maxsize=8)
def load_clip(clip_id: str) -> dict:
    if clip_id not in CLIP_IDS:
        raise UnknownClip(clip_id)
    d = GOLF / clip_id
    index = json.loads((GOLF / "index.json").read_text())
    meta = next(c for c in index["clips"] if c["id"] == clip_id)
    return {"meta": meta, "license": index["license"], "analysis": json.loads((d / "analysis.json").read_text()),
            "angles": json.loads((d / "angles.json").read_text())["records"]}


def phase_at(phases: list[dict], t_ms: int) -> str:
    for p in phases:
        end = p["end_ms"] if p["end_ms"] is not None else 10**9
        if p["start_ms"] <= t_ms <= end:
            return p["phase"]
    return "unlabeled"


def query_for_clip(clip: dict) -> str:
    q = ["elbow knee angle trunk lean image plane camera view occlusion confidence"]
    q.append("movement phases wrist path" if clip["analysis"]["phases"] else "phases withheld insufficient evidence")
    if clip["meta"]["comparison"]:
        q.append("reference comparison normalized time")
    return " ".join(q)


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
    summary = {m: _stats(clip["angles"], m) for m in ("left_elbow", "right_elbow", "left_knee", "right_knee", "trunk_lean", "shoulder_line_tilt", "hip_line_tilt")}
    cov = a["coverage_by_metric"]
    obs: list[Observation] = []
    ev = lambda name, v, unit="degrees": Evidence(name=name, value=round(float(v), 3), unit=unit)

    if "golf-v1#occlusion" in have:
        low = {k: v for k, v in cov.items() if v < 0.7}
        evid = [ev(f"coverage_{k}", v, "ratio") for k, v in sorted(low.items(), key=lambda kv: kv[1])[:6]] or [ev("min_coverage", min(cov.values()), "ratio")]
        note = ("Metrics dropped when their landmarks fell below the visibility floor: " + ", ".join(f"{k} {v:.0%}" for k, v in sorted(low.items())) + ". Nothing was interpolated."
                if low else "Every metric was measured in at least 70% of frames.")
        obs.append(Observation(criterion_source_id="golf-v1#occlusion", finding="unclear" if low else "meets", evidence=evid[:8], note=note[:500]))
    if "golf-v1#trunk" in have and summary["trunk_lean"]:
        s = summary["trunk_lean"]
        obs.append(Observation(criterion_source_id="golf-v1#trunk", finding="unclear", evidence=[ev("trunk_lean_min", s["min"]), ev("trunk_lean_max", s["max"]), ev("trunk_lean_mean", s["mean"])],
                               note=f"Trunk lean ranged {s['min']:.0f} to {s['max']:.0f} degrees from vertical in the image plane. With no approved reference, this is a range and not a grade."))
    if "golf-v1#phases" in have:
        if a["phases"]:
            ph = {p["phase"]: p for p in a["phases"]}
            c = a["phase_notes"]
            obs.append(Observation(criterion_source_id="golf-v1#phases", finding="meets",
                                   evidence=[ev("top_of_backswing_ms", c["top_ms"], "ms"), ev("contact_window_center_ms", c["contact_window_center_ms"], "ms")],
                                   note=f"Five phases located from wrist height; the top of the backswing is at {c['top_ms']} ms and the contact window centers on {c['contact_window_center_ms']} ms. Boundaries are approximate."))
        else:
            obs.append(Observation(criterion_source_id="golf-v1#phases", finding="unclear", evidence=[ev("first_rise", a["phase_notes"].get("first_rise", 0), "ratio")],
                                   note=("Phases withheld: " + a["phase_notes"].get("reason", "insufficient evidence"))[:500]))
    if "golf-v1#view" in have:
        obs.append(Observation(criterion_source_id="golf-v1#view", finding="unclear", evidence=[ev("frames_with_pose", with_pose, "count")],
                               note=f"Filmed {meta['view']}. Findings hold only for this view."))
    for crit, metric in (("golf-v1#elbow", "right_elbow"), ("golf-v1#knee", "right_knee")):
        s = summary.get(metric)
        if crit in have and s:
            obs.append(Observation(criterion_source_id=crit, finding="unclear", evidence=[ev(f"{metric}_min", s["min"]), ev(f"{metric}_max", s["max"]), ev(f"{metric}_coverage", cov[metric], "ratio")],
                                   note=f"{metric} measured in {cov[metric]:.0%} of frames, from {s['min']:.0f} to {s['max']:.0f} degrees. No approved reference, so no finding."))
    if "golf-v1#reference" in have and meta["comparison"]:
        c = meta["comparison"]
        obs.append(Observation(criterion_source_id="golf-v1#reference", finding="unclear",
                               evidence=[ev("mean_abs_diff_deg", c["mean_abs_diff_deg"]), ev("max_abs_diff_deg", c["max_abs_diff_deg"])],
                               note=("Compared with a HYPOTHETICAL reference (trunk angle held at its address value). It is not a coaching standard and no coach approved it. "
                                     "Angle differences only; no speed, force or injury claim.")[:500]))
    if not obs:
        return Draft(observations=[], abstain=True, abstain_reason="insufficient evidence: no retrieved criterion is assessable from this clip", **base), summary
    return Draft(observations=obs, **base), summary


def golf_metric_rows(clip: dict) -> list[tuple]:
    phases = clip["analysis"]["phases"]
    return [(r["metric"], phase_at(phases, r["t_ms"]), r["value"], "degrees", r["t_ms"], METHOD, r["confidence"]) for r in clip["angles"]]


def golf_input(clip: dict, clip_id: str) -> dict:
    return {"clip": clip_id, "title": clip["meta"]["title"], "view": clip["meta"]["view"], "source_url": clip["meta"]["page"], "license": clip["license"]["name"],
            "creator": clip["license"]["creator"], "preprocessed": True, "inference": clip["analysis"]["inference"], "source_sha256": clip["analysis"]["video"]["sha256_of_downloaded_file"]}


@dataclass(frozen=True)
class MotionDomain:
    """Everything the shared import path needs to know about one application domain. Adding a domain is one entry here, one row in
    the `domains` table, a rubric in app/seed_data.py and an offline analysis script; the route, the review transaction, the
    measurements table and the retrieval code are shared."""
    name: str
    clips: Callable[[], tuple]
    load: Callable[[str], dict]
    query_for: Callable[[dict], str]
    draft_for: Callable[[dict, list, dict], tuple]
    metric_rows: Callable[[dict], list]
    event_rows: Callable[[dict], list]
    input_doc: Callable[[dict, str], dict]
    pin: tuple = ()
    k: int = 7


DOMAINS: dict[str, MotionDomain] = {
    "golf": MotionDomain("golf", lambda: CLIP_IDS, load_clip, query_for_clip, draft_for_clip, golf_metric_rows, lambda clip: [], golf_input),
    "gymnastics": MotionDomain("gymnastics", lambda: officiate.CLIP_IDS, officiate.load_clip, officiate.query_for_clip, officiate.draft_for_clip,
                               officiate.metric_rows, officiate.event_rows, officiate.input_doc, officiate.PIN, 8),
    "automotive": MotionDomain("automotive", lambda: automotive.CLIP_IDS, automotive.load_clip, automotive.query_for_clip, automotive.draft_for_clip,
                               automotive.metric_rows, automotive.event_rows, automotive.input_doc, automotive.PIN, 8),
}


def domain_for(name: str) -> MotionDomain:
    d = DOMAINS.get(name)
    if d is None:
        raise UnsupportedDomain(name)
    return d


class UnsupportedDomain(ValueError):
    pass


async def import_clip(conn, org_id: int, sub: dict, clip_id: str, retrieve) -> dict:
    """Shared import path for every motion domain. The domain comes from the submission's rubric, never from the caller's word alone."""
    rub = await (await conn.execute("SELECT r.id, r.domain, r.version FROM rubrics r WHERE r.id=%s", (sub["rubric_id"],))).fetchone()
    dom = domain_for(rub["domain"])
    if clip_id not in dom.clips():
        raise UnknownClip(clip_id)
    clip = dom.load(clip_id)
    retrieved = await retrieve(conn, sub["rubric_id"], dom.query_for(clip), k=dom.k, pin=dom.pin)
    rubric = {"id": rub["id"], "domain": rub["domain"], "version": rub["version"]}
    draft, summary = dom.draft_for(clip, retrieved, rubric)
    validate_references(draft, {r["source_id"] for r in retrieved})
    doc = draft.model_dump(mode="json")
    doc["measurements"] = summary
    doc["retrieved"] = [{"source_id": r["source_id"], "title": r["source_title"], "similarity": round(float(r["similarity"]), 4)} for r in retrieved]
    doc["input"] = dom.input_doc(clip, clip_id)
    doc["domain"] = rub["domain"]
    doc["phases"] = clip["analysis"].get("phases", [])
    row = await (await conn.execute(
        """INSERT INTO assessments (org_id, submission_id, ai_draft, abstained) VALUES (%s,%s,%s,%s)
           ON CONFLICT (org_id, submission_id) DO UPDATE SET org_id = assessments.org_id RETURNING id, (xmax = 0) AS inserted""",
        (org_id, sub["id"], Jsonb(doc), draft.abstain))).fetchone()
    inserted = events = 0
    if row["inserted"] and not draft.abstain:
        rows = [(org_id, row["id"], m, ph, v, unit, t, method, conf, "measured") for (m, ph, v, unit, t, method, conf) in dom.metric_rows(clip)]
        async with conn.cursor() as cur:
            await cur.executemany(
                """INSERT INTO metrics (org_id, assessment_id, metric, phase, value, unit, timestamp_ms, method, confidence, source)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
            ev = [(org_id, row["id"], t, kind, detail, method, conf) for (t, kind, detail, method, conf) in dom.event_rows(clip)]
            if ev:
                await cur.executemany(
                    """INSERT INTO evidence_events (org_id, assessment_id, timestamp_ms, kind, detail, method, confidence, source)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,'machine')""", ev)
        inserted, events = len(rows), len(ev)
    return {"assessment_id": row["id"], "abstained": draft.abstain, "metrics_inserted": inserted, "events_inserted": events, "domain": rub["domain"]}
