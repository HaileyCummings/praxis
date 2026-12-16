# Deployment results

**Status as of December 15, 2026: deployed and verified.** The service runs on Render's free plan at https://praxis-q5tl.onrender.com. The source is public at https://github.com/HaileyCummings/praxis, and hirehailey.com links to both.

## What runs where

| Piece | Where | Plan |
|---|---|---|
| Web service (FastAPI, static front end, in-process job worker) | Render web service `praxis`, Docker, Oregon | Free |
| Database (PostgreSQL 16 with pgvector) | Render database `praxis-db` | Free |
| Source and CI | GitHub, `HaileyCummings/praxis` | Free |

Total additional spend: $0. Auto deploy is off, so each release is a manual deploy from the Render dashboard.

## Verified on the live service

Checked on December 15, 2026, against commit `4c5f80d`, from a browser with no sign-in.

| Check | Result |
|---|---|
| `/ready` | `{"status":"ready","revision":"0005"}` |
| Engineering Lab self-check, run from the live page | 9 of 9 steps pass: readiness, read-only SQL lab, live pgvector neural query, OpenAPI docs (23 paths), sandbox creation, motion submission (2,711 metrics), atomic coach review (200 then 409), trend query, cross-sandbox row-level security (404) |
| Culinary flow | Submitted a licensed photo to a sandbox, received a rule-based draft with measurements, approved it as a coach |
| Retrieval evaluation | `retrieval_quality` runs in PostgreSQL and returns the recorded figures (60 queries: neural recall@1 0.817, lexical 0.533) |
| Video | Source and annotated clips, and both synthetic fixtures, load and report a duration. No media errors. |
| Portfolio link | The Praxis card on hirehailey.com links to the service, the repository, and `docs/ONE_PAGER.md` |

## Found during live verification

- On the Coach page at a 626 px viewport, a long criterion identifier in a motion-session card widened the page. The fix is a style rule that lets long code strings wrap. It is in the repository after the release that follows this note.

## Not verified

- **Mobile phone viewport on the live site.** The browser pane used for live checks was 626 px wide. Phone-width (390 px) checks ran against the same code locally, with no horizontal overflow on any room.
- **Memory under load.** The service started and served requests with the 23 MB embedding model loaded. Memory use under concurrent load on the 512 MB instance was not measured.
- **Cold start timing.** Not measured on this release. Render's documentation says a free service spins down after 15 idle minutes and takes about 50 seconds to wake.
- **Benchmarks on Render.** The numbers in `docs/BENCHMARK.md` come from the build machine.
- **Narrated recording.** `docs/WALKTHROUGH.md` is a script only.

## Free-tier terms

- Free web service: 750 instance hours per month shared across the workspace, spins down after 15 idle minutes, about 512 MB of memory.
- Free PostgreSQL: 1 GB. **This database expires on January 14, 2027**, followed by a 14-day grace period before deletion.
- Background workers and persistent disks need a paid plan, so the job worker runs in the web process.

## Database expiry and recovery

1. Create a new free database, or restore within the grace period.
2. Set `DATABASE_URL` on the web service to the new database and redeploy.
3. `scripts/start.sh` runs the migrations and the idempotent seed.

The seed rebuilds the showcase organization. Sandboxes are disposable and aren't restored.

## Releasing a change

1. Commit to `main` on GitHub and confirm CI passes.
2. In Render, open the `praxis` service and choose **Manual Deploy**, then **Deploy latest commit**.
3. Open `/ready` and confirm the revision matches `HEAD_REVISION` in `app/config.py`.
4. Run the self-check on the Engineering Lab page.
