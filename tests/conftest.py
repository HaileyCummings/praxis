"""Integration fixtures: a REAL PostgreSQL (with pgvector). Nothing is mocked.

TEST_ADMIN_DSN must point at a superuser connection (CI uses the pgvector service container).
Each session creates a fresh database owned by a NON-superuser role, migrates it with Alembic,
seeds it, then runs the API as the non-owner `praxis_app` role so row-level security is
actually in force (superusers bypass RLS, which would make the tests meaningless)."""
import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

ROOT = Path(__file__).resolve().parent.parent
OWNER_MODE = os.environ.get("TEST_RUNTIME") == "owner"   # run the API as the owner role: the single-user-host fallback
ADMIN = os.environ.get("TEST_ADMIN_DSN", "postgresql://postgres:postgres@localhost:5432/postgres")


def _dsn(user, pw, db):
    base = psycopg.conninfo.conninfo_to_dict(ADMIN)
    host, port = base.get("host", "localhost"), base.get("port", "5432")
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


@pytest.fixture(scope="session")
def database():
    name = "praxis_t_" + uuid.uuid4().hex[:8]
    admin = psycopg.connect(ADMIN, autocommit=True)
    exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname='praxis_test_owner'").fetchone()
    if not exists:
        admin.execute("CREATE ROLE praxis_test_owner LOGIN CREATEROLE PASSWORD 'o'")
    admin.execute(f'CREATE DATABASE "{name}" OWNER praxis_test_owner')
    with psycopg.connect(ADMIN.rsplit("/", 1)[0] + "/" + name, autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")
    owner_url = _dsn("praxis_test_owner", "o", name)
    env = {**os.environ, "MIGRATION_DATABASE_URL": owner_url, "COACH_KEY": "test-coach-key-0123456789abcdef", "SUBMITTER_KEY": "test-submitter-key-0123456789ab"}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, "-m", "scripts.seed"], cwd=ROOT, env=env, check=True)
    admin.execute("ALTER ROLE praxis_app LOGIN PASSWORD 'a'")   # roles are cluster-wide; use the admin connection
    yield {"name": name, "owner": owner_url, "app": _dsn("praxis_app", "a", name)}
    admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    admin.close()


@pytest_asyncio.fixture(scope="session")
async def app(database):
    os.environ["DATABASE_URL"] = database["owner"] if OWNER_MODE else database["app"]
    os.environ["SESSION_RATE_PER_HOUR"] = "1000"
    os.environ["PUBLIC_RATE_PER_MIN"] = "100000"
    from app.main import app as fastapi_app
    async with fastapi_app.router.lifespan_context(fastapi_app):
        yield fastapi_app


@pytest_asyncio.fixture(scope="session")
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


COACH = {"X-API-Key": "test-coach-key-0123456789abcdef"}
SUBMITTER = {"X-API-Key": "test-submitter-key-0123456789ab"}


async def new_sandbox(client, ip="10.0.0.1"):
    r = await client.post("/api/public/demo-session", headers={"x-forwarded-for": ip + "," + ip})
    assert r.status_code == 200, r.text
    j = r.json()
    return {"X-Demo-Session": j["token"]}, j


@pytest.fixture
def su_sql(database):
    """Superuser connection for assertions on raw tables and for arranging state (e.g. expiring a sandbox).
    The non-superuser owner is deliberately NOT used: FORCE ROW LEVEL SECURITY hides tenant rows from it too."""
    base = ADMIN.rsplit("/", 1)[0] + "/" + database["name"]
    with psycopg.connect(base, autocommit=True) as c:
        yield c


@pytest_asyncio.fixture
async def worker_paused(app):
    """Stop the app's background worker so a test can drive the queue by hand, then restore it."""
    from app import jobs
    jobs.ENABLED = False
    await asyncio.sleep(1.3)           # let an in-flight poll finish
    yield
    jobs.ENABLED = True


least_privilege = pytest.mark.skipif(OWNER_MODE, reason="needs the separate least-privilege runtime role")
