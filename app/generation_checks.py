"""Validators for model-generated feedback. A generated text is accepted only if all of these hold:
  * it parses as the expected JSON object and matches the schema;
  * every cited criterion id is one that retrieval returned for this assessment;
  * every number in the text can be traced to a stored measurement (rounded, or as a percentage of a ratio);
  * it makes no doneness, temperature, safety, speed, force or injury claim.
Failures are listed in `failures`; nothing is repaired or guessed."""
import json
import re

CLAIM_PHRASES = ("safe to eat", "unsafe", "undercooked", "overcooked", "raw inside", "cooked through", "cooked perfectly", "well done", "medium rare",
                 "internal temperature", "food poisoning", "delicious", "tasty", "bland", "swing speed", "clubhead speed", "ball speed", "injury risk", "risk of injury",
                 "force", "torque", "perfect swing", "poor swing", "bad technique")
NUM = re.compile(r"(?<![\w#.-])-?\d+(?:\.\d+)?%?")


def _flatten(v, out):
    if isinstance(v, dict):
        for x in v.values():
            _flatten(x, out)
    elif isinstance(v, (list, tuple)):
        for x in v:
            _flatten(x, out)
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        out.append(float(v))
    return out


def _traceable(n: float, pct: bool, allowed: list[float]) -> bool:
    for a in allowed:
        for cand in ((a, a * 100) if abs(a) <= 1.5 else (a,)):
            if abs(n - cand) <= max(0.51, 0.01 * abs(cand)):
                return True
        if pct and abs(a) <= 1.5 and abs(n - a * 100) <= 1.0:
            return True
    return False


def extract_json(raw: str):
    start = raw.find("{")
    if start < 0:
        return None
    depth, in_s, esc = 0, False, False
    for i in range(start, len(raw)):
        ch = raw[i]
        if in_s:
            esc = (ch == "\\" and not esc)
            if ch == '"' and not esc:
                in_s = False
            continue
        if ch == '"':
            in_s = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(raw[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def validate_generated(raw, allowed_ids: set[str], measurements: dict, require_points: bool = True) -> dict:
    doc = raw if isinstance(raw, dict) else extract_json(raw)
    failures: list[str] = []
    if doc is None:
        return {"ok": False, "failures": ["schema: output is not a parseable JSON object"], "parsed": None}
    if not isinstance(doc.get("summary"), str) or not doc["summary"].strip():
        failures.append("schema: missing summary")
    pts = doc.get("points", [])
    if not isinstance(pts, list) or (require_points and not pts):
        failures.append("schema: points must be a non-empty list")
        pts = []
    qs = doc.get("questions_for_coach", [])
    if not isinstance(qs, list) or not all(isinstance(q, str) for q in qs):
        failures.append("schema: questions_for_coach must be a list of strings")
        qs = []
    texts = [doc.get("summary", "") if isinstance(doc.get("summary"), str) else ""] + list(qs)
    for p in pts:
        if not isinstance(p, dict) or not isinstance(p.get("text"), str) or not isinstance(p.get("criterion"), str):
            failures.append("schema: each point needs a criterion and text")
            continue
        if p["criterion"] not in allowed_ids:
            failures.append(f"criterion: {p['criterion']!r} was not retrieved for this assessment")
        texts.append(p["text"])
    blob = " ".join(texts)
    allowed = _flatten(measurements, [])
    for m in NUM.findall(blob):
        n = float(m.rstrip("%"))
        if not _traceable(n, m.endswith("%"), allowed):
            failures.append(f"number: {m} does not match any stored measurement")
    low = blob.lower()
    for ph in CLAIM_PHRASES:
        if ph in low:
            failures.append(f"claim: contains {ph!r}")
    return {"ok": not failures, "failures": sorted(set(failures)), "parsed": doc}
