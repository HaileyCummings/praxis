# praxis.
**Intelligence that turns performance into progress.**
From Greek πρᾶξις, action or practice: knowledge put into action through experience and reflection. An independent prototype by Hailey Cummings.

## What it does

Praxis measures what a camera can show, then routes the evidence to a human. A golf clip becomes timestamped joint angles from real pose landmarks. A plated-dish photo becomes image measurements. In both cases the system retrieves versioned criteria from PostgreSQL with pgvector, writes a draft that cites them, abstains when the evidence is weak, and holds the draft until a coach approves or rejects it. The original draft is immutable.

## Evidence

| Claim | Evidence |
|---|---|
| PostgreSQL: row-level security, migrations 0001-0005, window and CTE queries, atomic review | Non-owner-role test suite; SQL lab on the site |
| FastAPI: typed contracts, idempotency, durable job queue, readiness | OpenAPI docs; Lab self-check runs the main path from the visitor's browser |
| Real motion analysis: MediaPipe on two licensed clips, 574 frames, a person detected in every frame | `static/media/golf/`, `scripts/analyze_golf_footage.py` |
| Neural retrieval: MiniLM int8 ONNX, 384-d, pgvector HNSW | recall@1 0.82 vs 0.53 lexical on 60 author-written queries (intervals in `retrieval_eval.json`) |
| Output guard for model text | Small instruction model passed 1 of 8 grounded checks; its text is never shown as feedback |
| Tests | 131 passing against PostgreSQL 16, including concurrency and isolation |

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
