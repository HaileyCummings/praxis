# Security model

Public access has no login, so safety comes from what an anonymous caller can reach.

## Three caller types

| Caller | Can do | Cannot do |
|---|---|---|
| Anonymous reader (`/api/public/*`) | Read the curated showcase, run four fixed, read-only SQL queries (with `EXPLAIN`), read evidence | Run arbitrary SQL, write anything |
| Anonymous sandbox (token from `POST /api/public/demo-session`) | Submit synthetic images, review its own drafts, read its own data | See any other sandbox or the showcase organization's private rows, upload files |
| API key (private tenants, optional) | Role-limited access to one organization | Cross-tenant access |

## Controls

- **Isolation:** Row-level security with `FORCE` on tenant tables. The tenant comes from a transaction-local setting, never from request input.
- **Sandboxes:** Disposable organizations, 2-hour expiry, 150 actions, and a cap of 40 live sandboxes. Session creation is limited to 6 per hour per client address.
- **No arbitrary SQL:** The SQL lab runs named queries from `app/sqllab.py` in a read-only transaction with a statement timeout.
- **No upload:** The public site submits built-in synthetic images only.
- **Secrets:** Keys are stored as SHA-256 hashes. No credential appears in browser code or API responses. `.env` is ignored by `.dockerignore`.
- **Source route:** `/source/{path}` serves an allowlist of repository files, read-only.
- **No billable calls:** There is no hosted model call in the code path.

## Injection-style parameters: which layer rejects what

Checked December 16, 2026 against the live deployment with `curl`, comparing response headers.

| Request | Response | Layer |
| --- | --- | --- |
| `athlete_id=abc` | 422 JSON from the application (`x-render-origin-server: uvicorn`) | FastAPI: the parameter is typed `int`, so a non-integer never reaches SQL |
| `athlete_id=1; DROP TABLE submissions` | 403 HTML page titled "Blocked", with no `x-render-origin-server` header | The Cloudflare edge in front of Render. The request is stopped before it reaches the application |
| `athlete_id=1 OR 1=1` | Same 403 page | Same edge filter |
| `athlete_id=1` | 200 with rows | Application |

The application does not depend on the edge filter. Behind it, four controls make a SQL string inert even if it arrives:

1. Typed parameters: `athlete_id` and `rubric_id` are integers, so the string form is a 422 (tests: `test_sql_injection_attempt_is_inert`).
2. Bound parameters: values are passed to PostgreSQL separately and never concatenated into the SQL text. The SQL text itself comes from `app/sqllab.py`, not from the request.
3. A `READ ONLY` transaction with a 3 second statement timeout.
4. A runtime database role without table-creation or ownership rights, plus row-level security on tenant tables.

We didn't change anything to make the edge answer 422. A 403 from the edge and a 422 from the application are both correct rejections. Running the app directly (local or in CI) gives 422 for these inputs.

## Known limits

- The rate limiter and worker run in one process. That is correct for a single free instance and not for several.
- Rate limiting trusts the last `X-Forwarded-For` entry, which is correct behind Render's proxy and spoofable elsewhere.
- No third-party penetration test has been done.
