"""Motion pipeline tests. Landmark detection is injected (scripted), so these verify OUR logic - timestamps,
occlusion handling, angle maths, rendering, encoding, input validation - not MediaPipe's accuracy."""
import json
import subprocess
from pathlib import Path
import cv2
import numpy as np
import pytest
from app import motion
from app.motion import InvalidVideo, analyze, angle_records, compare_to_reference, frame_ts_ms, joint_angle, probe

W, H = 320, 240


def lm_template(vis=0.99):
    lm = [(0.5, 0.5, 0.0)] * 33
    lm = list(lm)
    # right-angle left elbow: shoulder above elbow, wrist to the right of elbow
    lm[11] = (0.40, 0.30, vis); lm[13] = (0.40, 0.50, vis); lm[15] = (0.60, 0.50, vis)
    lm[12] = (0.60, 0.30, vis); lm[14] = (0.60, 0.50, vis); lm[16] = (0.60, 0.70, vis)
    lm[23] = (0.45, 0.60, vis); lm[25] = (0.45, 0.80, vis); lm[27] = (0.45, 0.95, vis)
    lm[24] = (0.55, 0.60, vis); lm[26] = (0.55, 0.80, vis); lm[28] = (0.55, 0.95, vis)
    return lm


def make_video(path, frames=12, fps=24.0, w=W, h=H):
    wr = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(frames):
        wr.write(np.full((h, w, 3), 40 + i * 5, np.uint8))
    wr.release()


def ffprobe(path, field):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", f"stream={field}", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return out


# ---- geometry ---------------------------------------------------------------------------------
def test_right_angle(): assert joint_angle([1, 0], [0, 0], [0, 1]) == pytest.approx(90)
def test_straight(): assert joint_angle([-1, 0], [0, 0], [1, 0]) == pytest.approx(180)
def test_acute(): assert joint_angle([1, 0], [0, 0], [1, 1]) == pytest.approx(45)
def test_degenerate():
    with pytest.raises(ValueError): joint_angle([0, 0], [0, 0], [1, 0])


# ---- timestamps ---------------------------------------------------------------------------------
@pytest.mark.parametrize("i,fps,ms", [(0, 30, 0), (3, 30, 100), (30, 30, 1000), (1, 29.97, 33), (300, 29.97, 10010), (5, 24, 208)])
def test_timestamps(i, fps, ms): assert frame_ts_ms(i, fps) == ms
@pytest.mark.parametrize("fps", [0, -1, float("nan"), float("inf")])
def test_timestamp_rejects_bad_fps(fps):
    with pytest.raises(ValueError): frame_ts_ms(1, fps)


# ---- occlusion: dropped, never interpolated ----------------------------------------------------------
def test_angles_from_scripted_landmarks():
    recs, dropped = angle_records(lm_template(), 100, W, H)
    byname = {r["metric"]: r for r in recs}
    assert dropped == [] and set(byname) == set(motion.JOINTS)
    assert byname["left_elbow"]["value"] == pytest.approx(90, abs=0.01)
    r = byname["left_knee"]
    assert r["timestamp_ms"] == 100 and r["unit"] == "degrees" and r["phase"] == "unlabeled" and r["source"] == "measured" and "2D" in r["method"]


def test_occluded_landmark_drops_only_its_joints():
    lm = lm_template(); lm[15] = (0.6, 0.5, 0.30)           # left wrist occluded
    recs, dropped = angle_records(lm, 0, W, H)
    assert dropped == ["left_elbow"] and "left_elbow" not in {r["metric"] for r in recs} and len(recs) == 3


def test_threshold_boundary_is_inclusive_of_min_visibility():
    assert angle_records(lm_template(0.65), 0, W, H)[1] == []
    assert len(angle_records(lm_template(0.649), 0, W, H)[1]) == 4


def test_degenerate_landmarks_are_dropped_not_crashed():
    lm = lm_template(); lm[13] = lm[11]; lm[15] = lm[11]
    assert "left_elbow" in angle_records(lm, 0, W, H)[1]


# ---- invalid video ---------------------------------------------------------------------------------
def test_invalid_inputs(tmp_path):
    with pytest.raises(InvalidVideo): probe(str(tmp_path / "missing.mp4"))
    (tmp_path / "empty.mp4").write_bytes(b"")
    with pytest.raises(InvalidVideo): probe(str(tmp_path / "empty.mp4"))
    (tmp_path / "junk.mp4").write_bytes(b"this is not a video" * 100)
    with pytest.raises(InvalidVideo): probe(str(tmp_path / "junk.mp4"))
    (tmp_path / "text.mp4").write_text("hello")
    with pytest.raises(InvalidVideo): analyze(str(tmp_path / "text.mp4"), str(tmp_path / "o"), backend=lambda f: None)


def test_too_long_video_rejected(tmp_path, monkeypatch):
    p = tmp_path / "v.mp4"; make_video(p, frames=24)
    monkeypatch.setattr(motion, "MAX_FRAMES", 10)
    with pytest.raises(InvalidVideo, match="too long"): probe(str(p))


# ---- end to end with scripted landmarks ------------------------------------------------------------------
def test_end_to_end_overlay_skeleton_h264_and_metrics(tmp_path):
    src = tmp_path / "in.mp4"; make_video(src, frames=12, fps=24.0)
    calls = {"n": 0}
    def backend(frame):
        calls["n"] += 1
        n = calls["n"]
        if n in (4, 5): return None                            # no person in two frames
        lm = lm_template()
        if n >= 9: lm[15] = (0.6, 0.5, 0.2)                    # wrist occluded for the last frames
        return lm
    doc = analyze(str(src), str(tmp_path / "out"), backend=backend, provenance={"clip": "scripted-test"})
    out = tmp_path / "out"
    for name in ("overlay.mp4", "skeleton.mp4", "metrics.json"):
        assert (out / name).stat().st_size > 0
    assert ffprobe(out / "overlay.mp4", "codec_name") == "h264" and ffprobe(out / "overlay.mp4", "pix_fmt") == "yuv420p"
    assert ffprobe(out / "skeleton.mp4", "codec_name") == "h264"
    assert doc["video"]["frames"] == 12 and doc["frames_with_pose"] == 10
    ts = sorted({r["timestamp_ms"] for r in doc["records"]})
    assert ts[0] == 0 and 125 not in ts and 167 not in ts            # frames 4,5 (index 3,4) had no person -> t=125,167 absent
    assert 208 in ts or 250 in ts
    elbow = [r for r in doc["records"] if r["metric"] == "left_elbow"]
    assert max(r["timestamp_ms"] for r in elbow) < 8 * 1000 / 24 + 1      # occluded from the 9th frame: never interpolated
    assert doc["coverage"]["left_elbow"] < doc["coverage"]["left_knee"] < 1.0
    assert json.loads((out / "metrics.json").read_text())["provenance"] == {"clip": "scripted-test"}
    assert len(doc["video"]["sha256"]) == 64 and "not calibrated" in doc["notice"]


def test_no_person_anywhere_yields_no_records(tmp_path):
    src = tmp_path / "in.mp4"; make_video(src)
    doc = analyze(str(src), str(tmp_path / "o"), backend=lambda f: None)
    assert doc["records"] == [] and doc["frames_with_pose"] == 0 and set(doc["coverage"].values()) == {0.0}


# ---- reference comparison ---------------------------------------------------------------------------------
def test_reference_requires_coach_approval():
    s = [(0, 100.0), (100, 120.0)]
    with pytest.raises(PermissionError): compare_to_reference(s, s, None)


def test_identical_series_have_zero_difference_and_offset_is_reported():
    s = [(i * 33, 100.0 + i) for i in range(30)]
    same = compare_to_reference(s, s, "coach-a")
    assert same["mean_abs_diff_deg"] == 0 and same["max_abs_diff_deg"] == 0
    shifted = compare_to_reference([(t, v + 7) for t, v in s], s, "coach-a")
    assert shifted["mean_abs_diff_deg"] == pytest.approx(7, abs=0.01)


def test_comparison_normalises_time_so_clips_of_different_length_compare():
    fast = [(i * 20, 100.0 + i * 3) for i in range(11)]       # 200 ms
    slow = [(i * 100, 100.0 + i * 3) for i in range(11)]      # 1000 ms, same shape
    assert compare_to_reference(fast, slow, "coach-a")["max_abs_diff_deg"] == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize("bad", [[], [(0, 1.0)], [(5, 1.0), (5, 2.0)]])
def test_comparison_rejects_unusable_series(bad):
    with pytest.raises(ValueError): compare_to_reference(bad, [(0, 1.0), (1, 2.0)], "coach-a")


# ---- recorded angles vs scripted ground truth (synthetic, pixel-exact geometry) -----------------------------
def test_pipeline_angles_match_scripted_truth_and_occlusion_gap(tmp_path):
    """The synthetic demo's landmarks are built from known joint angles. The pipeline must recover them."""
    from scripts import make_synthetic_motion_demo as demo
    W_, H_ = demo.W, demo.H
    src = tmp_path / "s.mp4"
    wr = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), demo.FPS, (W_, H_))
    for _ in range(demo.N): wr.write(np.full((H_, W_, 3), 70, np.uint8))
    wr.release()
    it = iter(range(demo.N))
    doc = analyze(str(src), str(tmp_path / "o"), backend=lambda f: demo.pose(next(it)))
    for r in doc["records"]:
        if r["metric"] in ("left_elbow", "left_knee"):
            i = round(r["timestamp_ms"] * demo.FPS / 1000)
            truth = demo.scripted_angles(i)[0 if r["metric"] == "left_elbow" else 1]
            assert abs(r["value"] - truth) < 0.05, (r["metric"], i, r["value"], truth)
    elbow_ts = [r["timestamp_ms"] for r in doc["records"] if r["metric"] == "left_elbow"]
    assert not any(round(40 * 1000 / demo.FPS) <= t < round(50 * 1000 / demo.FPS) for t in elbow_ts)   # occluded frames 40-49: no values
    assert doc["coverage"]["left_elbow"] == pytest.approx(86 / 96, abs=0.001)
