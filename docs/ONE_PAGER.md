# praxis.
**Intelligence that turns performance into progress.**
From Greek πρᾶξις, action or practice: knowledge put into action through experience and reflection. An independent prototype by Hailey Cummings.

## What it does

Praxis measures what a camera can show, then routes the evidence to a human. A golf clip becomes timestamped joint angles from real pose landmarks. A plated-dish photo becomes image measurements. In both cases the system retrieves versioned criteria from PostgreSQL with pgvector, writes a draft that cites them, abstains when the evidence is weak, and holds the draft until a coach approves or rejects it. The original draft is immutable.

## Evidence

| Claim | Evidence |
|---|---|
| PostgreSQL: row-level security, migrations 0001-0006, window and CTE queries, atomic review | Non-owner-role test suite; SQL lab on the site |
| FastAPI: typed contracts, idempotency, durable job queue, readiness | OpenAPI docs; Lab self-check runs the main path from the visitor's browser |
| Real motion analysis: MediaPipe on two licensed clips, 574 frames, a person detected in every frame | `static/media/golf/`, `scripts/analyze_golf_footage.py` |
| Neural retrieval: MiniLM int8 ONNX, 384-d, pgvector HNSW | recall@1 0.82 vs 0.53 lexical on 60 author-written queries (intervals in `retrieval_eval.json`) |
| Output guard for model text | Small instruction model passed 1 of 8 grounded checks; its text is never shown as feedback |
| Tests | 135 passing against PostgreSQL 16 in three consecutive runs, including concurrency, isolation and idempotency (`docs/evidence/test_results.json`) |

## Measured evidence

Each row says how the number was produced. **Live** means the deployed service computes it when you ask. **Preprocessed** means it was produced offline and the site serves the saved result. **Synthetic** means fixture or test data. **Roadmap** means it is not built.

| Measurement | Value | Kind |
|---|---|---|
| Documented OpenAPI paths | 23 (the Lab reads `/openapi.json` and counts them) | Live |
| Timestamped motion measurements stored by one submission | 2,711, written to PostgreSQL by the API | Live write of preprocessed landmarks |
| Retrieval, 60 author-written queries | recall@1 0.817 neural vs 0.533 lexical; the Lab recomputes this in PostgreSQL | Live |
| Review is atomic | 12 concurrent reviews of one draft: exactly one returns 200, the others 409 | Live, tested |
| Duplicate-submission protection | Same key and payload returns the stored result; same key with a different payload returns 409; no rows are added | Live, tested |
| Cross-sandbox isolation | Sandbox B reading sandbox A's assessment gets 404 (row-level security) | Live, tested |
| Query plans | `EXPLAIN (ANALYZE, BUFFERS)` for each curated query; B-tree index 70x on the recent-30-days filter and 48x on the monthly window over 500,000 synthetic rows, measured on the build machine, not on Render (`docs/BENCHMARK.md`) | Live plans; benchmark on synthetic data |
| Pose landmarks on two golf clips | 574 frames, a person in every frame | Preprocessed |
| Coach decisions on curated athletes | Written by the author as test data | Synthetic |
| Olympic-style officiating review | Not built | Roadmap |

## Engineering map

| Area | Where to look |
|---|---|
| PostgreSQL and SQL | `migrations/sql/`, `app/sqllab.py`, `docs/BENCHMARK.md` |
| Python and FastAPI | `app/main.py`, `tests/test_api_integration.py` |
| Applied AI | `app/neural.py`, `app/assessment.py`, `app/generation_checks.py` |
| Motion | `scripts/analyze_golf_footage.py`, `app/motion_sessions.py` |
| Assurance | `docs/ENGINEERING_JOURNAL.md` (case study), `docs/SECURITY.md`, `.github/workflows/ci.yml` |

## Limits

- Motion is 2D from one view, with a smaller pose model, approximate rule-based phases and a hypothetical reference. No speed, force or injury claims.
- Photo thresholds are uncalibrated. Praxis never infers doneness, temperature or safety.
- The retrieval evaluation is small and written by the author of the criteria.
- Coach decisions on curated records are synthetic. Media is Pexels-licensed and credited.
- Free hosting: about a minute to wake; the database expires January 14, 2027.

## Roadmap

Coming to the 2028 Olympics? An aspiration only: evidence-assisted review where human officials always decide. No Olympic affiliation exists or is implied, and nothing here is built.
