import os
from pathlib import Path
from alembic import context
from sqlalchemy import create_engine

def _url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    for a in ("postgres://", "postgresql://"):
        if url.startswith(a):
            return "postgresql+psycopg://" + url[len(a):]
    return url

def run() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()

run()
