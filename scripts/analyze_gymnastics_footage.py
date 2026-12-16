"""Offline pose analysis of one licensed gymnastics clip (an adult athlete).

Usage:  python -m scripts.analyze_gymnastics_footage <clip-id> <source.mp4> <out_dir>

Runs MediaPipe Pose on every frame (the same adapter as the golf clips), then writes:
  source.mp4, annotated.mp4, skeleton.mp4   H.264 copies for the browser
  landmarks.json, angles.json               per-frame landmarks and per-frame joint angles
  analysis.json                             provenance, coverage, and rule-based observations
  clip_entry.json                           the fields the clip index needs

Nothing is filled in. A landmark below the visibility floor produces no angle for that frame, and the observation rules
only report an interval when a run of measured frames supports it. This runs on a developer machine. The deployed
application imports the saved result and never runs a pose model.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

from scripts.analyze_golf_footage import EDGES, JOINTS, MIN_VIS, h264, measure, run_pose, draw

NOTICE = ("2D estimates from one camera view, computed offline with MediaPipe Pose. Not calibrated biomechanics. "
          "Not a score, a deduction or a ruling, and not validated against any federation's rules.")
METHOD = "rule over measured frames (MediaPipe Pose landmarks, 2D)"
KNEE_LIMIT = 160.0      # degrees: below this a knee counts as visibly bent in the image plane
MIN_RUN_MS = 200        # a condition must hold for this long, on measured frames, to be reported
GAP_MS = 120            # a hole this long between measured frames ends a run, so nothing is bridged
LOST_MS = 300           # no person detected for this long is reported as a coverage gap


def runs(flags: list[bool | None], ts: list[int], min_ms: int):
    """Intervals of consecutive True frames. None (not measured) never extends a run and ends it when the hole exceeds GAP_MS."""
    out, start, last = [], None, None
    for t, f in zip(ts, flags, strict=False):
        if f is True:
            if start is None:
                start = t
            elif t - last > GAP_MS:
                if last - start >= min_ms:
                    out.append((start, last))
                start = t
            last = t
        elif f is False and start is not None:
            if last - start >= min_ms:
                out.append((start, last))
            start = None
    if start is not None and last - start >= min_ms:
        out.append((start, last))
    return out


def main(clip_id: str, source: str, out_dir: str, complexity: int = 1, out_w: int = 540):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    fps, w, h, frames, lms = run_pose(source, complexity)
    tmp = Path(tempfile.mkdtemp(prefix="gym_"))
    wr = [cv2.VideoWriter(str(tmp / n), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h)) for n in ("a.mp4", "s.mp4")]
    rows, per, ok, no_pose = [], {}, {}, 0
    knee_flag, inv_flag, ts_all, conf_knee, conf_inv = [], [], [], [], []
    for i, (fr, lm) in enumerate(zip(frames, lms, strict=False)):
        ts = round(i * 1000 / fps); ts_all.append(ts)
        canvas = np.zeros_like(fr); ann = fr.copy()
        kf = inv = None; kc = ic = 0.0
        if lm is None:
            no_pose += 1
            cv2.putText(ann, "No person detected: no measurement", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        else:
            m = measure(lm, w, h); draw(ann, canvas, lm, w, h)
            for name in list(JOINTS) + ["shoulder_line_tilt", "hip_line_tilt", "trunk_lean"]:
                per[name] = per.get(name, 0) + 1
                if name in m:
                    ok[name] = ok.get(name, 0) + 1
                    rows.append({"t_ms": ts, "frame": i, "metric": name, "value": m[name][0], "unit": "degrees", "confidence": m[name][1]})
            if "left_knee" in m and "right_knee" in m:
                kf = min(m["left_knee"][0], m["right_knee"][0]) < KNEE_LIMIT
                kc = min(m["left_knee"][1], m["right_knee"][1])
            sh_ok = lm[11][2] >= MIN_VIS and lm[12][2] >= MIN_VIS and lm[23][2] >= MIN_VIS and lm[24][2] >= MIN_VIS
            if sh_ok:   # image-plane orientation only: hips above shoulders in the picture
                inv = ((lm[23][1] + lm[24][1]) / 2) < ((lm[11][1] + lm[12][1]) / 2) - 0.02
                ic = min(lm[11][2], lm[12][2], lm[23][2], lm[24][2])
            for n, name in enumerate(("left_knee", "right_knee", "trunk_lean")):
                cv2.putText(ann, f"{name} {m[name][0]:.0f}" if name in m else f"{name} --", (20, 60 + 46 * n), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 220, 170), 2, cv2.LINE_AA)
        knee_flag.append(kf); inv_flag.append(inv); conf_knee.append(kc); conf_inv.append(ic)
        cv2.putText(ann, f"t={ts} ms  MediaPipe Pose (2D)", (20, h - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
        wr[0].write(ann); wr[1].write(canvas)
    for x in wr:
        x.release()
    h264(str(tmp / "a.mp4"), str(out / "annotated.mp4"), out_w)
    h264(str(tmp / "s.mp4"), str(out / "skeleton.mp4"), out_w)
    h264(source, str(out / "source.mp4"), out_w)
    shutil.rmtree(tmp, ignore_errors=True)

    obs = []
    def conf_over(flags_conf, a, b):
        c = [c for t, c in zip(ts_all, flags_conf, strict=False) if a <= t <= b and c > 0]
        return round(float(np.mean(c)), 3) if c else 0.0
    for a, b in runs(knee_flag, ts_all, MIN_RUN_MS):
        obs.append({"timestamp_ms": a, "kind": "knee_angle_below_160", "method": METHOD, "confidence": conf_over(conf_knee, a, b),
                    "detail": f"At least one knee measured below {KNEE_LIMIT:.0f} degrees in the image plane from {a} to {b} ms (measured frames only). A 2D angle from one view, so a bent knee seen head-on can read straighter than it is."})
    for a, b in runs(inv_flag, ts_all, MIN_RUN_MS):
        obs.append({"timestamp_ms": a, "kind": "hips_above_shoulders_in_image", "method": METHOD, "confidence": conf_over(conf_inv, a, b),
                    "detail": f"In the picture, the hip midpoint sits above the shoulder midpoint from {a} to {b} ms. This describes image orientation, not an inversion ruling."})
    lost = [(t, f is None and lm is None) for t, f, lm in zip(ts_all, knee_flag, lms, strict=False)]
    gap_start = None
    for t, miss in lost + [(ts_all[-1] + 1, False)]:
        if miss and gap_start is None:
            gap_start = t
        elif not miss and gap_start is not None:
            if t - gap_start >= LOST_MS:
                obs.append({"timestamp_ms": gap_start, "kind": "no_person_detected", "method": "MediaPipe returned no pose", "confidence": 1.0,
                            "detail": f"No person was detected from {gap_start} to {t} ms. Nothing was estimated for these frames."})
            gap_start = None
    obs.sort(key=lambda o: o["timestamp_ms"])

    r5 = lambda v: [round(v[0], 4), round(v[1], 4), round(v[2], 3)]
    (out / "landmarks.json").write_text(json.dumps({"fps": fps, "width": w, "height": h, "edges": EDGES, "min_visibility": MIN_VIS,
                                                    "frames": [None if lm is None else [r5(p) for p in lm] for lm in lms]}, separators=(",", ":")))
    (out / "angles.json").write_text(json.dumps({"notice": NOTICE, "unit": "degrees", "records": rows}, separators=(",", ":")))
    sha = hashlib.sha256(Path(source).read_bytes()).hexdigest()
    inference = {"tool": "MediaPipe Pose (legacy mp.solutions.pose)", "mediapipe": mp.__version__, "opencv": cv2.__version__, "model_complexity": complexity,
                 "smooth_landmarks": True, "min_visibility_for_metric": MIN_VIS, "ran_on": "local CPU, offline, preprocessed; not run on the Render web service"}
    cov = {k: round(ok.get(k, 0) / per[k], 3) for k in per}
    doc = {"clip_id": clip_id, "notice": NOTICE,
           "video": {"sha256_of_downloaded_file": sha, "fps": fps, "width": w, "height": h, "frames": len(frames), "seconds": round(len(frames) / fps, 3)},
           "inference": inference, "frames_with_pose": len(frames) - no_pose, "frames_without_pose": no_pose, "coverage_by_metric": cov,
           "rules": {"knee_limit_deg": KNEE_LIMIT, "min_run_ms": MIN_RUN_MS, "bridge_gap_ms": GAP_MS, "no_interpolation": True},
           "phases": [], "phase_notes": {"reason": "Routine segmentation isn't attempted: the evidence doesn't support boundaries."}, "observations": obs}
    (out / "analysis.json").write_text(json.dumps(doc, indent=1))
    (out / "clip_entry.json").write_text(json.dumps({"frames": len(frames), "fps": fps, "seconds": round(len(frames) / fps, 3), "coverage": cov, "phases": [],
                                                      "inference": inference, "source_sha256": sha}, indent=1))
    print(json.dumps({"video": doc["video"], "with_pose": doc["frames_with_pose"], "without_pose": no_pose, "coverage": cov, "observations": obs}, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3])
