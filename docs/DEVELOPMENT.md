# Local development

## Requirements

- PostgreSQL 16 with the pgvector 0.8 extension
- Python 3.12 (3.11 and 3.13 aren't tested against the pinned set)

## Run with Docker Compose

```
docker compose up --build
```

Open `http://localhost:8000`. The container runs migrations and seeds the showcase on start. Docker wasn't available in the build environment, so the Dockerfile and Compose file are verified only by the continuous-integration smoke job once the repository is pushed (see `docs/DEPLOYMENT_RESULTS.md`).

## Run without Docker

```
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql://user:password@localhost:5432/praxis
sh scripts/start.sh
```

## Run the tests

```
export TEST_ADMIN_DSN=postgresql://postgres@localhost:5432/postgres
python -m pytest -q                       # least-privilege runtime role
TEST_RUNTIME=owner python -m pytest -q    # host without CREATE ROLE
python -m scripts.record_test_results     # 3 full runs, writes docs/evidence/test_results.json
python -m scripts.check_evidence          # every evidence link resolves
```

The test database user needs permission to create databases and roles.

## Motion analysis (optional)

`requirements-motion.txt` pins MediaPipe 0.10.21, which needs Python 3.12. The public image doesn't include it. `scripts/make_synthetic_motion_demo.py` regenerates the synthetic clip.
