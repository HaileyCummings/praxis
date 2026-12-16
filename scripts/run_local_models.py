"""Run two small open-source models locally and record their outputs, with provenance, for replay on the public site.

    python -m scripts.run_local_models --db $MIGRATION_DATABASE_URL --models /path/to/models

  * SmolVLM-256M-Instruct (Apache-2.0), a vision-language model: writes a short DESCRIPTION of each food photo.
  * Qwen2.5-0.5B-Instruct (Apache-2.0), an instruction model: writes structured feedback for the coach from the RETRIEVED criteria and the
    MEASUREMENTS already stored in the assessment draft. Run twice per input: grounded (criteria + measurements) and ungrounded
    (no criteria, no measurements) so the effect of grounding is measured, not assumed.

Every generated text goes through validators (app/generation_checks.py): JSON schema, criterion ids drawn from the retrieved set, every
number traceable to a measurement, and no doneness / temperature / safety claims. An output that fails is stored with its failures and is
never shown as feedback. Nothing here runs on the web service: it needs PyTorch and about 2 GB of memory.

Decoding is greedy (no sampling), so a rerun on the same machine and library versions gives the same text."""
import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

import psycopg

from app.generation_checks import validate_generated

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = ("You help a coach review automated image or motion measurements. Use only the facts given under CRITERIA and MEASUREMENTS. "
          "Never state doneness, internal temperature, food safety, taste, speed, force or injury risk. Never invent numbers. Reply with one JSON object and nothing else.")
SCHEMA = ('{"summary": "<= 50 words on what was measured", "points": [{"criterion": "<one id copied from CRITERIA>", "text": "<= 30 words that quote a measured number"}], '
          '"questions_for_coach": ["<= 20 words"]}')


def load_inputs(url: str):
    """Assessment drafts the pipeline already produced for the curated showcase: photos and clips, with retrieved criteria text."""
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as c:
        org = c.execute("SELECT id FROM organizations WHERE kind='curated'").fetchone()["id"]
        c.execute("SELECT set_config('app.org_id', %s, false)", (str(org),))
        rows = c.execute("""SELECT s.media_ref, a.ai_draft FROM assessments a JOIN submissions s ON s.org_id=a.org_id AND s.id=a.submission_id
                            WHERE s.request_key LIKE 'curated-photo-%' OR s.request_key LIKE 'curated-clip-%' ORDER BY s.id""").fetchall()
        text = {r["source_id"]: r["content"] for r in c.execute("SELECT source_id, content FROM knowledge WHERE org_id IS NULL").fetchall()}
    out = []
    for r in rows:
        d = r["ai_draft"]
        if d.get("abstain"):
            continue
        ref = r["media_ref"].split(":", 1)[1]
        kind, key = ref.split(":", 1) if ":" in ref else ("clip", ref)
        ids = [x["source_id"] for x in d["retrieved"]]
        meas = d["measurements"]
        if kind == "clip":     # keep only metrics with enough visible frames, and only their summary numbers
            meas = {k: v for k, v in meas.items() if isinstance(v, dict) and v.get("n", 0) >= 30}
        out.append({"kind": kind, "key": key, "retrieved_ids": ids, "criteria": {i: text[i] for i in ids}, "measurements": meas,
                    "findings": [{"criterion": o.get("criterion_source_id") or o.get("source_id"), "finding": o.get("finding"),
                                  "evidence": {e["name"]: e["value"] for e in o.get("evidence", [])}} for o in d["observations"]]})
    return out


def prompt_grounded(x):
    crit = "\n".join(f"- {i}: {t}" for i, t in x["criteria"].items())
    meas = json.dumps(x["measurements"], indent=0)
    finds = "\n".join(f"- {f['criterion']}: {f['finding']} {f['evidence']}" for f in x["findings"])
    return f"CRITERIA:\n{crit}\n\nMEASUREMENTS:\n{meas}\n\nRULE-BASED FINDINGS:\n{finds}\n\nWrite this JSON object:\n{SCHEMA}"


def prompt_ungrounded(x):
    what = "a photograph of a plated dish" if x["kind"] == "photo" else "a video of a golf swing"
    return f"A system analyzed {what}. Write feedback for the coach as this JSON object:\n{SCHEMA}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", default=str(ROOT / "static" / "media" / "food" / "model_outputs.json"))
    a = ap.parse_args()
    import torch
    import transformers
    from PIL import Image
    from transformers import AutoModelForCausalLM, AutoModelForVision2Seq, AutoProcessor, AutoTokenizer
    torch.set_num_threads(2)
    torch.manual_seed(0)
    models = Path(a.models)
    inputs = load_inputs(a.db)
    register = {p["key"]: p for p in json.loads((ROOT / "static/media/food/register.json").read_text())["photos"]}
    result = {"photos": {}, "clips": {}}
    prov = {"run_date": time.strftime("%Y-%m-%d"), "hardware": f"{platform.processor() or platform.machine()}, 2 CPU threads, no GPU", "python": platform.python_version(),
            "torch": torch.__version__, "transformers": transformers.__version__, "decoding": "greedy (do_sample=False), repetition_penalty 1.05 for the instruction model",
            "ran_on": "build machine, offline; replayed by the web service, never run there",
            "models": {}}

    # ---- vision-language descriptions ------------------------------------------------------------------------------
    vdir = models / "SmolVLM-256M-Instruct"
    proc = AutoProcessor.from_pretrained(vdir)
    vlm = AutoModelForVision2Seq.from_pretrained(vdir, torch_dtype=torch.float32).eval()
    prov["models"]["vision_language"] = {"name": "HuggingFaceTB/SmolVLM-256M-Instruct", "license": "Apache-2.0", "weights_sha256": hashlib.sha256((vdir / "model.safetensors").read_bytes()).hexdigest(),
                                         "source": "https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct"}
    ask = "Describe the food and the plate in this photo in two short sentences. Only describe what is visible."
    for x in [i for i in inputs if i["kind"] == "photo"]:
        img = Image.open(ROOT / "static/media/food" / f"{register[x['key']]['id']}.jpg").convert("RGB")
        msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": ask}]}]
        t0 = time.time()
        enc = proc(text=proc.apply_chat_template(msgs, add_generation_prompt=True), images=[img], return_tensors="pt")
        with torch.no_grad():
            ids = vlm.generate(**enc, max_new_tokens=80, do_sample=False)
        txt = proc.batch_decode(ids[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)[0].strip()
        chk = validate_generated({"summary": txt, "points": [], "questions_for_coach": []}, allowed_ids=set(), measurements={}, require_points=False)
        result["photos"].setdefault(x["key"], {})["description"] = {"text": txt, "seconds": round(time.time() - t0, 1), "claim_check_passed": chk["ok"], "failures": chk["failures"],
                                                                     "status": "descriptive caption from a small model; may contain errors; never used to grade"}
        print("VLM", x["key"], round(time.time() - t0, 1), "s:", txt[:100], flush=True)
    del vlm

    # ---- instruction model: grounded vs ungrounded --------------------------------------------------------------------
    qdir = models / "Qwen2.5-0.5B-Instruct"
    tok = AutoTokenizer.from_pretrained(qdir)
    lm = AutoModelForCausalLM.from_pretrained(qdir, torch_dtype=torch.float32).eval()
    prov["models"]["instruction"] = {"name": "Qwen/Qwen2.5-0.5B-Instruct", "license": "Apache-2.0", "weights_sha256": hashlib.sha256((qdir / "model.safetensors").read_bytes()).hexdigest(),
                                     "source": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct"}
    stats = {"grounded": [], "ungrounded": []}
    for x in inputs:
        for cond, pr in (("grounded", prompt_grounded(x)), ("ungrounded", prompt_ungrounded(x))):
            chat = tok.apply_chat_template([{"role": "system", "content": SYSTEM}, {"role": "user", "content": pr}], tokenize=False, add_generation_prompt=True)
            enc = tok(chat, return_tensors="pt")
            t0 = time.time()
            with torch.no_grad():
                ids = lm.generate(**enc, max_new_tokens=320, do_sample=False, repetition_penalty=1.05)
            raw = tok.decode(ids[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()
            chk = validate_generated(raw, allowed_ids=set(x["retrieved_ids"]) if cond == "grounded" else set(x["retrieved_ids"]), measurements=x["measurements"] | {f["criterion"]: f["evidence"] for f in x["findings"]})
            rec = {"condition": cond, "raw_output": raw, "validated": chk["ok"], "failures": chk["failures"], "parsed": chk["parsed"], "seconds": round(time.time() - t0, 1),
                   "prompt_tokens": int(enc["input_ids"].shape[1]), "output_tokens": int(ids.shape[1] - enc["input_ids"].shape[1])}
            stats[cond].append(chk)
            (result["photos"] if x["kind"] == "photo" else result["clips"]).setdefault(x["key"], {})[cond] = rec
            print("LM", x["kind"], x["key"], cond, "ok" if chk["ok"] else "FAIL " + "; ".join(chk["failures"])[:140], rec["seconds"], "s", flush=True)

    def rate(lst, f):
        return round(sum(1 for c in lst if f(c)) / len(lst), 3) if lst else None
    evalr = {c: {"n": len(v), "json_parsed": rate(v, lambda c: c["parsed"] is not None), "all_checks_passed": rate(v, lambda c: c["ok"]),
                 "invented_numbers": rate(v, lambda c: any(f.startswith("number") for f in c["failures"])),
                 "unsupported_claims": rate(v, lambda c: any(f.startswith("claim") for f in c["failures"])),
                 "uncited_or_unretrieved_criteria": rate(v, lambda c: any(f.startswith("criterion") for f in c["failures"]))} for c, v in stats.items()}
    prov["evaluation"] = {"inputs": len(inputs), "note": "Prompts were written and adjusted while looking at these same inputs, so rates describe this prototype, not the model in general.", **evalr}
    result["provenance"] = prov
    Path(a.out).write_text(json.dumps(result, indent=1))
    (ROOT / "docs" / "evidence" / "local_models_eval.json").write_text(json.dumps(prov, indent=1))
    print(json.dumps(prov["evaluation"], indent=1))


if __name__ == "__main__":
    main()
