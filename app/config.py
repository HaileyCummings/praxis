"""Settings from environment. Nothing here has a secret default."""
import os
from dataclasses import dataclass

HEAD_REVISION = "0005"  # the Alembic head this build expects; /ready fails if the database differs


@dataclass(frozen=True)
class Settings:
    database_url: str
    demo_ttl_minutes: int = 120
    demo_cap: int = 40                 # live sandboxes; keeps a 1 GB free database bounded
    demo_actions_max: int = 150        # per sandbox
    public_rate_per_min: int = 240     # per client IP, public endpoints
    session_rate_per_hour: int = 15    # new sandboxes per client IP
    pool_max: int = 5
    run_worker: bool = True


def load() -> Settings:
    url = os.environ["DATABASE_URL"]
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    g = lambda k, d: int(os.environ.get(k, d))
    return Settings(
        database_url=url,
        demo_ttl_minutes=g("DEMO_TTL_MINUTES", 120),
        demo_cap=g("DEMO_CAP", 40),
        demo_actions_max=g("DEMO_ACTIONS_MAX", 150),
        public_rate_per_min=g("PUBLIC_RATE_PER_MIN", 240),
        session_rate_per_hour=g("SESSION_RATE_PER_HOUR", 15),
        pool_max=g("POOL_MAX", 5),
        run_worker=os.environ.get("RUN_WORKER", "1") == "1",
    )
