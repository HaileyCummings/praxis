"""Reproducible benchmark on a synthetic dataset. Writes docs/evidence/benchmark.json and (optionally)
an evidence_runs row. Run as the owner role against a scratch or the real database:

    MIGRATION_DATABASE_URL=... python -m scripts.benchmark [--rows 500000] [--vectors 30000] [--record]

Everything measured is real output from this run; nothing is typed in. Data are random synthetic
rows (marked as such in the output), not athlete or customer data."""
import argparse
import json
import os
import platform
import statistics
import subprocess
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
RUNS = 7


def timed(conn, sql, args=()):
    """Return (execution_ms, buffers_line, plan_lines) from EXPLAIN (ANALYZE, BUFFERS)."""
    rows = [r[0] for r in conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + sql, args).fetchall()]
    ms = float(next(r for r in rows if r.startswith("Execution Time")).split(":")[1].split("ms")[0])
    return ms, rows


def series(conn, sql, args=()):
    conn.execute("SELECT 1")
    ts, plan = [], None
    for i in range(RUNS):
        ms, rows = timed(conn, sql, args)
        if i == 0:
            continue                           # first run warms the cache; reported separately in the plan
        ts.append(ms)
        plan = rows
    return {"median_ms": round(statistics.median(ts), 3), "min_ms": round(min(ts), 3), "max_ms": round(max(ts), 3),
            "runs": len(ts), "plan": plan}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=500_000)
    ap.add_argument("--vectors", type=int, default=30_000)
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    c = psycopg.connect(url, autocommit=True)
    c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    c.execute("DROP SCHEMA IF EXISTS bench CASCADE; CREATE SCHEMA bench")
    env = {
        "postgres": c.execute("SHOW server_version").fetchone()[0],
        "pgvector": c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()[0],
        "shared_buffers": c.execute("SHOW shared_buffers").fetchone()[0],
        "work_mem": c.execute("SHOW work_mem").fetchone()[0],
        "cpu_count": os.cpu_count(), "platform": platform.platform(), "python": platform.python_version(),
        "note": "Local Postgres on the build machine; NOT the Render free tier. Absolute times will differ on Render; the plan shapes and ratios are the evidence.",
    }
    # ------------------------------------------------------------- relational: before/after composite index
    t0 = time.time()
    c.execute(f"""CREATE TABLE bench.events AS
        SELECT g AS id, (((g % 500) + 1) % 50) + 1 AS org_id, (g % 500) + 1 AS athlete_id,   -- athlete determines org, as in real data
               (ARRAY['left_elbow','right_elbow','left_knee'])[1 + (g % 3)] AS metric,
               now() - make_interval(secs => (g * 37) % 31536000) AS recorded_at,
               90 + (random() * 90)::float8 AS value
        FROM generate_series(1, {a.rows}) g""")
    c.execute("ALTER TABLE bench.events ADD PRIMARY KEY (id); ANALYZE bench.events")
    load_s = round(time.time() - t0, 1)
    q = """SELECT recorded_at, value FROM bench.events
           WHERE org_id = 24 AND athlete_id = 123 AND metric = 'left_elbow'
           ORDER BY recorded_at DESC LIMIT 30"""
    q_window = """WITH s AS (SELECT date_trunc('month', recorded_at) AS month, avg(value) AS v FROM bench.events
                             WHERE org_id = 24 AND athlete_id = 123 AND metric = 'left_elbow' GROUP BY 1)
                  SELECT month, round(v::numeric,1), round((v - lag(v) OVER (ORDER BY month))::numeric,1) AS change FROM s ORDER BY month"""
    rows_matching = c.execute("SELECT count(*) FROM bench.events WHERE org_id=24 AND athlete_id=123 AND metric='left_elbow'").fetchone()[0]
    if rows_matching < 100:                      # guard: a predicate that matches nothing makes every timing meaningless
        raise SystemExit(f"benchmark predicate matched only {rows_matching} rows; refusing to report")
    before = {"recent_30": series(c, q), "monthly_window": series(c, q_window)}
    c.execute("CREATE INDEX events_lookup ON bench.events (org_id, athlete_id, metric, recorded_at DESC) INCLUDE (value)")
    c.execute("ANALYZE bench.events")
    after = {"recent_30": series(c, q), "monthly_window": series(c, q_window)}
    idx_size = c.execute("SELECT pg_size_pretty(pg_relation_size('bench.events_lookup'))").fetchone()[0]
    tbl_size = c.execute("SELECT pg_size_pretty(pg_relation_size('bench.events'))").fetchone()[0]
    # ------------------------------------------------------------- vectors: exact scan vs HNSW
    c.execute("CREATE TABLE bench.vecs (id int PRIMARY KEY, embedding vector(256))")
    c.execute(f"""INSERT INTO bench.vecs SELECT g, (SELECT array_agg(random()::float4 - 0.5) FROM generate_series(1,256) WHERE g > 0)::vector
                  FROM generate_series(1, {a.vectors}) g""")
    c.execute("ANALYZE bench.vecs")
    qv = c.execute("SELECT embedding::text FROM bench.vecs WHERE id = 1").fetchone()[0]
    vq = "SELECT id FROM bench.vecs ORDER BY embedding <=> %s::vector LIMIT 5"
    exact = series(c, vq, (qv,))
    exact_ids = [r[0] for r in c.execute(vq, (qv,)).fetchall()]
    t1 = time.time()
    c.execute("CREATE INDEX vecs_hnsw ON bench.vecs USING hnsw (embedding vector_cosine_ops)")
    hnsw_build_s = round(time.time() - t1, 1)
    c.execute("ANALYZE bench.vecs")
    ann = series(c, vq, (qv,))
    ann_ids = [r[0] for r in c.execute(vq, (qv,)).fetchall()]
    # recall@5 over 20 random queries: HNSW vs exact
    hits = tot = 0
    for qid in range(2, 22):
        vec = c.execute("SELECT embedding::text FROM bench.vecs WHERE id=%s", (qid * 997 % a.vectors + 1,)).fetchone()[0]
        c.execute("SET enable_indexscan = off")
        ex = {r[0] for r in c.execute(vq, (vec,)).fetchall()}
        c.execute("RESET enable_indexscan")
        an = {r[0] for r in c.execute(vq, (vec,)).fetchall()}
        hits += len(ex & an); tot += 5
    recalls = {}
    for ef in (40, 100, 200):
        c.execute(f"SET hnsw.ef_search = {ef}")
        h = t = 0
        for qid in range(2, 22):
            vec = c.execute("SELECT embedding::text FROM bench.vecs WHERE id=%s", (qid * 997 % a.vectors + 1,)).fetchone()[0]
            c.execute("SET enable_indexscan = off"); ex = {r[0] for r in c.execute(vq, (vec,)).fetchall()}; c.execute("RESET enable_indexscan")
            an = {r[0] for r in c.execute(vq, (vec,)).fetchall()}
            h += len(ex & an); t += 5
        recalls[ef] = round(h / t, 3)
    c.execute("RESET hnsw.ef_search")
    result = {
        "relational": {"rows": a.rows, "rows_matching_predicate": rows_matching, "data_load_s": load_s, "table_size": tbl_size, "index_size": idx_size,
                       "query": q, "window_query": q_window, "before_index": before, "after_index": after,
                       "speedup_recent_30": round(before["recent_30"]["median_ms"] / after["recent_30"]["median_ms"], 1),
                       "speedup_monthly_window": round(before["monthly_window"]["median_ms"] / after["monthly_window"]["median_ms"], 1)},
        "vector": {"vectors": a.vectors, "dimensions": 256, "data": "uniform random synthetic vectors (worst case for ANN; real text embeddings cluster)",
                   "exact_scan": exact, "hnsw": ann, "hnsw_build_s": hnsw_build_s, "recall_at_5_vs_exact_over_20_queries_by_ef_search": recalls,
                   "top5_identical_for_probe_query": exact_ids == ann_ids,
                   "speedup": round(exact["median_ms"] / ann["median_ms"], 1)},
        "environment": env, "runs_per_measurement": RUNS - 1, "synthetic_data": True,
    }
    c.execute("DROP SCHEMA bench CASCADE")
    out = ROOT / "docs" / "evidence" / "benchmark.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    if a.record:
        c.execute("INSERT INTO evidence_runs (kind, environment, result) VALUES ('benchmark', %s::jsonb, %s::jsonb)", (json.dumps(env), json.dumps(result)))
    r = result["relational"]; v = result["vector"]
    print(f"relational {a.rows:,} rows: recent_30 {r['before_index']['recent_30']['median_ms']} ms -> {r['after_index']['recent_30']['median_ms']} ms ({r['speedup_recent_30']}x)")
    print(f"relational monthly window: {r['before_index']['monthly_window']['median_ms']} -> {r['after_index']['monthly_window']['median_ms']} ms ({r['speedup_monthly_window']}x)")
    print(f"vector {a.vectors:,}x256: exact {v['exact_scan']['median_ms']} ms -> hnsw {v['hnsw']['median_ms']} ms ({v['speedup']}x), recall@5 {v['recall_at_5_vs_exact_over_20_queries_by_ef_search']}, build {hnsw_build_s}s")


if __name__ == "__main__":
    main()
