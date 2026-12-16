"""Fail if any evidence link points at a file or test that doesn't exist."""
import json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
bad = []
m = json.loads((ROOT / "docs/evidence/competency_map.json").read_text())
for s in m["skills"]:
    for x in s["code"] + s["evidence"]:
        p = ROOT / x["path"]
        if not p.is_file(): bad.append(f"missing file {x['path']}"); continue
        if x["label"].startswith("test_") and not re.search(r"def " + re.escape(x["label"]), p.read_text()): bad.append(f"missing test {x['label']} in {x['path']}")
print("evidence links checked:", sum(len(s["code"]) + len(s["evidence"]) for s in m["skills"]), "problems:", bad or "none")
sys.exit(1 if bad else 0)
