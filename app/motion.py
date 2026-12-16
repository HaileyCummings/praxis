"""Offline analysis of ADULT stock/licensed footage: 2D landmark angles, timestamped overlay and skeleton videos.

Deliberately NOT claimed: 3D, speed, force, injury prediction, identity/face recognition, calibrated biomechanics.
Every metric carries its method, confidence, phase ('unlabeled' unless a coach labels it) and source.
Occluded or low-confidence landmarks DROP the metric for that frame; nothing is interpolated.

The landmark detector is injectable (`backend`). Production uses MediaPipe Pose; tests inject scripted
landmarks so timestamp, occlusion and rendering logic are verified without a person on screen."""
from __future__ import annotations
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np

MIN_VISIBILITY = 0.65
MAX_SECONDS = 60
MAX_FRAMES = 1800
METHOD = "2D image-plane angle from MediaPipe Pose landmarks"
JOINTS = {"left_elbow": (11, 13, 15), "right_elbow": (12, 14, 16), "left_knee": (23, 25, 27), "right_knee": (24, 26, 28)}
EDGES = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24), (23, 25), (25, 27), (24, 26), (26, 28)]
NOTICE = "2D estimates from one camera view; not calibrated biomechanics. Not validated for injury or performance prediction."


class InvalidVideo(ValueError):
    pass


def joint_angle(a, b, c) -> float:
    u = np.asarray(a, float) - np.asarray(b, float)
    v = np.asarray(c, float) - np.asarray(b, float)
    norm = np.linalg.norm(u) * np.linalg.norm(v)
    if norm < 1e-8:
        raise ValueError("Degenerate geometry")
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v) / norm, -1, 1))))


def frame_ts_ms(index: int, fps: float) -> int:
    if fps <= 0 or not math.isfinite(fps):
        raise ValueError("fps must be positive")
    return int(round(index * 1000.0 / fps))


Landmarks = list  # sequence of (x, y, visibility) with x,y normalised to [0,1]


def angle_records(lm: Landmarks, ts_ms: int, w: int, h: int, min_vis: float = MIN_VISIBILITY) -> tuple[list[dict], list[str]]:
    """Angles for every joint whose three landmarks are all visible enough. Returns (records, dropped_joint_names)."""
    recs, dropped = [], []
    for name, ids in JOINTS.items():
        pts = [lm[k] for k in ids]
        conf = min(p[2] for p in pts)
        if conf < min_vis:
            dropped.append(name)
            continue
        try:
            ang = joint_angle(*[(p[0] * w, p[1] * h) for p in pts])
        except ValueError:
            dropped.append(name)
            continue
        recs.append({"timestamp_ms": ts_ms, "metric": name, "value": round(ang, 2), "unit": "degrees", "method": METHOD,
                     "confidence": round(float(conf), 3), "phase": "unlabeled", "source": "measured"})
    return recs, dropped


@dataclass
class VideoInfo:
    fps: float
    frames: int
    width: int
    height: int

    @property
    def seconds(self) -> float:
        return self.frames / self.fps if self.fps else 0.0


def probe(path: str) -> VideoInfo:
    import cv2
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise InvalidVideo("file missing or empty")
    cap = cv2.VideoCapture(str(p))
    try:
        if not cap.isOpened():
            raise InvalidVideo("not a decodable video")
        fps = cap.get(cv2.CAP_PROP_FPS)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        ok, _ = cap.read()
        if not ok or fps <= 0 or not math.isfinite(fps) or min(w, h) < 32 or n <= 0:
            raise InvalidVideo("unreadable frames or invalid dimensions/frame rate")
    finally:
        cap.release()
    info = VideoInfo(fps, n, w, h)
    if info.seconds > MAX_SECONDS or n > MAX_FRAMES:
        raise InvalidVideo(f"video too long (limit {MAX_SECONDS}s / {MAX_FRAMES} frames)")
    return info


def mediapipe_backend() -> Callable:
    import cv2
    import mediapipe as mp
    pose = mp.solutions.pose.Pose(min_detection_confidence=.6, min_tracking_confidence=.6)

    def run(frame_bgr):
        res = pose.process(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        if not res.pose_landmarks:
            return None
        return [(l.x, l.y, l.visibility) for l in res.pose_landmarks.landmark]
    run.close = pose.close
    return run


def _draw(frame, canvas, lm, w, h, min_vis):
    import cv2
    pt = lambda k: (int(lm[k][0] * w), int(lm[k][1] * h))
    for a, b in EDGES:
        if min(lm[a][2], lm[b][2]) < min_vis:
            continue
        for target in (frame, canvas):
            cv2.line(target, pt(a), pt(b), (0, 220, 170), 2, cv2.LINE_AA)
    for k in {i for e in EDGES for i in e}:
        if lm[k][2] >= min_vis:
            for target in (frame, canvas):
                cv2.circle(target, pt(k), 3, (255, 255, 255), -1, cv2.LINE_AA)


def to_h264(src: str, dst: str) -> None:
    """Browsers need H.264/yuv420p/faststart; OpenCV's mp4v is not playable inline in most of them."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not installed")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                    "-crf", "26", "-movflags", "+faststart", "-an", dst], check=True, timeout=300)


def analyze(source: str, out_dir: str, backend: Optional[Callable] = None, provenance: Optional[dict] = None) -> dict:
    """Run the full pipeline. Raises InvalidVideo for unusable input. Returns the metrics document (also written as JSON)."""
    import cv2
    info = probe(source)
    backend = backend or mediapipe_backend()
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="praxis_"))
    cap = cv2.VideoCapture(source)
    writers = [cv2.VideoWriter(str(tmp / n), cv2.VideoWriter_fourcc(*"mp4v"), info.fps, (info.width, info.height)) for n in ("o.mp4", "s.mp4")]
    if not all(x.isOpened() for x in writers):
        raise RuntimeError("cannot create output video")
    records, per_joint_total, per_joint_ok, with_pose, i = [], {j: 0 for j in JOINTS}, {j: 0 for j in JOINTS}, 0, 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            ts = frame_ts_ms(i, info.fps)
            canvas = np.zeros_like(frame)
            lm = backend(frame)
            if lm is None:
                cv2.putText(frame, "Insufficient evidence: no person detected", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 1, cv2.LINE_AA)
                for j in JOINTS: per_joint_total[j] += 1
            else:
                with_pose += 1
                recs, dropped = angle_records(lm, ts, info.width, info.height)
                records += recs
                for j in JOINTS:
                    per_joint_total[j] += 1
                    per_joint_ok[j] += j not in dropped
                _draw(frame, canvas, lm, info.width, info.height, MIN_VISIBILITY)
                for n, r in enumerate(recs[:4]):
                    cv2.putText(frame, f"{r['metric']} {r['value']:.0f} deg", (10, 44 + 18 * n), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 220, 170), 1, cv2.LINE_AA)
                if dropped:
                    cv2.putText(frame, "occluded: " + ",".join(dropped), (10, 44 + 18 * 4), cv2.FONT_HERSHEY_SIMPLEX, .45, (80, 160, 255), 1, cv2.LINE_AA)
            cv2.putText(frame, f"t={ts} ms  |  {NOTICE[:46]}", (10, info.height - 10), cv2.FONT_HERSHEY_SIMPLEX, .4, (255, 255, 255), 1, cv2.LINE_AA)
            writers[0].write(frame); writers[1].write(canvas); i += 1
    finally:
        cap.release()
        for w_ in writers: w_.release()
        if hasattr(backend, "close"): backend.close()
    to_h264(str(tmp / "o.mp4"), str(out / "overlay.mp4"))
    to_h264(str(tmp / "s.mp4"), str(out / "skeleton.mp4"))
    shutil.rmtree(tmp, ignore_errors=True)
    digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()
    doc = {"notice": NOTICE, "video": {"sha256": digest, "fps": info.fps, "width": info.width, "height": info.height, "frames": i, "seconds": round(i / info.fps, 3)},
           "frames_with_pose": with_pose, "coverage": {j: round(per_joint_ok[j] / per_joint_total[j], 3) if per_joint_total[j] else 0.0 for j in JOINTS},
           "min_visibility": MIN_VISIBILITY, "records": records, "provenance": provenance or {}}
    (out / "metrics.json").write_text(json.dumps(doc))
    return doc


def _resample(points: list[tuple[int, float]], n: int = 101) -> np.ndarray:
    if len(points) < 2:
        raise ValueError("need at least two points to compare")
    t = np.array([p[0] for p in points], float); v = np.array([p[1] for p in points], float)
    if t[-1] == t[0]:
        raise ValueError("zero-length series")
    return np.interp(np.linspace(0, 1, n), (t - t[0]) / (t[-1] - t[0]), v)


def compare_to_reference(series: list[tuple[int, float]], reference: list[tuple[int, float]], reference_approved_by: Optional[str]) -> dict:
    """Difference in angle over NORMALISED time against a reference a coach has approved.
    Makes no claim about speed, force or injury; it only reports angle differences."""
    if not reference_approved_by:
        raise PermissionError("reference must be approved by a coach before comparison")
    a, b = _resample(series), _resample(reference)
    d = a - b
    worst = int(np.argmax(np.abs(d)))
    return {"samples": 101, "mean_abs_diff_deg": round(float(np.mean(np.abs(d))), 2), "max_abs_diff_deg": round(float(np.abs(d[worst])), 2),
            "max_diff_at_normalised_time": round(worst / 100, 2), "reference_approved_by": reference_approved_by,
            "notice": "Angle differences over normalised time only; no speed, force or injury claims."}


async def persist_metrics(conn, org_id: int, assessment_id: int, records: list[dict]) -> int:
    for r in records:
        await conn.execute(
            """INSERT INTO metrics (org_id, assessment_id, metric, phase, value, unit, timestamp_ms, method, confidence, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (org_id, assessment_id, r["metric"], r["phase"], r["value"], r["unit"], r["timestamp_ms"], r["method"], r["confidence"], r["source"]))
    return len(records)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3:
        raise SystemExit("usage: python -m app.motion input.mp4 output_dir   (adult, licensed footage only)")
    d = analyze(sys.argv[1], sys.argv[2])
    print(json.dumps({k: d[k] for k in ("video", "frames_with_pose", "coverage")}, indent=2))
