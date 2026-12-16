# praxis.

*Intelligence that turns performance into progress.*

Independent engineering prototype by Hailey Cummings. From Greek πρᾶξις, action or practice.

Praxis measures what a camera can show, such as joint angles in a golf swing or how sharp and dark a plated dish photo is. It drafts an evidence-cited assessment and holds it until a human coach reviews it. It is built on PostgreSQL 16 with pgvector and FastAPI.

**Live demo:** https://praxis-q5tl.onrender.com (free instance; the first request after idle can take about a minute)

## Explore

The whole demonstration is anonymous. There is no sign-in, registration, or upload. Interactive actions run in a disposable, quota-limited sandbox. Open **Inspect the engineering** for the status matrix, the SQL lab, the live self-check, and the case study.

## What is live, preprocessed, and future

- **Live:** PostgreSQL schema with row-level security, the API, pgvector retrieval with a local ONNX embedding model, OpenCV measurements on six licensed photos, rule-based drafts, sandboxes, and coach review.
- **Preprocessed:** MediaPipe pose landmarks, angles, and overlays for two licensed golf clips, and the outputs of two small local models. The site serves saved results.
- **Not built:** private upload storage, other sports, and any Olympic use. Praxis is not affiliated with any Olympic body.

The full table with limits is in `docs/ONE_PAGER.md` and `docs/LIMITATIONS.md`.

## Documents

- `docs/ONE_PAGER.md`: technical summary
- `docs/ENGINEERING_JOURNAL.md`: defects, causes, fixes, and guarding tests
- `docs/LIMITATIONS.md`: what the prototype does not do
- `docs/SECURITY.md`: access model and limits
- `docs/BENCHMARK.md`: measured query and vector results
- `docs/DEPLOYMENT_RESULTS.md`: live checks, free-tier facts, and expiry recovery
- `docs/DEPLOY_RENDER.md`: deployment steps
- `docs/DEVELOPMENT.md`: running it locally
- `docs/WALKTHROUGH.md`: narration script
- `docs/MEDIA_REGISTER.csv`: source and license of every photo and clip

## Run it locally

Follow `docs/DEVELOPMENT.md`.
