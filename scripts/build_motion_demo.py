"""Build the motion-demo summary the web app serves, from the real extracted angles. Run after scripts.analyze_golf_footage.

Writes static/media/golf/index.json (clips, provenance, license facts) and, per analyzed clip, comparison.json.
The reference is HYPOTHETICAL by design: "hold the address trunk angle through the swing". It is not elite data, not a coaching
standard, and no coach approved it; the approval field says so. A coach-approved reference would replace it."""
import json
from pathlib import Path

import numpy as np

from app.motion import compare_to_reference

ROOT = Path("static/media/golf")
CLIPS = {
    "6541665": {"title": "Side view, full body", "view": "side view, camera roughly level with the hips",
                "page": "https://www.pexels.com/video/a-woman-playing-golf-6541665/", "description_on_page": "Woman golfer swings on a sunny course, showcasing skill and grace"},
    "6541842": {"title": "Behind view, far limbs hidden", "view": "from behind the golfer",
                "page": "https://www.pexels.com/video/a-man-playing-golf-6541842/", "description_on_page": "Man hitting golf ball on a sunny day at a beautiful course."},
}
LICENSE = {"name": "Pexels License", "url": "https://www.pexels.com/license/", "creator": "Kampus Production", "creator_url": "https://www.pexels.com/@kampus/",
           "published_on_pexels": "2021-01-19", "attribution_required": False,
           "limits_noted": ["Identifiable people may not appear in a bad light or in a way that is offensive.", "Do not imply endorsement by the people shown.",
                            "Do not redistribute or sell the clip on other stock platforms or as an unaltered product."],
           "checked_on": "2026-12-15", "subject_age_note": "Pexels does not state subject age; the people appear to be adults (judged visually, not a Pexels attribute)."}


def series(angles, metric, t0, t1):
    return [(r["t_ms"], r["value"]) for r in angles if r["metric"] == metric and t0 <= r["t_ms"] <= t1]


def main():
    index = {"license": LICENSE, "clips": []}
    for cid, meta in CLIPS.items():
        a = json.loads((ROOT / cid / "analysis.json").read_text())
        ang = json.loads((ROOT / cid / "angles.json").read_text())["records"]
        entry = {"id": cid, **meta, "dir": f"/static/media/golf/{cid}", "frames": a["video"]["frames"], "fps": a["video"]["fps"],
                 "seconds": a["video"]["seconds"], "coverage": a["coverage_by_metric"], "phases": a["phases"], "phase_notes": a["phase_notes"],
                 "source_sha256": a["video"]["sha256_of_downloaded_file"], "inference": a["inference"], "comparison": None}
        if a["phases"]:
            ph = {p["phase"]: p for p in a["phases"]}
            t0, t1 = ph["backswing"]["start_ms"], ph["contact_window"]["end_ms"]
            addr = [v for _, v in series(ang, "trunk_lean", 0, ph["address"]["end_ms"])]
            sw = series(ang, "trunk_lean", t0, t1)
            if addr and len(sw) > 10:
                base = float(np.median(addr))
                ref = [(t, base) for t, _ in sw]
                cmp_ = compare_to_reference(sw, ref, "none: hypothetical reference, not coach-approved")
                cmp_.update({"metric": "trunk_lean", "window_ms": [t0, t1], "reference": {"kind": "hypothetical", "definition": "trunk angle held at its median address value",
                             "address_value_deg": round(base, 2)}, "measured_range_deg": [round(min(v for _, v in sw), 2), round(max(v for _, v in sw), 2)],
                             "samples_measured": len(sw), "series": [{"t_ms": t, "measured": v, "reference": round(base, 2)} for t, v in sw]})
                (ROOT / cid / "comparison.json").write_text(json.dumps(cmp_, separators=(",", ":")))
                entry["comparison"] = {k: v for k, v in cmp_.items() if k != "series"}
        index["clips"].append(entry)
    (ROOT / "index.json").write_text(json.dumps(index, indent=1))
    print(json.dumps([{k: c[k] for k in ("id", "comparison")} for c in index["clips"]], indent=1))


if __name__ == "__main__":
    main()
