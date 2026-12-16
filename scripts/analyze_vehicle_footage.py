"""Offline feature tracking of licensed vehicle-test footage with OpenCV (real tracking, no simulated points).

Run locally (Python 3.12, `pip install -r requirements-motion.txt`, ffmpeg on PATH):

    python -m scripts.analyze_vehicle_footage <test-id> <camera-id> <source.mp4> <out_dir>

Method (all of it is classical computer vision; there is no human pose model anywhere in this file):
  1. Camera reference: Shi-Tomasi corners on static scene structure (the barrier face and a hanging target) are tracked
     with pyramidal Lucas-Kanade and a RANSAC similarity fit estimates apparent camera motion per frame.
  2. Vehicle region: a background-difference mask against frame 0 (empty scene), intersected with an analyst-chosen
     horizontal band, selects where corners may be placed. The band is recorded in analysis.json.
  3. Corners are detected once, at the initialisation frame, then followed forward with Lucas-Kanade. A point is dropped
     the moment its forward-backward error exceeds the threshold or it leaves the frame. Dropped points are never
     re-detected or interpolated, and every drop is logged with its reason.
  4. Per frame, a RANSAC similarity fit to the surviving points gives a dominant rigid motion. A point whose residual
     against that fit stays above the threshold is reported as "deviating from the dominant rigid fit". This is a
     pixel-space observation. It is not a deformation, crush or damage measurement.

Outputs: source.mp4, annotated.mp4, points.mp4, tracks.json, series.json, analysis.json.

Not claimed: calibrated distances, vehicle speed, force, crashworthiness, injury risk, structural safety.
Everything is in image-plane pixels (reported at the source's 1920 px width) or as a fraction of frame width.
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
import numpy as np

WORK_W = 960                 # tracking runs at half resolution; every output is rescaled to the source width
FB_MAX = 2.0                 # forward-backward error limit, working pixels
RIGID_INLIER_PX = 3.0        # RANSAC reprojection threshold, working pixels
DEVIATION_PX = 8.0           # residual against the dominant rigid fit that counts as a deviation, working pixels
DEVIATION_MIN_FRAMES = 5     # a point must exceed the residual this many frames in a row
BAND_Y = (0.24, 0.70)        # analyst-chosen vertical band of the frame that holds the vehicle body (fractions of height)
MAX_POINTS = 120
NOTICE = ("Pixel-space tracking from one fixed camera. Not calibrated. Not a deformation, force, speed, crashworthiness "
          "or injury measurement.")
LK = dict(winSize=(31, 31), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
TEAL, RED, PAPER, GREY = (123, 127, 10), (31, 50, 200), (239, 236, 232), (150, 150, 150)


def read_gray(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    gray = []
    ww, hh = WORK_W, round(h * WORK_W / w)
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        gray.append(cv2.cvtColor(cv2.resize(fr, (ww, hh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
    cap.release()
    return fps, w, h, gray


def lk_step(prev, cur, pts, guess=None):
    """Forward Lucas-Kanade plus a backward pass. `guess` is an (dx, dy) predictor that only seeds the search."""
    if guess is None:
        nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, **LK)
        back, st2, _ = cv2.calcOpticalFlowPyrLK(cur, prev, nxt, None, **LK)
    else:
        seed = pts + np.float32(guess)
        nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, seed.copy(), flags=cv2.OPTFLOW_USE_INITIAL_FLOW, **LK)
        back, st2, _ = cv2.calcOpticalFlowPyrLK(cur, prev, nxt, (pts).copy(), flags=cv2.OPTFLOW_USE_INITIAL_FLOW, **LK)
    fb = np.linalg.norm(back - pts, axis=2).ravel()
    return nxt, (st.ravel() == 1) & (st2.ravel() == 1), fb


def camera_motion(gray):
    """Cumulative similarity transform (frame 0 -> frame t) of static background corners, or None when too few survive."""
    h, w = gray[0].shape
    mask = np.zeros_like(gray[0])
    mask[int(.20 * h):int(.70 * h), 0:int(.14 * w)] = 255          # barrier face
    mask[int(.04 * h):int(.13 * h), int(.42 * w):int(.54 * w)] = 255  # hanging target
    p0 = cv2.goodFeaturesToTrack(gray[0], 200, 0.01, 8, mask=mask)
    pts, orig = p0.copy(), p0.copy()
    out, alive = [np.eye(3)], [len(pts)]
    for t in range(1, len(gray)):
        nxt, ok, fb = lk_step(gray[t - 1], gray[t], pts)
        keep = ok & (fb < 1.0)
        pts, orig = nxt[keep], orig[keep]
        alive.append(len(pts))
        M = None
        if len(pts) >= 6:
            M, _ = cv2.estimateAffinePartial2D(orig, pts, method=cv2.RANSAC, ransacReprojThreshold=1.5)
        out.append(np.vstack([M, [0, 0, 1]]) if M is not None else None)
    return out, alive, len(p0)


def foreground(gray, t, bg):
    d = cv2.absdiff(cv2.GaussianBlur(gray[t], (7, 7), 0), bg)
    m = (d > 28).astype(np.uint8) * 255
    return cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))


def band(shape):
    h = shape[0]
    return int(BAND_Y[0] * h), int(BAND_Y[1] * h)


def pick_init(gray):
    """First frame where the vehicle body is present and its leading edge has crossed 55% of the width, read from the mask."""
    h, w = gray[0].shape
    bg = cv2.GaussianBlur(gray[0], (7, 7), 0)
    y0, y1 = band(gray[0].shape)
    lead, area = [], []
    for t in range(len(gray)):
        m = foreground(gray, t, bg)[y0:y1]
        area.append(float((m > 0).mean()))
        cols = np.where((m > 0).sum(axis=0) > 0.25 * (y1 - y0))[0]
        lead.append(int(cols.min()) if len(cols) else None)
    enter = next((t for t, a in enumerate(area) if a > 0.04), None)
    init = next((t for t, l in enumerate(lead) if l is not None and l < 0.55 * w and area[t] > 0.12), None)
    return enter, init, lead, area


def vehicle_shift(gray, t, bg, y0, y1):
    """Predicted whole-vehicle shift between frames t-1 and t: phase correlation of the foreground-masked vehicle band.
    It only seeds Lucas-Kanade (the approach covers about 48 px per frame at 960 px); the tracked positions are still
    LK results that must pass the forward-backward check."""
    def prep(k):
        m = (foreground(gray, k, bg)[y0:y1] > 0).astype(np.float32)
        a = gray[k][y0:y1].astype(np.float32)
        return (a - (a[m > 0].mean() if m.any() else 0)) * m
    win = cv2.createHanningWindow((gray[0].shape[1], y1 - y0), cv2.CV_32F)
    (dx, dy), _ = cv2.phaseCorrelate(prep(t - 1), prep(t), win)
    return dx, dy


def track_vehicle(gray, init, cam):
    h, w = gray[0].shape
    bg = cv2.GaussianBlur(gray[0], (7, 7), 0)
    y0, y1 = band(gray[0].shape)
    mask = foreground(gray, init, bg)
    mask[:y0] = 0; mask[y1:] = 0
    mask = cv2.erode(mask, np.ones((15, 15), np.uint8))
    p0 = cv2.goodFeaturesToTrack(gray[init], MAX_POINTS, 0.01, 14, mask=mask)
    n = len(p0)
    T = len(gray)
    X = np.full((T, n, 2), np.nan)
    fbv = np.full((T, n), np.nan)
    X[init] = p0[:, 0]
    alive = np.ones(n, bool)
    lost = {}
    pts = p0.copy()
    for t in range(init + 1, T):
        idx = np.where(alive)[0]
        if not len(idx):
            break
        guess = vehicle_shift(gray, t, bg, y0, y1)
        nxt, ok, fb = lk_step(gray[t - 1], gray[t], pts, guess)
        inside = (nxt[:, 0, 0] >= 0) & (nxt[:, 0, 0] < w) & (nxt[:, 0, 1] >= 0) & (nxt[:, 0, 1] < h)
        good = ok & (fb < FB_MAX) & inside
        for j, i in enumerate(idx):
            if good[j]:
                X[t, i] = nxt[j, 0]; fbv[t, i] = fb[j]
            else:
                alive[i] = False
                lost[int(i)] = {"frame": t, "reason": "left_frame" if not inside[j] else "lk_failed" if not ok[j] else "fb_error_above_limit"}
        pts = nxt[good]
    return p0[:, 0], X, fbv, lost


def to_ref(X, cam):
    """Camera-compensated coordinates (frame-0 pixel frame). A frame with no camera estimate keeps raw coordinates and is flagged."""
    out = X.copy(); flag = np.zeros(len(X), bool)
    for t in range(len(X)):
        M = cam[t]
        if M is None:
            flag[t] = True
            continue
        Mi = np.linalg.inv(M)
        v = np.nan_to_num(X[t])
        out[t] = np.where(np.isnan(X[t]), np.nan, (Mi[:2, :2] @ v.T).T + Mi[:2, 2])
    return out, flag


def rigid_fit(P0, Pt):
    ok = ~np.isnan(Pt[:, 0])
    if ok.sum() < 6:
        return None, None, ok
    M, inl = cv2.estimateAffinePartial2D(P0[ok], Pt[ok], method=cv2.RANSAC, ransacReprojThreshold=RIGID_INLIER_PX)
    return M, inl, ok


def analyse(gray, init, p0, X, cam, fps):
    T, n = len(X), len(p0)
    R, camflag = to_ref(X, cam)
    P0 = R[init]
    res = np.full((T, n), np.nan)
    tx = np.full(T, np.nan); ty = np.full(T, np.nan); inl_ratio = np.full(T, np.nan)
    for t in range(init, T):
        M, inl, ok = rigid_fit(P0, R[t])
        if M is None:
            continue
        pred = (M[:, :2] @ P0.T).T + M[:, 2]
        res[t, ok] = np.linalg.norm(R[t][ok] - pred[ok], axis=1)
        c0 = np.nanmedian(P0[ok], axis=0)
        cp = (M[:, :2] @ c0) + M[:, 2]
        tx[t], ty[t] = cp[0] - c0[0], cp[1] - c0[1]
        inl_ratio[t] = float(inl.sum() / ok.sum())
    # sustained deviation per point
    over = res > DEVIATION_PX
    run = np.zeros(n, int); dev = np.zeros((T, n), bool)
    for t in range(init, T):
        run = np.where(over[t], run + 1, 0)
        dev[t] = run >= DEVIATION_MIN_FRAMES
    return R, camflag, res, tx, ty, inl_ratio, dev


def label_phases(init, T, first_dev, stop, fps):
    ms = lambda f: int(round(f * 1000 / fps))
    ph = []
    contact = first_dev if first_dev is not None else None
    ph.append(("approach", ms(init), ms(contact if contact else T - 1)))
    if contact is not None:
        end_c = stop if stop is not None and stop > contact else T - 1
        ph.append(("barrier_contact_window", ms(contact), ms(end_c)))
        if end_c < T - 1:
            ph.append(("post_contact_in_view", ms(end_c), ms(T - 1)))
    return [{"phase": p, "start_ms": a, "end_ms": b,
             "method": "rule-based on mask edge and rigid-fit translation; not an engineer's judgement"} for p, a, b in ph]


def render(src, out_dir, fps, w, h, init, X, R, dev, res, lost, edges, cam_alive_min):
    ww = WORK_W; sx = ww / WORK_W
    hh = round(h * WORK_W / w)
    cap = cv2.VideoCapture(src)
    tmp = Path(tempfile.mkdtemp())
    n = X.shape[1]
    d0 = np.sqrt((np.diff(R[init][edges], axis=1)[:, 0] ** 2).sum(axis=1))
    for t in range(X.shape[0]):
        ok, fr = cap.read()
        if not ok:
            break
        fr = cv2.resize(fr, (ww, hh), interpolation=cv2.INTER_AREA)
        black = np.zeros_like(fr)
        black[:] = (27, 20, 11)
        act = ~np.isnan(X[t, :, 0])
        nd = int((dev[t] & act).sum())
        if t >= init:
            for i in np.where(act)[0]:
                col = RED if dev[t, i] else TEAL
                trail = [X[k, i] for k in range(max(init, t - 8), t + 1) if not np.isnan(X[k, i, 0])]
                if len(trail) > 1:
                    cv2.polylines(fr, [np.array(trail, np.int32).reshape(-1, 1, 2)], False, col, 1, cv2.LINE_AA)
                cv2.circle(fr, tuple(int(v) for v in X[t, i]), 3, col, -1, cv2.LINE_AA)
            for k, (a, b) in enumerate(edges):
                if act[a] and act[b]:
                    L = float(np.linalg.norm(X[t, a] - X[t, b]))
                    r = L / d0[k] if d0[k] > 1 else 1.0
                    c = RED if abs(r - 1) > .25 else (GREY if abs(r - 1) > .08 else TEAL)
                    cv2.line(black, tuple(int(v) for v in X[t, a]), tuple(int(v) for v in X[t, b]), c, 1, cv2.LINE_AA)
            for i in np.where(act)[0]:
                cv2.circle(black, tuple(int(v) for v in X[t, i]), 3, RED if dev[t, i] else PAPER, -1, cv2.LINE_AA)
        txt = f"t {t * 1000 / fps / 1000:.3f} s   frame {t + 1}/{X.shape[0]}   tracked {int(act.sum())}/{n}   deviating {nd}"
        for img in (fr, black):
            cv2.putText(img, txt, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(img, txt, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, .55, (20, 20, 20), 1, cv2.LINE_AA)
        cv2.imwrite(str(tmp / f"a{t:04d}.jpg"), fr, [cv2.IMWRITE_JPEG_QUALITY, 92])
        cv2.imwrite(str(tmp / f"p{t:04d}.jpg"), black, [cv2.IMWRITE_JPEG_QUALITY, 92])
    cap.release()
    for tag, name in (("a", "annotated.mp4"), ("p", "points.mp4")):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", f"{fps:.5f}", "-i", str(tmp / f"{tag}%04d.jpg"),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(Path(out_dir) / name)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"scale={WORK_W}:-2", "-an", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(Path(out_dir) / "source.mp4")], check=True)
    shutil.rmtree(tmp, ignore_errors=True)


def main(test_id, camera_id, src, out_dir):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    fps, w, h, gray = read_gray(src)
    T = len(gray)
    scale = w / WORK_W
    cam, cam_alive, cam_n0 = camera_motion(gray)
    enter, init, lead, area = pick_init(gray)
    if init is None:
        raise SystemExit("no frame met the initialisation rule; nothing was tracked")
    p0, X, fbv, lost = track_vehicle(gray, init, cam)
    R, camflag, res, tx, ty, inl_ratio, dev = analyse(gray, init, p0, X, cam, fps)
    n = len(p0)
    act = ~np.isnan(X[:, :, 0])
    n_act = act.sum(axis=1)
    # point mesh from the initial Delaunay triangulation (connectivity only; lengths come from the tracks)
    sub = cv2.Subdiv2D((0, 0, gray[0].shape[1], gray[0].shape[0]))
    for p in p0:
        sub.insert((float(p[0]), float(p[1])))
    key = {(round(float(p[0]), 3), round(float(p[1]), 3)): i for i, p in enumerate(p0)}
    edges = set()
    for e in sub.getEdgeList():
        a = key.get((round(float(e[0]), 3), round(float(e[1]), 3))); b = key.get((round(float(e[2]), 3), round(float(e[3]), 3)))
        if a is not None and b is not None and a != b:
            L = float(np.linalg.norm(p0[a] - p0[b]))
            if L < 0.22 * WORK_W:
                edges.add((min(a, b), max(a, b)))
    edges = np.array(sorted(edges))
    # observations
    ms = lambda f: int(round(f * 1000 / fps))
    obs = []
    obs.append({"timestamp_ms": ms(enter), "kind": "vehicle_enters_view", "detail": "Foreground mask first covers more than 4% of the vehicle band.", "method": "background difference vs frame 0", "confidence": 0.9})
    obs.append({"timestamp_ms": ms(init), "kind": "tracking_initialised", "detail": f"{n} Shi-Tomasi corners placed on the vehicle region.", "method": "cv2.goodFeaturesToTrack", "confidence": 1.0})
    # leading edge of the foreground mask reaching the barrier face (measured on the mask, so dust can bias it)
    hit = next((t for t, l in enumerate(lead) if l is not None and t > init and l < 0.08 * WORK_W), None)
    if hit is not None:
        obs.append({"timestamp_ms": ms(hit), "kind": "leading_edge_reaches_barrier",
                    "detail": "The foreground mask's leading edge first comes within 8% of frame width of the left edge, where the barrier face sits.",
                    "method": "background-difference mask column scan", "confidence": 0.7})
    valid = np.where(~np.isnan(tx))[0]
    t_min = int(valid[np.nanargmin(tx[valid])])
    rebound = float(tx[-1] - tx[t_min]) * scale if not np.isnan(tx[-1]) else None
    obs.append({"timestamp_ms": ms(t_min), "kind": "rigid_fit_stops_advancing",
                "detail": (f"The dominant rigid fit reaches its largest leftward translation ({tx[t_min] * scale:.0f} px from the initial frame, "
                           f"source scale) and then moves back {rebound:.0f} px by the last frame." if rebound is not None else
                           f"The dominant rigid fit reaches its largest leftward translation ({tx[t_min] * scale:.0f} px from the initial frame)."),
                "method": "RANSAC similarity fit translation", "confidence": round(float(np.nanmean(inl_ratio[max(init, t_min - 3):t_min + 4])), 2)})
    dev_any = dev & act
    peak_t = int(np.argmax(dev_any.sum(axis=1)))
    obs.append({"timestamp_ms": ms(peak_t), "kind": "points_departing_rigid_fit_peak",
                "detail": (f"{int(dev_any[peak_t].sum())} of {int(n_act[peak_t])} tracked points sit more than {DEVIATION_PX * scale:.0f} px "
                           f"(source scale) from the dominant rigid fit. Wheels, shadow edges and the aperture effect on straight edges also do this, "
                           f"so treat these as candidates for engineer review, not as measured deformation."),
                "method": "RANSAC similarity fit residual, sustained over 5 frames", "confidence": round(float(np.nanmean(inl_ratio[init:])), 2)})
    drop = [(t, int(n_act[t - 3] - n_act[t])) for t in range(init + 3, T)]
    t_drop, big = max(drop, key=lambda d: d[1])
    if big >= 0.2 * n:
        obs.append({"timestamp_ms": ms(t_drop), "kind": "tracking_loss_event",
                    "detail": f"{big} of {int(n_act[t_drop - 3])} active points were dropped within 3 frames (forward-backward check or leaving the frame).",
                    "method": "forward-backward error and frame bounds", "confidence": 1.0})
    first_dev = hit
    stop = t_min
    camx = [abs(m[0, 2]) for m in cam if m is not None]; camy = [abs(m[1, 2]) for m in cam if m is not None]
    cam_max = float(max(max(camx), max(camy))) * scale
    obs.append({"timestamp_ms": ms(init), "kind": "camera_motion_estimate",
                "detail": f"Apparent camera motion from static background corners never exceeds {cam_max:.1f} px at source scale; {sum(1 for m in cam if m is None)} frame(s) had no estimate.",
                "method": "RANSAC similarity fit of barrier and target corners", "confidence": 0.8})
    phases = label_phases(init, T, first_dev, stop, fps)
    # series (source-scale px)
    surv = n_act / n
    def col(a): return [None if np.isnan(v) else round(float(v), 3) for v in a]
    t_ms = [ms(t) for t in range(T)]
    series = {"fps": fps, "t_ms": t_ms, "init_frame": init, "unit": "px at 1920 px source width",
              "tracked_points": [int(v) for v in n_act], "survival": col(surv),
              "rigid_translation_x_px": col(tx * scale), "rigid_translation_y_px": col(ty * scale),
              "rigid_inlier_ratio": col(inl_ratio),
              "deviation_p90_px": col([np.nanpercentile(res[t], 90) * scale if (~np.isnan(res[t])).sum() else np.nan for t in range(T)]),
              "deviating_points": [int((dev[t] & act[t]).sum()) for t in range(T)],
              "mean_fb_error_px": col([np.nanmean(fbv[t]) * scale if (~np.isnan(fbv[t])).sum() else np.nan for t in range(T)]),
              "camera_reference_points_alive": [int(v) for v in cam_alive],
              "camera_dx_px": [None if m is None else round(float(m[0, 2] * scale), 3) for m in cam],
              "camera_dy_px": [None if m is None else round(float(m[1, 2] * scale), 3) for m in cam],
              "leading_edge_x_frac": [None if l is None else round(l / WORK_W, 4) for l in lead]}
    tracks = {"clip_id": f"{test_id}-{camera_id}", "fps": fps, "width": w, "height": h, "frames": T, "init_frame": init,
              "points": [{"id": i, "x": col(X[:, i, 0] / WORK_W), "y": col(X[:, i, 1] / (gray[0].shape[0])),
                          "deviating": [bool(dev[t, i]) for t in range(T)],
                          "lost": lost.get(i)} for i in range(n)],
              "edges": edges.tolist(), "coordinates": "normalised to frame width (x) and height (y); not camera-compensated"}
    (out / "tracks.json").write_text(json.dumps(tracks, separators=(",", ":")))
    (out / "series.json").write_text(json.dumps(series, separators=(",", ":")))
    reasons = {}
    for v in lost.values():
        reasons[v["reason"]] = reasons.get(v["reason"], 0) + 1
    analysis = {"clip_id": f"{test_id}-{camera_id}", "notice": NOTICE,
                "inference": {"kind": "offline", "live_in_deployed_app": False,
                              "tool": f"OpenCV {cv2.__version__} goodFeaturesToTrack + calcOpticalFlowPyrLK + estimateAffinePartial2D (RANSAC)",
                              "numpy": np.__version__,
                              "human_pose_model": False},
                "video": {"frames": T, "fps": round(fps, 3), "width": w, "height": h, "seconds": round(T / fps, 3),
                          "sha256_of_downloaded_file": hashlib.sha256(Path(src).read_bytes()).hexdigest(), "downloaded_bytes": Path(src).stat().st_size},
                "parameters": {"work_width": WORK_W, "fb_max_px": FB_MAX, "rigid_inlier_px": RIGID_INLIER_PX, "deviation_px": DEVIATION_PX,
                               "deviation_min_frames": DEVIATION_MIN_FRAMES, "vehicle_band_y_fraction": list(BAND_Y), "max_points": MAX_POINTS},
                "tracking": {"points_initialised": n, "points_at_end": int(n_act[-1]), "lost_by_reason": reasons,
                             "no_reinitialisation": True, "no_interpolation": True,
                             "camera_reference_points_initial": int(cam_n0), "camera_reference_points_at_end": int(cam_alive[-1])},
                "phases": phases, "observations": sorted(obs, key=lambda o: o["timestamp_ms"]), "mesh_edges": int(len(edges))}
    (out / "analysis.json").write_text(json.dumps(analysis, indent=1))
    render(src, out, fps, w, h, init, X, R, dev, res, lost, edges, 0)
    print(json.dumps({"frames": T, "init": init, "points": n, "at_end": int(n_act[-1]), "lost": reasons, "first_dev": first_dev, "stop": stop,
                      "cam_max_px": round(cam_max, 2), "obs": [o["kind"] + "@" + str(o["timestamp_ms"]) for o in analysis["observations"]]}, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
