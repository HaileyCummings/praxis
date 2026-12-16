# praxis.
**Intelligence that turns performance into progress.**
From Greek πρᾶξις, action or practice — knowledge put into action through experience and reflection.
Independent prototype by Hailey Cummings.

Every performance is an opportunity to learn. Not every performance has an expert watching.

## What it does

Praxis takes a submission (a culinary image today, athletic footage in the roadmap), retrieves the criteria that apply, drafts an evidence-cited assessment, and holds that draft until a coach approves or rejects it. The draft is immutable, and the coach's decision is recorded beside it. When evidence is poor, the system abstains.

## Status

| Capability | Status | Evidence |
|---|---|---|
| PostgreSQL schema, row-level security, migrations, window and CTE queries, atomic review | Live | `docs/evidence/test_results.json`, SQL lab on the site |
| FastAPI service, typed contracts, idempotent submissions, durable job queue | Live | 91 passing tests across two database-role modes |
| Culinary assessment: OpenCV observation, pgvector retrieval, validated draft, abstention | Live, on synthetic test images | `app/assessment.py`, integration tests |
| Index and vector benchmarks | Measured on the build machine | `docs/BENCHMARK.md` |
| Motion pipeline: angles, occlusion handling, overlay, metrics | Preprocessed, on a synthetic stick figure | Recovered angles match scripted truth within 0.005 degrees |
| Pose detection on real athlete footage | Not run | No licensed clip |
| Generative or vision-language assessment | Not built | Hosted models are metered, and the budget is $0 |
| Public deployment | Not yet deployed | `docs/DEPLOYMENT_RESULTS.md` |

## Engineering map

| Area | Where to look |
|---|---|
| PostgreSQL and SQL | `migrations/sql/`, `app/sqllab.py`, `docs/BENCHMARK.md` |
| Python and FastAPI | `app/main.py`, `tests/test_api_integration.py` |
| Applied AI | `app/embeddings.py`, `app/assessment.py` |
| Motion | `app/motion.py`, `tests/test_motion.py` |
| Assurance | `docs/ENGINEERING_JOURNAL.md`, `docs/SECURITY.md`, `.github/workflows/ci.yml` |

## Limits

- Embeddings are a local hashed n-gram model: lexical, not semantic.
- Thresholds are uncalibrated and the findings are rule-based.
- The rate limiter and worker assume one instance.
- The free database expires 30 days after creation.

## Roadmap

Product vision: culinary assessment, parent-submitted athletic footage, coach-reviewed feedback, and longitudinal development.

Coming to the 2028 Olympics? Aspirational future use: suggested scores and evidence-assisted close-call reviews. No Olympic affiliation implied, and none of this is built.
