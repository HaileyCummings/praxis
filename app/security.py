"""Identity, roles and rate limits.

Three kinds of caller:
  * API-key principal: a row in `users` (org + role). Used for privileged, non-demo work.
  * Demo sandbox principal: an anonymous visitor holding a random session token. Acts as coach,
    but only inside a disposable, expiring, quota-limited sandbox organization.
  * Anonymous: may only call /api/public/* (read-only, fixed queries)."""
import hashlib
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from fastapi import Depends, Header, HTTPException, Request


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class Principal:
    org_id: int
    role: str            # admin | coach | submitter
    handle: str
    user_id: int | None
    sandbox: bool


class RateLimiter:
    """In-process sliding window. Adequate for a single free-tier instance; a multi-instance
    deployment would move this to the database or an edge limiter."""
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str, limit: int, window_s: int) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": str(window_s)})
        q.append(now)
        if len(self.hits) > 20000:           # bound memory
            for k in [k for k, d in self.hits.items() if not d][:5000]:
                self.hits.pop(k, None)


def client_ip(request: Request) -> str:
    # Behind Render's load balancer the nearest proxy appends the true peer as the LAST entry.
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


async def principal(request: Request,
                    x_api_key: str = Header(default=""),
                    x_demo_session: str = Header(default="")) -> Principal:
    st = request.app.state
    if x_api_key:
        async with st.db.tx() as c:
            row = await (await c.execute("SELECT * FROM resolve_key(%s)", (sha256(x_api_key),))).fetchone()
        if not row:
            raise HTTPException(401, "Invalid credentials")
        return Principal(row["org_id"], row["role"], row["handle"], row["user_id"], False)
    if x_demo_session:
        st.limiter.check("act:" + x_demo_session[:16], 120, 60)
        async with st.db.tx() as c:
            row = await (await c.execute("SELECT * FROM resolve_demo(%s,%s)",
                                         (sha256(x_demo_session), st.settings.demo_actions_max))).fetchone()
        if not row:
            raise HTTPException(401, "Demo session expired or quota used; start a new sandbox")
        return Principal(row["org_id"], "coach", "demo-coach", None, True)
    raise HTTPException(401, "Provide X-API-Key or X-Demo-Session")


def require(*roles: str):
    def dep(p: Principal = Depends(principal)) -> Principal:
        if p.role not in roles and p.role != "admin":
            raise HTTPException(403, f"Requires role: {' or '.join(roles)}")
        return p
    return dep
