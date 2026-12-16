# Engineering journal

This journal records what happened during the build, including the hypotheses that were wrong. Every entry has a regression test or a recorded experiment.

## Defect 1: unknown rubric returned HTTP 500

**Found by:** running the starter against real PostgreSQL before changing anything.

**Symptom:** `POST /v1/submissions` with a `rubric_id` that doesn't exist raised an unhandled `ForeignKeyViolation` and returned HTTP 500.

**Fix:** The handler now checks the rubric and athlete explicitly and returns HTTP 422. The app also maps `ForeignKeyViolation`, `UniqueViolation`, and `CheckViolation` to 422 or 409 so a constraint failure never becomes a 500.

**Regression tests:** `test_unknown_rubric_is_422_not_500`, `test_unknown_athlete_is_422_not_500`.

## Defect 2: every request returned 401 after enabling FORCE ROW LEVEL SECURITY

**Cause:** The credential lookup functions (`resolve_key`, `resolve_demo`) are `SECURITY DEFINER`. Under `FORCE ROW LEVEL SECURITY`, the policies applied to the function owner too, and no tenant was set yet, so the lookup returned zero rows.

**Fix:** Policies keyed on the credential hash (`key_lookup`, `token_lookup`). The functions set a transaction-local `app.key_hash` or `app.token_hash` before the query. No policy grants broad read access.

**Regression tests:** the authentication tests in `tests/test_api_integration.py`, which fail on every request if this breaks.

## Defect 3: corrupt image bytes escaped as a raw OpenCV error

Empty or corrupt bytes raised `cv2.error`, which would surface as HTTP 500. The observer now raises `InvalidImage`, which the API maps to HTTP 422. Unit test added.

## Defect 4: tenant isolation depended on row-level security alone

`jobs`, `rubrics`, and `knowledge` aren't protected by `FORCE` (the owner must maintain shared rows). If the host forbids creating a second database role, the app runs as the owner and RLS doesn't apply to those tables. Explicit `org_id` filters now back up the policies in `get_job`, knowledge search, and rubric lookups. Tests cover both runtime modes: `praxis_app` (91 pass) and owner fallback (89 pass, 2 skipped because they test the non-owner role).

## Hypothesis that was wrong: a race in `claim_job`

I suspected `FOR UPDATE SKIP LOCKED` could hand one job to two workers under READ COMMITTED. `scripts/claim_race_experiment.py` ran 30 trials against both the original and the CTE form and reproduced the race 0 times. The failing test was my own arithmetic error (8 + 20 < 30). I kept the CTE form as a precaution and corrected the SQL comment so it doesn't claim a defect.

## Invalid benchmark, then a valid one

The first benchmark reported a speedup against a predicate that matched 0 rows, which proves nothing. The generator was rebuilt so 333 rows match, and `scripts/benchmark.py` now refuses to report if fewer than 100 rows match.

## Motion demo geometry

The scripted joint angles disagreed with the recovered angles. The pipeline was correct and the generator was wrong (normalized offsets are anisotropic). The generator now works in pixel geometry, and `test_pipeline_angles_match_scripted_truth_and_occlusion_gap` checks that recovered angles match scripted truth within 0.005 degrees.

## Mutation checks

Recorded by hand in `docs/evidence/test_results.json`. One result is worth reading: removing the `status = 'draft'` guard on review was not caught, because the `UNIQUE (org_id, assessment_id)` constraint on reviews independently rejects a second review. Removing both was caught (12 requests returned 200, expected 1). The guard stays as defense in depth.

## Lessons

- Running against real PostgreSQL, not mocks, found defects 1, 2, and 4.
- A suspected race condition was settled by an experiment, not by argument.
- Pinned dependencies (`requirements.txt`) were verified on Python 3.12 from a clean virtual environment.
