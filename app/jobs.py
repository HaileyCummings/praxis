"""Durable queue on PostgreSQL: enqueue is idempotent, claim uses FOR UPDATE SKIP LOCKED, failures
retry with exponential backoff, stale 'running' jobs are reclaimed. Runs in-process on the free
tier (Render offers no free background worker) and can run as its own process unchanged."""
import asyncio
import json
import logging
from pathlib import Path
from psycopg.types.json import Jsonb
from . import samples
from .assessment import (LIMITS_ID, Draft, draft_assessment, draft_photo_assessment, guard_claims, observe_image, observe_photo, query_for,
                         query_for_photo, validate_references)
from .embeddings import embed, to_pg

log = logging.getLogger("praxis.jobs")
ENABLED = True   # tests flip this to drive the queue by hand


async def enqueue(conn, org_id: int, kind: str, payload: dict, key: str, max_attempts: int = 3):
    row = await (await conn.execute(
        """INSERT INTO jobs (org_id, kind, payload, idempotency_key, max_attempts)
           VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT (org_id, idempotency_key) DO UPDATE SET idempotency_key = jobs.idempotency_key
           RETURNING *""", (org_id, kind, Jsonb(payload), key, max_attempts))).fetchone()
    return row


async def retrieve(conn, rubric_id: int, text: str, k: int = 6, pin: tuple[str, ...] = ()) -> list[dict]:
    """Top-k criteria by pgvector cosine distance, scoped to the rubric and tenant. `pin` adds criteria that policy
    requires on every review (for example the statement of what a photograph cannot show) when similarity alone left them out."""
    v = to_pg(embed(text))
    rows = await (await conn.execute(
        """SELECT source_id, source_title, content, 1 - (embedding <=> %s::vector) AS similarity
           FROM knowledge WHERE rubric_id = %s AND (org_id IS NULL OR org_id = current_org())
           ORDER BY embedding <=> %s::vector LIMIT %s""",
        (v, rubric_id, v, k))).fetchall()
    missing = [p for p in pin if p not in {r["source_id"] for r in rows}]
    if missing:
        rows += await (await conn.execute(
            """SELECT source_id, source_title, content, 1 - (embedding <=> %s::vector) AS similarity
               FROM knowledge WHERE rubric_id = %s AND source_id = ANY(%s) AND (org_id IS NULL OR org_id = current_org())""",
            (v, rubric_id, missing))).fetchall()
    return rows


_PRE: dict | None = None


def preprocessed_outputs() -> dict:
    """Outputs of local model inference run offline (scripts/run_local_models.py), replayed with their provenance. Never generated at request time."""
    global _PRE
    if _PRE is None:
        f = Path(__file__).resolve().parent.parent / "static" / "media" / "food" / "model_outputs.json"
        _PRE = json.loads(f.read_text()).get("photos", {}) if f.exists() else {}
    return _PRE


async def run_assess(conn, org_id: int, payload: dict) -> dict:
    sub = await (await conn.execute(
        "SELECT s.id, s.rubric_id, r.domain, r.version FROM submissions s JOIN rubrics r ON r.id = s.rubric_id WHERE s.id = %s",
        (payload["submission_id"],))).fetchone()
    if not sub:
        raise LookupError("submission not found in this tenant")
    sample = payload["sample"]
    rubric = {"id": sub["rubric_id"], "domain": sub["domain"], "version": sub["version"]}
    if sample.startswith("photo:"):
        key = sample.split(":", 1)[1]
        m = observe_photo(samples.photo_bytes(key))
        retrieved = await retrieve(conn, sub["rubric_id"], query_for_photo(m), k=5, pin=(LIMITS_ID,))
        draft = guard_claims(validate_references(draft_photo_assessment(m, retrieved, rubric), {r["source_id"] for r in retrieved}))
        photo = next(p for p in samples._register()["photos"] if p["key"] == key)
        input_doc = {"sample": sample, "synthetic_image": False, "photo": {k: photo[k] for k in ("id", "title", "source_url", "creator_handle", "license")}}
    else:
        m = observe_image(samples.make(sample))
        retrieved = await retrieve(conn, sub["rubric_id"], query_for(m))
        draft = validate_references(draft_assessment(m, retrieved, rubric), {r["source_id"] for r in retrieved})
        input_doc = {"sample": sample, "synthetic_image": True}
    doc = draft.model_dump(mode="json")
    doc["measurements"] = {k: round(v, 4) for k, v in m.items()}
    doc["input"] = input_doc
    doc["retrieved"] = [{"source_id": r["source_id"], "title": r["source_title"], "similarity": round(float(r["similarity"]), 4)} for r in retrieved]
    if sample.startswith("photo:"):
        pre = preprocessed_outputs().get(sample.split(":", 1)[1])
        if pre:
            doc["preprocessed_model_output"] = pre
    row = await (await conn.execute(
        """INSERT INTO assessments (org_id, submission_id, ai_draft, abstained) VALUES (%s,%s,%s,%s)
           ON CONFLICT (org_id, submission_id) DO UPDATE SET org_id = assessments.org_id RETURNING id""",
        (org_id, sub["id"], Jsonb(doc), draft.abstain))).fetchone()
    return {"assessment_id": row["id"], "abstained": draft.abstain}


HANDLERS = {"assess": run_assess}


async def work_once(db) -> bool:
    """Claim and run one job. Returns False when the queue is empty."""
    async with db.tx() as c:
        job = await (await c.execute("SELECT * FROM claim_job()")).fetchone()
    if not job:
        return False
    try:
        async with db.tx(job["org_id"], timeout_ms=20000) as c:
            result = await HANDLERS[job["kind"]](c, job["org_id"], job["payload"])
        ok, err = True, None
    except Exception as e:  # noqa: BLE001 - recorded on the job row, retried with backoff
        result, ok, err = None, False, f"{type(e).__name__}: {e}"
        log.warning("job %s failed: %s", job["id"], err)
    async with db.tx() as c:
        await c.execute("SELECT finish_job(%s,%s,%s,%s)", (job["id"], ok, Jsonb(result) if result else None, err))
    return True


async def worker_loop(db, stop: asyncio.Event):
    while not stop.is_set():
        try:
            busy = await work_once(db) if ENABLED else False
        except Exception:  # noqa: BLE001
            log.exception("worker error")
            busy = False
        if not busy:
            try:
                await asyncio.wait_for(stop.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
