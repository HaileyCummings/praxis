# praxis.

Independent engineering prototype by Hailey Cummings. From Greek πρᾶξις, action or practice.

Praxis drafts evidence-cited assessments of a submission and holds them until a coach reviews them. It is built on PostgreSQL 16 with pgvector and FastAPI.

## Explore

The whole demonstration is anonymous. There is no sign-in, registration, or upload. Interactive actions run in a disposable, quota-limited sandbox of synthetic data.

Deployment status is in `docs/DEPLOYMENT_RESULTS.md`. To run it yourself, follow `docs/DEVELOPMENT.md`.

## What is live, preprocessed, and future

See the status table in `docs/ONE_PAGER.md`. In short: the database, API, and culinary pipeline are live and tested. The motion pipeline is demonstrated on a synthetic stick figure. Real-footage pose detection, generative assessment, and Olympics use are not built.

## Documents

- `docs/ONE_PAGER.md`: technical summary
- `docs/ENGINEERING_JOURNAL.md`: defects, fixes, and a disproved hypothesis
- `docs/SECURITY.md`: access model and limits
- `docs/BENCHMARK.md`: measured query and vector results
- `docs/DEPLOYMENT_RESULTS.md`: free-tier facts, verified checks, and blockers
- `docs/DEPLOY_RENDER.md`: deployment requirements
- `docs/WALKTHROUGH.md`: narration script

## Cost

The project is designed for $0: free-tier hosting, local open-source inference, no metered APIs.
