# Benchmark

Measured on the build machine: PostgreSQL 16.16, pgvector 0.8.0, 2 CPUs, synthetic data. These numbers describe that machine, not Render. Raw output: `docs/evidence/benchmark.json`, also loaded into the `evidence_runs` table at seed time.

## Relational: trend query for one athlete

500,000 rows, 333 match the predicate (the script refuses to report if fewer than 100 match).

| Query | Before index | After index | Change |
|---|---|---|---|
| Recent 30 sessions | 16.671 ms (Parallel Seq Scan) | 0.238 ms (Bitmap Heap Scan) | 70.0x |
| Monthly window | 15.931 ms | 0.33 ms | 48.3x |

The table is 33 MB and the index is 28 MB.

## Vector: nearest-neighbor search

30,000 uniform random 256-dimension vectors. Random vectors are the worst case for approximate search, and real text embeddings cluster, so recall on real data is likely higher but isn't measured here.

| Method | Median latency (6 runs) |
|---|---|
| Exact scan | 16.191 ms |
| HNSW (default `ef_search`) | 0.794 ms (20.4x faster) |

Recall at 5 against the exact result, averaged over 20 queries:

| `ef_search` | Recall at 5 |
|---|---|
| 40 | 0.62 |
| 100 | 0.70 |
| 200 | 0.82 |

The index build took 6.8 seconds. The top 5 matched exactly for the one probe query.

## Reproduce

```
python -m scripts.benchmark --record
```
