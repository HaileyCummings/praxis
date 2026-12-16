"""Offline pose analysis of licensed golf footage with MediaPipe Pose (real inference, no simulated landmarks).

Run locally (Python 3.12, `pip install -r requirements-motion.txt`, ffmpeg on PATH):

    python -m scripts.analyze_golf_footage <clip-id> <source.mp4> <out_dir>

Outputs, all derived from the detector's actual landmarks:
  source.mp4       the original clip, re-encoded smaller (H.264) with no overlay
  annotated.mp4    the same frames with detected landmarks and the angle read-out drawn on top
  skeleton.mp4     a reconstruction drawn from landmarks only, on black
  landmarks.json   every frame's 33 landmarks (x, y normalised; visibility) for in-browser replay
  angles.json      timestamped 2D joint angles (a metric is dropped when its landmarks are below the visibility floor)
  analysis.json    provenance, coverage, rule-based movement phases and the method notes

Not claimed: 3D, club or ball speed, force, injury risk, identity. Angles are 2D image-plane estimates from one camera.
Phases are a rule-based heuristic on the wrist path and are labelled as such, never as a coach's judgement.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

MIN_VIS = 0.5
NOTICE = "2D estimates from one camera view. Not calibrated biomechanics. Not validated for injury or performance prediction."
EDGES = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24), (23, 25), (25, 27), (24, 26), (26, 28),
         (27, 29), (29, 31), (28, 30), (30, 32), (15, 17), (15, 19), (16, 18), (16, 20), (0, 11), (0, 12)]
JOINTS = {"left_elbow": (11, 13, 15), "right_elbow": (12, 14, 16), "left_knee": (23, 25, 27), "right_knee": (24, 26, 28),
          "left_shoulder": (13, 11, 23), "right_shoulder": (14, 12, 24), "left_hip": (11, 23, 25), "right_hip": (12, 24, 26)}


def angle3(a, b, c):
    u, v = np.subtract(a, b), np.subtract(c, b)
    n = np.linalg.norm(u) * np.linalg.norm(v)
    if n < 1e-8:
        return None
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v) / n, -1, 1))))


def line_tilt(a, b):
    """Angle of the line a->b against the horizontal, folded into (-90, 90]."""
    d = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    return d - 180 if d > 90 else d + 180 if d <= -90 else d


def trunk_lean(sh_mid, hip_mid):
    """Angle of the hip->shoulder midline from vertical, image plane. Positive leans toward image right."""
    dx, dy = sh_mid[0] - hip_mid[0], hip_mid[1] - sh_mid[1]
    return math.degrees(math.atan2(dx, dy))


def run_pose(path: str, complexity: int):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    pose = mp.solutions.pose.Pose(static_image_mode=False, model_complexity=complexity, smooth_landmarks=True,
                                  min_detection_confidence=0.5, min_tracking_confidence=0.5)
    frames, lms = [], []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        res = pose.process(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
        frames.append(fr)
        lms.append([(l.x, l.y, l.visibility) for l in res.pose_landmarks.landmark] if res.pose_landmarks else None)
    cap.release(); pose.close()
    return fps, w, h, frames, lms


def measure(lm, w, h):
    px = lambda k: (lm[k][0] * w, lm[k][1] * h)
    out = {}
    for name, (a, b, c) in JOINTS.items():
        conf = min(lm[a][2], lm[b][2], lm[c][2])
        if conf >= MIN_VIS:
            v = angle3(px(a), px(b), px(c))
            if v is not None:
                out[name] = (round(v, 2), round(conf, 3))
    if min(lm[11][2], lm[12][2]) >= MIN_VIS:
        out["shoulder_line_tilt"] = (round(line_tilt(px(11), px(12)), 2), round(min(lm[11][2], lm[12][2]), 3))
    if min(lm[23][2], lm[24][2]) >= MIN_VIS:
        out["hip_line_tilt"] = (round(line_tilt(px(23), px(24)), 2), round(min(lm[23][2], lm[24][2]), 3))
    if min(lm[11][2], lm[12][2], lm[23][2], lm[24][2]) >= MIN_VIS:
        sm = ((px(11)[0] + px(12)[0]) / 2, (px(11)[1] + px(12)[1]) / 2)
        hm = ((px(23)[0] + px(24)[0]) / 2, (px(23)[1] + px(24)[1]) / 2)
        out["trunk_lean"] = (round(trunk_lean(sm, hm), 2), round(min(lm[11][2], lm[12][2], lm[23][2], lm[24][2]), 3))
    return out


def detect_phases(lms, fps):
    """Rule-based phases from the mean wrist height (image y; smaller = higher). Returns [] when evidence is thin.
    Segmentation uses every frame's wrist position, including low-visibility ones (wrists are hidden behind the body at address);
    the angle metrics never do. Rules: the first time the hands rise a third of their range above the starting height starts the
    backswing; the first local minimum of that rise is the top; the next lowest point of the hands is the contact window
    (a window, never a claimed impact frame); everything after is follow-through and finish."""
    n = len(lms)
    raw = np.full(n, np.nan)
    for i, lm in enumerate(lms):
        if lm:
            raw[i] = (lm[15][1] + lm[16][1]) / 2
    if np.isnan(raw).mean() > 0.4:
        return [], {"reason": "wrists missing in more than 40% of frames"}
    ok = ~np.isnan(raw)
    ys = np.interp(np.arange(n), np.flatnonzero(ok), raw[ok])
    k = max(3, int(fps * 0.4)) | 1
    ys = np.convolve(np.pad(ys, k // 2, mode="edge"), np.ones(k) / k, mode="valid")
    base = float(np.median(ys[:max(5, int(fps * 0.5))]))
    rng = base - float(ys.min())
    if rng < 0.15:
        return [], {"reason": "hands rise by less than 15% of frame height; no clear swing detected"}
    thr = base - rng / 3
    up = next((i for i in range(n) if ys[i] < thr), None)
    if up is None:
        return [], {"reason": "no sustained rise of the hands"}
    back_down = next((i for i in range(up, n) if ys[i] > thr), None)
    if back_down is None:
        return [], {"reason": "hands never return toward the starting height; cannot separate backswing from follow-through"}
    top = up + int(np.argmin(ys[up:back_down]))
    if base - float(ys[top]) < 0.15:
        return [], {"reason": "the first rise of the hands is under 15% of frame height; phases withheld as insufficient evidence", "first_rise": round(base - float(ys[top]), 4)}
    start = max(0, next((i for i in range(top, -1, -1) if ys[i] >= base - 0.1 * rng), 0))
    window = int(fps * 1.6)
    contact = top + int(np.argmax(ys[top:min(n, top + window)]))
    half = int(fps * 0.12)
    t = lambda i: round(i * 1000 / fps)
    end = t(n - 1)
    method = "rule-based heuristic on mean wrist height; not coach-labelled"
    phases = [{"phase": "address", "start_ms": 0, "end_ms": t(start)},
              {"phase": "backswing", "start_ms": t(start), "end_ms": t(top)},
              {"phase": "downswing", "start_ms": t(top), "end_ms": t(max(top, contact - half))},
              {"phase": "contact_window", "start_ms": t(max(top, contact - half)), "end_ms": t(min(n - 1, contact + half))},
              {"phase": "follow_through_and_finish", "start_ms": t(min(n - 1, contact + half)), "end_ms": end}]
    for p in phases:
        p["method"] = method
    return phases, {"baseline_wrist_y": round(base, 4), "top_wrist_y": round(float(ys[top]), 4), "lowest_hands_after_top_y": round(float(ys[contact]), 4),
                    "top_ms": t(top), "contact_window_center_ms": t(contact),
                    "caution": "Boundaries are approximate. Wrist height can miss the true moment of ball contact; the window is +/-120 ms around the lowest hands."}


def draw(frame, canvas, lm, w, h):
    pt = lambda k: (int(lm[k][0] * w), int(lm[k][1] * h))
    for a, b in EDGES:
        if min(lm[a][2], lm[b][2]) < MIN_VIS:
            continue
        for tgt in (frame, canvas):
            cv2.line(tgt, pt(a), pt(b), (0, 220, 170), max(2, w // 270), cv2.LINE_AA)
    for k in {i for e in EDGES for i in e}:
        if lm[k][2] >= MIN_VIS:
            for tgt in (frame, canvas):
                cv2.circle(tgt, pt(k), max(3, w // 200), (255, 255, 255), -1, cv2.LINE_AA)


def h264(src, dst, scale_w=None):
    vf = ["-vf", f"scale={scale_w}:-2"] if scale_w else []
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, *vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                    "-crf", "26", "-movflags", "+faststart", "-an", dst], check=True)


def main(clip_id, source, out_dir, complexity=1, out_w=540):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    fps, w, h, frames, lms = run_pose(source, complexity)
    tmp = Path(tempfile.mkdtemp(prefix="golf_"))
    wr = [cv2.VideoWriter(str(tmp / n), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h)) for n in ("a.mp4", "s.mp4")]
    angle_rows, per, ok_ct, no_pose = [], {}, {}, 0
    for i, (fr, lm) in enumerate(zip(frames, lms, strict=False)):
        ts = round(i * 1000 / fps)
        canvas = np.zeros_like(fr)
        ann = fr.copy()
        if lm is None:
            no_pose += 1
            cv2.putText(ann, "No person detected: no measurement", (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        else:
            m = measure(lm, w, h)
            draw(ann, canvas, lm, w, h)
            for name in list(JOINTS) + ["shoulder_line_tilt", "hip_line_tilt", "trunk_lean"]:
                per[name] = per.get(name, 0) + 1
                if name in m:
                    ok_ct[name] = ok_ct.get(name, 0) + 1
                    angle_rows.append({"t_ms": ts, "frame": i, "metric": name, "value": m[name][0], "unit": "degrees", "confidence": m[name][1]})
            for n, name in enumerate(("left_elbow", "right_elbow", "left_knee", "right_knee", "trunk_lean")):
                txt = f"{name} {m[name][0]:.0f}" if name in m else f"{name} --"
                cv2.putText(ann, txt, (20, 60 + 46 * n), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 220, 170), 2, cv2.LINE_AA)
        cv2.putText(ann, f"t={ts} ms  MediaPipe Pose (2D)", (20, h - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
        wr[0].write(ann); wr[1].write(canvas)
    for x in wr:
        x.release()
    h264(str(tmp / "a.mp4"), str(out / "annotated.mp4"), out_w)
    h264(str(tmp / "s.mp4"), str(out / "skeleton.mp4"), out_w)
    h264(source, str(out / "source.mp4"), out_w)
    shutil.rmtree(tmp, ignore_errors=True)
    r5 = lambda v: [round(v[0], 4), round(v[1], 4), round(v[2], 3)]
    (out / "landmarks.json").write_text(json.dumps({"fps": fps, "width": w, "height": h, "edges": EDGES, "min_visibility": MIN_VIS,
                                                    "frames": [None if lm is None else [r5(p) for p in lm] for lm in lms]}, separators=(",", ":")))
    (out / "angles.json").write_text(json.dumps({"notice": NOTICE, "unit": "degrees", "records": angle_rows}, separators=(",", ":")))
    phases, pnotes = detect_phases(lms, fps)
    doc = {"clip_id": clip_id, "notice": NOTICE,
           "video": {"sha256_of_downloaded_file": hashlib.sha256(Path(source).read_bytes()).hexdigest(), "fps": fps, "width": w, "height": h,
                     "frames": len(frames), "seconds": round(len(frames) / fps, 3)},
           "inference": {"tool": "MediaPipe Pose (legacy mp.solutions.pose)", "mediapipe": mp.__version__, "opencv": cv2.__version__,
                         "model_complexity": complexity, "smooth_landmarks": True, "min_visibility_for_metric": MIN_VIS,
                         "ran_on": "local CPU, offline, preprocessed; not run on the Render web service"},
           "frames_with_pose": len(frames) - no_pose, "frames_without_pose": no_pose,
           "coverage_by_metric": {k: round(ok_ct.get(k, 0) / per[k], 3) for k in per},
           "phases": phases, "phase_notes": pnotes}
    (out / "analysis.json").write_text(json.dumps(doc, indent=1))
    print(json.dumps({k: doc[k] for k in ("video", "frames_with_pose", "frames_without_pose", "coverage_by_metric", "phases", "phase_notes")}, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3])
