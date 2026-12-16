"""Durable queue on PostgreSQL: enqueue is idempotent, claim uses FOR UPDATE SKIP LOCKED, failures
retry with exponential backoff, stale 'running' jobs are reclaimed. Runs in-process on the free
tier (Render offers no free background worker) and can run as its own process unchanged."""
import asyncio
import logging
from psycopg.types.json import Jsonb
from . import samples
from .assessment import Draft, draft_assessment, observe_image, query_for, validate_references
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


async def retrieve(conn, rubric_id: int, text: str, k: int = 6) -> list[dict]:
    v = to_pg(embed(text))
    return await (await conn.execute(
        """SELECT source_id, source_title, content, 1 - (embedding <=> %s::vector) AS similarity
           FROM knowledge WHERE rubric_id = %s AND (org_id IS NULL OR org_id = current_org())
           ORDER BY embedding <=> %s::vector LIMIT %s""",
        (v, rubric_id, v, k))).fetchall()


async def run_assess(conn, org_id: int, payload: dict) -> dict:
    sub = await (await conn.execute(
        "SELECT s.id, s.rubric_id, r.domain, r.version FROM submissions s JOIN rubrics r ON r.id = s.rubric_id WHERE s.id = %s",
        (payload["submission_id"],))).fetchone()
    if not sub:
        raise LookupError("submission not found in this tenant")
    m = observe_image(samples.make(payload["sample"]))
    retrieved = await retrieve(conn, sub["rubric_id"], query_for(m))
    draft = draft_assessment(m, retrieved, {"id": sub["rubric_id"], "domain": sub["domain"], "version": sub["version"]})
    validate_references(draft, {r["source_id"] for r in retrieved})
    doc = draft.model_dump(mode="json")
    doc["measurements"] = {k: round(v, 4) for k, v in m.items()}
    doc["input"] = {"sample": payload["sample"], "synthetic_image": True}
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
