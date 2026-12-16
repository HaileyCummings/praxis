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

## Known limits

- The rate limiter and worker run in one process. That is correct for a single free instance and not for several.
- Rate limiting trusts the last `X-Forwarded-For` entry, which is correct behind Render's proxy and spoofable elsewhere.
- No third-party penetration test has been done.
