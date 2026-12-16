"""Builds the labelled SYNTHETIC motion demo: a drawn stick figure whose left elbow flexes on a script. The
'landmarks' are computed from that script and injected, so no pose DETECTION happens here. It demonstrates the
overlay / skeleton / timestamped-metrics pipeline end to end. It is NOT footage of a person and NOT a swing."""
import json, math, shutil, sys, tempfile
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import motion

W, H, FPS, N = 480, 360, 24.0, 96
OUT = Path(__file__).resolve().parent.parent / "static" / "media"

def scripted_angles(i):
    t = i / (N - 1)
    return 150 - 90 * math.sin(math.pi * t), 165 - 25 * math.sin(2 * math.pi * t) ** 2   # elbow, knee (degrees)

def pose(i):
    """Landmarks built in PIXEL geometry (so the true joint angles are exactly the scripted ones), then normalised."""
    elbow, knee = scripted_angles(i)
    P = lambda x, y, v=.98: (x / W, y / H, v)
    cx, L = W / 2, 0.15 * H                                   # segment length in pixels
    sh_l, sh_r = (cx - 38, 100), (cx + 38, 100)
    hip_l, hip_r = (cx - 24, 200), (cx + 24, 200)
    el = (sh_l[0], sh_l[1] + L)                               # upper arm points down from the shoulder
    a = math.radians(elbow)                                   # interior angle at the elbow
    wr = (el[0] + L * math.sin(a), el[1] - L * math.cos(a))   # elbow->shoulder is (0,-1); forearm makes angle a with it
    k = math.radians(knee)
    kn = (hip_l[0], hip_l[1] + L)
    an = (kn[0] + L * math.sin(k), kn[1] - L * math.cos(k))   # same construction as the elbow: knee->hip is (0,-1)
    lm = [(0.5, 0.5, 0.0)] * 33; lm = list(lm)
    lm[11], lm[13], lm[15] = P(*sh_l), P(*el), P(*wr)
    lm[12], lm[14], lm[16] = P(*sh_r), P(sh_r[0], sh_r[1] + L), P(sh_r[0], sh_r[1] + 2 * L)
    lm[23], lm[25], lm[27] = P(*hip_l), P(*kn), P(*an)
    lm[24], lm[26], lm[28] = P(*hip_r), P(hip_r[0], hip_r[1] + L), P(hip_r[0], hip_r[1] + 2 * L)
    if 40 <= i < 50: lm[15] = (lm[15][0], lm[15][1], .30)     # scripted occlusion of the left wrist: the metric must be DROPPED
    return lm

def main():
    d = Path(tempfile.mkdtemp()); src = d / "src.mp4"
    w = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    for i in range(N):
        f = np.full((H, W, 3), (70, 74, 78), np.uint8)
        cv2.putText(f, "SYNTHETIC stick figure (scripted landmarks, no person, no detection)", (10, H - 30), cv2.FONT_HERSHEY_SIMPLEX, .42, (200, 200, 200), 1, cv2.LINE_AA)
        lm = pose(i)
        for a, b in motion.EDGES:
            cv2.line(f, (int(lm[a][0] * W), int(lm[a][1] * H)), (int(lm[b][0] * W), int(lm[b][1] * H)), (150, 150, 150), 6, cv2.LINE_AA)
        w.write(f)
    w.release()
    it = iter(range(N))
    doc = motion.analyze(str(src), str(d / "out"), backend=lambda frame: pose(next(it)),
                         provenance={"kind": "synthetic-scripted", "claim": "pipeline demonstration only; not pose detection, not a person, not a swing"})
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy(d / "out" / "overlay.mp4", OUT / "synthetic_overlay.mp4"); shutil.copy(d / "out" / "skeleton.mp4", OUT / "synthetic_skeleton.mp4")
    (OUT / "synthetic_metrics.json").write_text(json.dumps(doc))
    print({k: doc[k] for k in ("frames_with_pose", "coverage")}, len(doc["records"]), "records")
if __name__ == "__main__":
    main()
