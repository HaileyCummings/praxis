"""Run the whole suite N times against the TEST_ADMIN_DSN Postgres and write docs/evidence/test_results.json.
Counts come from pytest's JUnit XML, not from anything typed here. The mutation table is recorded by hand
(see MUTATIONS) and is labelled that way in the output."""
import datetime, json, os, subprocess, sys, tempfile, xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
import psycopg

ROOT = Path(__file__).resolve().parent.parent
RUNS = int(os.environ.get("RUNS", "3"))
MUTATIONS = [
    {"change": "Visibility check '<' changed to '<=' in motion.angle_records", "result": "Caught: 1 test failed (boundary test)."},
    {"change": "Removed the status='draft' guard from the review UPDATE", "result": "Not caught on its own, by design: UNIQUE (org_id, assessment_id) on reviews independently rejects a second review and rolls the transaction back. The guard is defense in depth."},
    {"change": "Removed the status guard AND the UNIQUE constraint on reviews", "result": "Caught: the concurrent-review test failed (12 requests returned 200, expected 1)."},
    {"change": "Removed the per-transaction tenant setting (app.org_id)", "result": "Caught: tenant tests errored immediately."},
    {"change": "Disabled the 'cited source was retrieved' validator", "result": "Caught: 1 test failed."},
]

def once():
    with tempfile.NamedTemporaryFile(suffix=".xml") as f:
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={f.name}", "tests"], cwd=ROOT, check=False, capture_output=True)
        root = ET.parse(f.name).getroot()
    cases = list(root.iter("testcase"))
    failed = [c for c in cases if c.find("failure") is not None or c.find("error") is not None]
    suites = Counter(c.get("classname", "").split(".")[-1] for c in cases if c not in failed)
    return len(cases) - len(failed), len(failed), suites

def main():
    results = [once() for _ in range(RUNS)]
    passed, failed, suites = results[-1]
    c = psycopg.connect(os.environ["TEST_ADMIN_DSN"])
    env = {"postgres": c.execute("SHOW server_version").fetchone()[0], "pgvector": c.execute("SELECT default_version FROM pg_available_extensions WHERE name='vector'").fetchone()[0],
           "python": sys.version.split()[0]}
    doc = {"run_at": datetime.datetime.now(datetime.timezone.utc).strftime("%B %d, %Y %H:%M UTC"), "passed": passed, "failed": failed, "environment": env,
           "suites": [{"name": k, "passed": v} for k, v in sorted(suites.items())],
           "stability": f"{RUNS} consecutive full runs: " + ", ".join(f"{p} passed/{f} failed" for p, f, _ in results),
           "mutations": MUTATIONS, "mutations_recorded": "by hand during the build, not by this script",
           "not_covered": ["MediaPipe accuracy on footage beyond the two sample clips", "Render free-tier behaviour (checked by the live self-check and recorded in docs/DEPLOYMENT_RESULTS.md)", "Browser rendering (checked separately with a headless browser and in the deployed site)"]}
    out = ROOT / "docs" / "evidence" / "test_results.json"; out.write_text(json.dumps(doc, indent=2))
    print(json.dumps({k: doc[k] for k in ("passed", "failed", "stability")}, indent=2), suites)
    sys.exit(1 if failed else 0)

main()
