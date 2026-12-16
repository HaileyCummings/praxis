# Case study: finding and fixing defects in a PostgreSQL and FastAPI service

Praxis is a small multi-tenant service: submissions come in, a pipeline retrieves criteria and drafts an evidence-cited assessment, and a human coach approves or rejects it. This case study lists the defects and wrong hypotheses found while building and extending it, the root cause of each, the fix, and the test or experiment that keeps it fixed. Every row links to code in the repository.

| # | Defect or surprise | Root cause | Fix | Guard |
|---|---|---|---|---|
| 1 | Unknown rubric returned HTTP 500 | Foreign-key violation escaped the handler | Explicit checks plus a global mapping of constraint errors to 422 or 409 | `test_unknown_rubric_is_422_not_500` |
| 2 | Every request returned 401 after enabling FORCE row-level security | `SECURITY DEFINER` lookup functions are subject to FORCE RLS, and no tenant was set yet | Policies keyed on the credential hash, set transaction-locally by the function | The authentication tests fail on every request if this breaks |
| 3 | Corrupt image bytes surfaced as a raw OpenCV error | `cv2.error` was not translated | `InvalidImage` mapped to 422 | Unit test |
| 4 | Tenant isolation depended on RLS alone for shared tables | When the host forbids a second role, the app runs as owner and RLS does not bind it | Explicit `org_id` filters back up the policies; tests run in both role modes | Suite run as `praxis_app` and as owner |
| 5 | A suspected `claim_job` race did not exist | My arithmetic, not the SQL | `scripts/claim_race_experiment.py`: 30 trials, 0 races. The comment was corrected | The experiment is committed |
| 6 | First index benchmark proved nothing | The predicate matched 0 rows | Generator rebuilt; the script refuses to report under 100 matches | `scripts/benchmark.py` |
| 7 | Scripted motion angles disagreed with recovered angles | The generator, not the pipeline, was wrong (anisotropic normalised offsets) | Generator works in pixel geometry | Recovered angles match scripted truth within 0.005 degrees |
| 8 | Swing phases picked the finish pose as the top of the backswing | A global maximum of wrist height ignored order | Rule rewritten: first rise, top, then lowest hands as a contact window; checked frame by frame at 1.24, 2.72, 3.60, 3.92 and 4.20 s | Phase notes are stored with the clip |
| 9 | A behind-view clip still got confident-looking phases | The evidence floor was too low | The first rise must exceed 15% of frame height; otherwise phases are withheld | The behind-view clip withholds phases |
| 10 | Two photos with soft backgrounds were rejected as "out of focus" | Whole-image Laplacian variance penalises bokeh | `sharpest_region`: the maximum over a 3x3 grid of tiles | `tests/test_photo_assessment.py` |
| 11 | Real clip sessions polluted the synthetic trend series | They were attached to the same fictional athlete | A separate fictional athlete for real media | Trend test |
| 12 | A test hard-coded rubric id 2 and broke when a rubric was added | Brittle fixture | Look the id up by domain and version | `test_neural_retrieval.py` and others use `info["rubric_ids"]` |
| 13 | Tokenizer upgrade broke embeddings | `tokenizers` 1.0 removed `enable_truncation`, and the shipped file pads to 128 | Pinned `tokenizers==0.22.2`; fidelity check against the full-precision model | `neural_fidelity.json` |
| 14 | One motion session wrote about 2,700 rows, so 25 per sandbox could fill a 1 GB free database | Per-submission cap did not account for write amplification | Sandboxes limited to 6 motion sessions | `test_sandbox_motion_sessions_are_capped` |
| 15 | The small instruction model failed most output checks | It named measurements instead of copying criterion ids, and invented numbers | Validators reject its text; it is replayed as labelled evidence only | `tests/test_generation_checks.py`, `local_models_eval.json` |

## Detail on three of them

### Defect 2: authentication broke under FORCE row-level security

Turning on `FORCE ROW LEVEL SECURITY` is meant to make the table owner obey the policies too. It also applied to the `SECURITY DEFINER` functions that look up an API key or sandbox token, which run before any tenant is known. Their queries returned zero rows, so every request failed with 401.

The fix keeps policies narrow: a lookup policy matches only the credential hash, and the function sets that hash as a transaction-local setting just before it queries. No policy grants broad read access. The authentication tests cover it by failing on every request when it breaks.

### Defect 5: a race that was not there

I suspected `FOR UPDATE SKIP LOCKED` could hand one job to two workers under READ COMMITTED. Rather than argue, I wrote `scripts/claim_race_experiment.py`, which ran 30 trials against the original and the CTE form and reproduced the race zero times. The failing check came from my own arithmetic. I kept the CTE form, corrected the comment so it does not claim a defect, and committed the experiment.

### Defect 8 and 9: a heuristic that looked right until it was checked

The first phase rule returned plausible boundaries and was wrong: it treated the highest wrist position as the top of the backswing, which on this clip is the finish pose. Printing boundaries is not verification. I extracted frames at the claimed timestamps and compared them with the skeleton and the original video. After the rewrite, the boundaries matched. On the second clip, shot from behind, the same rule produced confident-looking numbers from almost no signal, so the rule now withholds phases when the rise is too small. Showing nothing is the correct output there.

## Mutation checks

Recorded by hand in `docs/evidence/test_results.json`. One is worth reading: removing the `status = 'draft'` guard on review was not caught, because `UNIQUE (org_id, assessment_id)` on reviews independently rejects a second review. Removing both was caught (12 requests returned 200, expected 1). The guard stays as defense in depth.

## What I would do next

- Replace the author-written retrieval set with queries written by someone else.
- Have a golf coach label phases on the two clips and measure the rule against them.
- Calibrate the photo thresholds against coach judgements.

## Domain expansion: gymnastics and vehicle tests

Decision: a registry table, not a code branch. `rubrics.domain` had a CHECK listing three names; migration 0006 replaces it with a foreign key to a `domains` table, and the motion route reads the domain from the rubric. Golf requests are byte-compatible (the new `domain` field is optional, and a test pins the original required fields).

Defect: the first vehicle tracker lost most points within three frames of contact. Seeding Lucas-Kanade with a phase-correlation shift and widening the window kept 15 of 120 points, no more. I kept that number and reported it.

Defect: my first vehicle observations ("first deviation", "largest deviation") were mostly wheel, shadow and mistracked points; the rigid-fit inlier ratio was about 0.5. I removed them and replaced them with observations the data supports, with caveats.

Defect: a showcase test asserted exactly two clip records and failed when the vehicle clip was seeded. The assertion now checks the clips it cares about.

Defect: the new test file created enough sandboxes to hit the 40-sandbox cap for later test files. An autouse fixture now expires them after each test.

Limit found while testing: concurrent identical submissions return the same assessment, but only the request that created it reports `metrics_inserted`; the others report 0. The test asserts that.
