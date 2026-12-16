"""Measure retrieval quality for both embedding models with the SQL in app/sqllab.py ("retrieval_quality") and per-query ranks.

    MIGRATION_DATABASE_URL=... python -m scripts.eval_retrieval          # writes docs/evidence/retrieval_eval.json

Metrics are recall@1, recall@3 and mean reciprocal rank of the expected criterion among the criteria of its own rubric
(production retrieval is rubric-scoped). Intervals are 95% percentile bootstrap over queries (2000 resamples, seed 7).
The 60 queries and the 20 criteria were written by the same author: this is a measurement of the prototype, not a benchmark."""
import json
import os
import platform
from pathlib import Path

import numpy as np
import psycopg

from app import neural
from app.sqllab import QUERIES

ROOT = Path(__file__).resolve().parent.parent
PER_QUERY = """
WITH cand AS (
  SELECT q.id AS qid, q.query, q.kind, q.expected_source_id, k.source_id,
         rank() OVER (PARTITION BY q.id ORDER BY k.embedding        <=> q.embedding)        AS r_lexical,
         rank() OVER (PARTITION BY q.id ORDER BY k.embedding_neural <=> q.embedding_neural) AS r_neural,
         count(*) OVER (PARTITION BY q.id) AS candidates,
         k.source_id = q.expected_source_id AS is_target,
         first_value(k.source_id) OVER (PARTITION BY q.id ORDER BY k.embedding        <=> q.embedding)        AS top_lexical,
         first_value(k.source_id) OVER (PARTITION BY q.id ORDER BY k.embedding_neural <=> q.embedding_neural) AS top_neural
  FROM eval_queries q
  JOIN knowledge e ON e.source_id = q.expected_source_id AND e.org_id IS NULL
  JOIN knowledge k ON k.rubric_id = e.rubric_id AND k.org_id IS NULL)
SELECT qid, query, kind, expected_source_id, r_lexical, r_neural, candidates, top_lexical, top_neural FROM cand WHERE is_target ORDER BY qid"""


def boot(x, f, n=2000, seed=7):
    rng = np.random.default_rng(seed)
    x = np.asarray(x, float)
    vals = [f(x[rng.integers(0, len(x), len(x))]) for _ in range(n)]
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]


def summarize(rows, key):
    r = np.array([x[key] for x in rows], float)
    return {"queries": len(r), "recall_at_1": round(float((r == 1).mean()), 3), "recall_at_1_ci95": boot(r == 1, np.mean),
            "recall_at_3": round(float((r <= 3).mean()), 3), "recall_at_3_ci95": boot(r <= 3, np.mean),
            "mrr": round(float((1 / r).mean()), 3), "mrr_ci95": boot(1 / r, np.mean)}


def main():
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as c:
        rows = c.execute(PER_QUERY).fetchall()
        in_db = c.execute(QUERIES["retrieval_quality"]["sql"]).fetchall()
        ver = c.execute("SELECT version() AS v, (SELECT extversion FROM pg_extension WHERE extname='vector') AS pgvector").fetchone()
        corpus = c.execute("SELECT count(*) AS n FROM knowledge WHERE org_id IS NULL").fetchone()["n"]
    out = {"what": "Retrieval quality of lexical (hashed n-gram, 256-d) vs neural (all-MiniLM-L6-v2 int8 ONNX, 384-d) embeddings, ranked in PostgreSQL with pgvector",
           "queries": len(rows), "criteria_in_corpus": corpus,
           "caveat": "Small set written by the same author as the criteria (60 queries, 20 criteria in four rubrics). Not an independent benchmark; do not read it as a general claim about either model.",
           "chance_recall_at_1": round(float(np.mean([1 / x["candidates"] for x in rows])), 3),
           "overall": {"lexical": summarize(rows, "r_lexical"), "neural": summarize(rows, "r_neural")},
           "by_kind": {k: {"lexical": summarize([x for x in rows if x["kind"] == k], "r_lexical"), "neural": summarize([x for x in rows if x["kind"] == k], "r_neural")}
                       for k in ("keyword", "paraphrase", "indirect")},
           "neural_misses": [{"query": x["query"], "expected": x["expected_source_id"], "neural_rank": x["r_neural"], "neural_top": x["top_neural"], "lexical_rank": x["r_lexical"]}
                             for x in rows if x["r_neural"] > 1],
           "lexical_misses_count": sum(1 for x in rows if x["r_lexical"] > 1),
           "sql_result_in_database": [{k: (float(v) if hasattr(v, "quantize") else v) for k, v in r.items()} for r in in_db],
           "environment": {"postgres": ver["v"].split(",")[0], "pgvector": ver["pgvector"], "python": platform.python_version(), "onnxruntime_model": neural.NEURAL_MODEL,
                           "model_sha256": neural.model_sha256(), "machine": "build sandbox, 2 vCPU", "run_by": "scripts/eval_retrieval.py"}}
    (ROOT / "docs" / "evidence" / "retrieval_eval.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("chance_recall_at_1", "overall", "by_kind")}, indent=1))
    print("neural misses:", len(out["neural_misses"]), "lexical misses:", out["lexical_misses_count"])
    for m in out["neural_misses"]:
        print("  ", m)


if __name__ == "__main__":
    main()
