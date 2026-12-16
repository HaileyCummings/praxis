"""Idempotent seed. Run as the owner/migration role: python -m scripts.seed

Creates (1) shared curated rubrics + embedded criteria with provenance, (2) the read-only curated
showcase organization, populated by running the REAL assessment pipeline on the built-in synthetic
plates (golf trend metrics are explicitly marked source='synthetic'), (3) optional private-tenant
users from COACH_KEY / SUBMITTER_KEY environment variables (only a SHA-256 hash is stored)."""
import asyncio
import json
import os
import sys
from pathlib import Path
from psycopg.types.json import Jsonb
from app import jobs, motion_sessions, neural
from app.db import Db
from app.embeddings import EMBEDDING_MODEL, embed, to_pg
from app.security import sha256
from app.seed_data import LICENSE, RUBRICS


NEURAL = neural.available()
ROOT = Path(__file__).resolve().parent.parent


async def seed(url: str) -> dict:
    db = Db(url, 2)
    await db.open()
    out = {}
    try:
        async with db.tx() as c:
            for (domain, version), (title, items) in RUBRICS.items():
                rid = (await (await c.execute(
                    """INSERT INTO rubrics (org_id, domain, version, title) VALUES (NULL,%s,%s,%s)
                       ON CONFLICT (org_id, domain, version) DO UPDATE SET title = EXCLUDED.title RETURNING id""",
                    (domain, version, title))).fetchone())["id"]
                for sid, stitle, content in items:
                    nv = to_pg(neural.embed(content)) if NEURAL else None
                    await c.execute(
                        """INSERT INTO knowledge (org_id, rubric_id, source_id, source_title, source_license, content, embedding, embedding_model,
                                                  embedding_neural, embedding_neural_model)
                           VALUES (NULL,%s,%s,%s,%s,%s,%s::vector,%s,%s::vector,%s)
                           ON CONFLICT (rubric_id, source_id) DO UPDATE SET content = EXCLUDED.content, embedding = EXCLUDED.embedding,
                             embedding_model = EXCLUDED.embedding_model, embedding_neural = EXCLUDED.embedding_neural,
                             embedding_neural_model = EXCLUDED.embedding_neural_model, ingested_at = now()""",
                        (rid, sid, stitle, LICENSE, content, to_pg(embed(content)), EMBEDDING_MODEL, nv, neural.NEURAL_MODEL if NEURAL else None))
            out["rubrics"] = {f"{d}-v{v}": r["id"] for r in await (await c.execute("SELECT id, domain, version FROM rubrics")).fetchall()
                              for d, v in [(r["domain"], r["version"])]}
            cur = await (await c.execute("SELECT id FROM organizations WHERE kind='curated' LIMIT 1")).fetchone()
            if cur:
                org = cur["id"]; fresh = False
            else:
                org = (await (await c.execute("INSERT INTO organizations (name, kind) VALUES ('Praxis curated showcase (synthetic)','curated') RETURNING id")).fetchone())["id"]
                fresh = True
        out["curated_org"] = org
        if fresh:
            async with db.tx(org) as c:
                ath = {}
                for n in ("Avery (fictional)", "Jordan (fictional)"):
                    ath[n] = (await (await c.execute("INSERT INTO athletes (org_id,name) VALUES (%s,%s) RETURNING id", (org, n))).fetchone())["id"]
                culinary = out["rubrics"]["culinary-v1"]; golf = out["rubrics"]["golf-v1"]
                # real pipeline over the synthetic plates, then a synthetic coach decision for each
                for i, (sample, decision, note) in enumerate([
                        ("even_golden", "approved", "Draft matches what I see in the measurements."),
                        ("pale", "approved", "Agree: under-seared. Next attempt: hotter pan."),
                        ("patchy", "approved", "Uneven colour confirmed; check pan contact."),
                        ("dark_photo", "rejected", "Photo unusable; resubmit with light.")]):
                    sub = await (await c.execute(
                        "INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                        (org, ath["Avery (fictional)"], culinary, f"curated-culinary-{i:03d}", f"sample:{sample}"))).fetchone()
                    res = await jobs.run_assess(c, org, {"submission_id": sub["id"], "sample": sample})
                    await c.execute("UPDATE assessments SET status=%s, final=ai_draft WHERE id=%s", (decision, res["assessment_id"]))
                    await c.execute("INSERT INTO reviews (org_id, assessment_id, decision, reviewer, notes) VALUES (%s,%s,%s,'curated-coach (synthetic)',%s)",
                                    (org, res["assessment_id"], decision, note))
                # synthetic golf trend: values are INVENTED for the showcase and flagged source='synthetic'
                for i, (elbow, knee) in enumerate([(148, 158), (152, 156), (157, 153), (161, 151), (163, 149), (166, 148)]):
                    sub = await (await c.execute(
                        "INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, recorded_at) VALUES (%s,%s,%s,%s, now() - make_interval(days => %s)) RETURNING id",
                        (org, ath["Jordan (fictional)"], golf, f"curated-golf-{i:03d}", 70 - i * 10))).fetchone()
                    a = await (await c.execute(
                        "INSERT INTO assessments (org_id, submission_id, status, ai_draft, final) VALUES (%s,%s,'approved',%s,%s) RETURNING id",
                        (org, sub["id"], Jsonb({"synthetic": True, "observations": []}), Jsonb({"synthetic": True, "observations": []})))).fetchone()
                    await c.execute("INSERT INTO reviews (org_id, assessment_id, decision, reviewer, notes) VALUES (%s,%s,'approved','curated-coach (synthetic)','synthetic record')", (org, a["id"]))
                    for metric, val in (("left_elbow", elbow), ("left_knee", knee)):
                        await c.execute(
                            """INSERT INTO metrics (org_id, assessment_id, metric, phase, value, unit, timestamp_ms, method, confidence, source)
                               VALUES (%s,%s,%s,'unlabeled',%s,'degrees',0,'synthetic showcase value',1.0,'synthetic')""",
                            (org, a["id"], metric, val))
                out["athletes"] = ath
        await seed_eval_queries(db)
        await seed_real_media(db, out)
        # Load the benchmark measured on the build machine so the evidence page reads it from the database.
        bench = Path(__file__).resolve().parent.parent / "docs" / "evidence" / "benchmark.json"
        if bench.exists():
            doc = json.loads(bench.read_text())
            async with db.tx() as c:
                have = await (await c.execute("SELECT 1 FROM evidence_runs WHERE kind='benchmark' LIMIT 1")).fetchone()
                if not have:
                    await c.execute("INSERT INTO evidence_runs (kind, environment, result) VALUES ('benchmark', %s, %s)",
                                    (Jsonb(doc["environment"]), Jsonb(doc)))
        keys = {r: os.environ.get(r.upper() + "_KEY") for r in ("coach", "submitter")}
        if any(keys.values()):
            async with db.tx() as c:
                t = await (await c.execute("SELECT id FROM organizations WHERE kind='tenant' LIMIT 1")).fetchone()
                tid = t["id"] if t else (await (await c.execute("INSERT INTO organizations (name, kind) VALUES ('Praxis private tenant','tenant') RETURNING id")).fetchone())["id"]
            async with db.tx(tid) as c:
                for role, key in keys.items():
                    if key:
                        if len(key) < 24:
                            raise SystemExit(f"{role.upper()}_KEY must be at least 24 characters")
                        await c.execute("INSERT INTO users (org_id, handle, role, key_hash) VALUES (%s,%s,%s,%s) ON CONFLICT (key_hash) DO NOTHING",
                                        (tid, role, role, sha256(key)))
            out["tenant_org"] = tid
    finally:
        await db.close()
    return out


async def seed_eval_queries(db: Db) -> None:
    """Shared evaluation queries with both embeddings, so retrieval quality can be measured in SQL (see app/sqllab.py)."""
    doc = json.loads((ROOT / "docs" / "evidence" / "retrieval_eval_queries.json").read_text())
    qs = doc["queries"]
    vecs = neural.embed_many([q["query"] for q in qs]) if NEURAL else None
    async with db.tx() as c:
        for i, q in enumerate(qs):
            await c.execute(
                """INSERT INTO eval_queries (query, expected_source_id, kind, embedding, embedding_model, embedding_neural, embedding_neural_model)
                   VALUES (%s,%s,%s,%s::vector,%s,%s::vector,%s)
                   ON CONFLICT (query) DO UPDATE SET expected_source_id = EXCLUDED.expected_source_id, kind = EXCLUDED.kind, embedding = EXCLUDED.embedding,
                     embedding_model = EXCLUDED.embedding_model, embedding_neural = EXCLUDED.embedding_neural,
                     embedding_neural_model = EXCLUDED.embedding_neural_model""",
                (q["query"], q["expected_source_id"], q["kind"], to_pg(embed(q["query"])), EMBEDDING_MODEL,
                 to_pg(vecs[i].tolist()) if NEURAL else None, neural.NEURAL_MODEL if NEURAL else None))


PHOTO_REVIEWS = {
    "plated_main": ("approved", "Matches what I see: wide colour range, no large dark region. The limits line is right."),
    "sushi_platter": ("approved", "Agree. Busy frame, mostly because of the platter and props."),
    "pancakes": ("approved", "Fine. Pale plate and syrup shine skew some of the colour numbers."),
    "dry_pasta": ("approved", "Nothing here says anything about doneness, and the draft does not claim any. Correct."),
    "dark_toast": ("approved", "The large dark area is worth a look. The model could not know whether it is char, and said so."),
    "leftovers": ("rejected", "This is a table after a meal, not a plated dish. Out of scope for this rubric."),
}
CLIP_REVIEWS = {
    "6541665": ("approved", "Measured ranges recorded. Phase times look right against the footage. No grade without an approved reference."),
    "6541842": ("approved", "Far-side joints are hidden from behind, so they are dropped. Phases withheld is the correct call here."),
}


DOMAIN_CLIP_REVIEWS = {
    ("automotive", "10000-19"): ("Mazda3 test article (NHTSA test 10000)", "approved",
                                 "Pixel-space only, as the draft says. The loss of most tracked points at contact is a real limit of this tracker, and it is stated. No claim about forces or safety."),
    ("gymnastics", "gym-6572845"): ("Morgan (fictional)", "approved",
                                    "Angle ranges and the timeline match what I see. Hidden limbs are dropped, not guessed. No score is implied."),
}


async def seed_real_media(db: Db, out: dict) -> None:
    """Idempotent: adds licensed-photo and real-footage assessments to the curated showcase, keyed by request_key, so an existing
    database gains them on redeploy without duplicating anything. Coach decisions here are synthetic and labelled so."""
    async with db.tx() as c:
        org = await (await c.execute("SELECT id FROM organizations WHERE kind='curated' LIMIT 1")).fetchone()
    if not org:
        return
    org = org["id"]
    async with db.tx(org) as c:
        ath = {r["name"]: r["id"] for r in await (await c.execute("SELECT id, name FROM athletes")).fetchall()}
        rub = {(r["domain"], r["version"]): r["id"] for r in await (await c.execute("SELECT id, domain, version FROM rubrics WHERE org_id IS NULL")).fetchall()}
        if "Riley (fictional)" not in ath:
            ath["Riley (fictional)"] = (await (await c.execute("INSERT INTO athletes (org_id, name) VALUES (%s,'Riley (fictional)') RETURNING id", (org,))).fetchone())["id"]
        added = 0
        async def review(aid, decision, note):
            await c.execute("UPDATE assessments SET status=%s, final=ai_draft WHERE id=%s AND status='draft'", (decision, aid))
            await c.execute("INSERT INTO reviews (org_id, assessment_id, decision, reviewer, notes) VALUES (%s,%s,%s,'curated-coach (synthetic)',%s)", (org, aid, decision, note))
        for key, (decision, note) in PHOTO_REVIEWS.items():
            rk = f"curated-photo-{key}"
            if await (await c.execute("SELECT 1 FROM submissions WHERE request_key=%s", (rk,))).fetchone():
                continue
            sub = await (await c.execute("INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                                         (org, ath["Avery (fictional)"], rub[("culinary", 2)], rk, f"sample:photo:{key}"))).fetchone()
            res = await jobs.run_assess(c, org, {"submission_id": sub["id"], "sample": f"photo:{key}"})
            await review(res["assessment_id"], decision, note)
            added += 1
        for clip, (decision, note) in CLIP_REVIEWS.items():
            rk = f"curated-clip-{clip}"
            if await (await c.execute("SELECT 1 FROM submissions WHERE request_key=%s", (rk,))).fetchone():
                continue
            sub = await (await c.execute("INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                                         (org, ath["Riley (fictional)"], rub[("golf", 1)], rk, f"clip:{clip}"))).fetchone()
            res = await motion_sessions.import_clip(c, org, {"id": sub["id"], "rubric_id": rub[("golf", 1)]}, clip, jobs.retrieve)
            await review(res["assessment_id"], decision, note)
            added += 1
        for (domain, clip), (subject, decision, note) in DOMAIN_CLIP_REVIEWS.items():
            if clip not in motion_sessions.DOMAINS[domain].clips():
                continue
            rk = f"curated-clip-{clip}"
            if await (await c.execute("SELECT 1 FROM submissions WHERE request_key=%s", (rk,))).fetchone():
                continue
            if subject not in ath:
                ath[subject] = (await (await c.execute("INSERT INTO athletes (org_id, name) VALUES (%s,%s) RETURNING id", (org, subject))).fetchone())["id"]
            sub = await (await c.execute("INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                                         (org, ath[subject], rub[(domain, 1)], rk, f"clip:{clip}"))).fetchone()
            res = await motion_sessions.import_clip(c, org, {"id": sub["id"], "rubric_id": rub[(domain, 1)]}, clip, jobs.retrieve)
            await review(res["assessment_id"], decision, note)
            added += 1
    out["real_media_records_added"] = added


if __name__ == "__main__":
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    print(asyncio.run(seed(url)))
