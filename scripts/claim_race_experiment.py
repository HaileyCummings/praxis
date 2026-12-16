"""Does the single-statement job claim return an empty result while work remains? Run against a SCRATCH database."""
import asyncio, psycopg
import os
DSN=os.environ["EXPERIMENT_DSN"]  # a scratch database; the script drops/creates a table named jobs there
OLD="""UPDATE jobs SET status='running', attempts=attempts+1 WHERE id=(SELECT id FROM jobs WHERE status='queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id"""
NEW="""WITH next AS (SELECT id FROM jobs WHERE status='queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1) UPDATE jobs j SET status='running', attempts=j.attempts+1 FROM next WHERE j.id=next.id RETURNING j.id"""
async def claim(sql):
    async with await psycopg.AsyncConnection.connect(DSN, autocommit=True) as c:
        cur = await c.execute(sql); return await cur.fetchone()
async def main():
    for label, sql in (("old", OLD), ("cte", NEW)):
        empty_while_work_remains = 0
        for _trial in range(30):
            async with await psycopg.AsyncConnection.connect(DSN, autocommit=True) as c:
                await c.execute("DROP TABLE IF EXISTS jobs; CREATE TABLE jobs(id serial primary key, status text, attempts int default 0)")
                await c.execute("INSERT INTO jobs(status) SELECT 'queued' FROM generate_series(1,40)")
            res = await asyncio.gather(*[claim(sql) for _ in range(8)])
            async with await psycopg.AsyncConnection.connect(DSN, autocommit=True) as c:
                left = (await (await c.execute("SELECT count(*) FROM jobs WHERE status='queued'")).fetchone())[0]
            empties = sum(r is None for r in res)
            if empties and left > 0: empty_while_work_remains += 1
        print(f"{label}: trials where a claimer got NO row while jobs remained queued: {empty_while_work_remains}/30")
asyncio.run(main())
