"""Durable queue semantics on real PostgreSQL."""
import asyncio
import uuid
import pytest
from app import jobs
from tests.conftest import new_sandbox


async def _org(client):
    hdr, info = await new_sandbox(client, "10.7.0.%d" % (uuid.uuid4().int % 250 + 1))
    return (await client.get("/v1/me", headers=hdr)).json()["org_id"]


async def test_concurrent_workers_claim_each_job_once(client, app, su_sql, worker_paused):
    org = await _org(client)
    app.state.settings = app.state.settings          # worker loop also running; make the test deterministic:
    HANDLERS = jobs.HANDLERS
    seen = []
    async def ok(conn, org_id, payload):
        seen.append(payload["n"]); await asyncio.sleep(0.01); return {"n": payload["n"]}
    HANDLERS["unit"] = ok
    try:
        async with app.state.db.tx(org) as c:
            for n in range(30):
                await jobs.enqueue(c, org, "unit", {"n": n}, f"unit-{n}")
        await asyncio.gather(*[jobs.work_once(app.state.db) for _ in range(8)] * 1)
        for _ in range(60):                              # drain: 30 jobs, 8 already claimed above
            if not await jobs.work_once(app.state.db):
                break
        rows = su_sql.execute("SELECT status, attempts FROM jobs WHERE kind='unit' AND org_id=%s", (org,)).fetchall()
        assert len(rows) == 30 and all(r == ("done", 1) for r in rows)
        assert sorted(seen) == list(range(30))          # every job ran exactly once, none twice
    finally:
        HANDLERS.pop("unit", None)


async def test_enqueue_is_idempotent(client, app, su_sql, worker_paused):
    org = await _org(client)
    async with app.state.db.tx(org) as c:
        a = await jobs.enqueue(c, org, "never-run", {}, "same-key")
        b = await jobs.enqueue(c, org, "never-run", {}, "same-key")
    assert a["id"] == b["id"]
    assert su_sql.execute("SELECT count(*) FROM jobs WHERE org_id=%s", (org,)).fetchone()[0] == 1
    su_sql.execute("DELETE FROM jobs WHERE id=%s", (a["id"],))        # leave the queue clean for other tests


async def test_retry_with_backoff_then_terminal_failure(client, app, su_sql, worker_paused):
    org = await _org(client)
    calls = []
    async def boom(conn, org_id, payload):
        calls.append(1); raise RuntimeError("synthetic failure")
    jobs.HANDLERS["boom"] = boom
    try:
        async with app.state.db.tx(org) as c:
            job = await jobs.enqueue(c, org, "boom", {}, "boom-1", max_attempts=2)
        for attempt in (1, 2):
            su_sql.execute("UPDATE jobs SET run_at = now() WHERE id=%s", (job["id"],))   # skip the backoff wait
            for _ in range(5):
                if await jobs.work_once(app.state.db): break
            status, att, err, run_at_future = su_sql.execute("SELECT status, attempts, error, run_at > now() FROM jobs WHERE id=%s", (job["id"],)).fetchone()
            assert att == attempt and "synthetic failure" in err
            assert (status, run_at_future) == (("queued", True) if attempt == 1 else ("failed", True))
        assert len(calls) == 2
    finally:
        jobs.HANDLERS.pop("boom", None)


async def test_stale_running_job_is_reclaimed(client, app, su_sql, worker_paused):
    org = await _org(client)
    async def ok(conn, org_id, payload): return {"ok": 1}
    jobs.HANDLERS["recover"] = ok
    try:
        async with app.state.db.tx(org) as c:
            job = await jobs.enqueue(c, org, "recover", {}, "recover-1")
        su_sql.execute("UPDATE jobs SET status='running', attempts=1, locked_at = now() - interval '10 minutes' WHERE id=%s", (job["id"],))   # a crashed worker
        for _ in range(5):
            if await jobs.work_once(app.state.db): break
        assert su_sql.execute("SELECT status, attempts FROM jobs WHERE id=%s", (job["id"],)).fetchone() == ("done", 2)
    finally:
        jobs.HANDLERS.pop("recover", None)
