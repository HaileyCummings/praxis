# Deployment results

**Status as of December 15, 2026: not deployed.** The app runs locally and passes its checks. No Render service, database, or hirehailey.com link exists yet, so this page lists no public URL.

## What blocks deployment

| Need | State |
|---|---|
| A Git repository that Render can pull from | None exists. The project has no Git history. |
| A connected Render account | No active connection from the build environment. Nothing was provisioned. |
| Access to the hirehailey.com source or hosting account | No active connection from the build environment. The site was unreachable from the build network. |

Credentials belong in Render's environment settings, not in chat.

## Free-tier terms checked

Checked in Render's documentation on December 15, 2026. Verify again before you provision, because terms change.

- Free web service: 750 instance hours per workspace per month, spins down after 15 idle minutes, takes about a minute to wake, can restart at any time, about 512 MB of memory.
- Free PostgreSQL: 1 GB, one per workspace, **expires 30 days after creation** with a 14-day grace period before deletion. The `vector` extension is supported with `CREATE EXTENSION`.
- Background workers, cron jobs, and persistent disks need a paid plan, so the job worker runs inside the web process.

`render.yaml` sets `plan: free` on both resources and turns auto deploy off. Render shows a billing prompt if anything would cost money. Stop if you see one.

## Verified locally

| Check | Result |
|---|---|
| Full test suite, 3 consecutive runs, Python 3.12, pinned dependencies | 91 passed, 0 failed each run |
| Owner fallback mode (`TEST_RUNTIME=owner`) | 89 passed, 2 skipped (they test the second role) |
| Lint (`ruff`, error and bug rules) | No findings |
| Container entrypoint (`scripts/start.sh`) on a database whose owner can't create roles | Migrated to revision 0003, seeded, served `/ready` with HTTP 200, ran as the owner under row-level security |
| Headless Chrome, desktop 1280 px and mobile 390 px, fresh profile, no sign-in | Status, SQL lab with query plan, sandbox submit, coach approval, abstention, idempotency conflict, isolation check, synthetic video playback, and chart all worked. No horizontal overflow. No network failures. The only HTTP errors were the deliberate 409 and 422 responses. |
| Sandbox rate limit | Returns HTTP 429 after 6 sessions per hour from one address |

## Not verified

- **Docker build and Compose.** No Docker daemon was available. The CI workflow builds the image and smoke-tests it against pgvector once the repository exists.
- **Render itself.** Cold-start time, memory use under 512 MB, and the database role behavior on Render are unmeasured. My managed-host test pre-created the `vector` extension as a superuser, which Render's owner role may not need.
- **Pose detection on real footage.** No licensed adult clip is in the repository (`docs/MEDIA_REGISTER.csv` is empty on purpose). The motion demo is a synthetic stick figure.
- **Benchmarks on Render.** The numbers in `docs/BENCHMARK.md` come from the build machine.

## Database expiry

The free database expires 30 days after creation. To recover:

1. Create a new free database, or restore from the expiry grace period.
2. Point `DATABASE_URL` at it and redeploy. `scripts/start.sh` runs the migrations and the idempotent seed.
3. Optional: `python -m scripts.benchmark --record` against it.

The seed rebuilds the showcase organization from the same synthetic inputs. Sandboxes are disposable and aren't restored.

## Steps once access exists

1. Push this directory to a GitHub repository and confirm CI passes.
2. In Render, choose **New**, then **Blueprint**, and select the repository. Confirm both resources show the free plan.
3. Wait for the health check at `/ready`, then open the service URL in a private window.
4. Record the actual URL, cold-start time, and `/api/public/status` output on this page.
5. Add a link to hirehailey.com that points at the service URL, labeled as an independent prototype.
