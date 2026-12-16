"""durable job claim/finish functions"""
from pathlib import Path
from alembic import op
revision = "0003"
down_revision = "0002"
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0003_jobs.sql").read_text())

def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS claim_job(interval), finish_job(bigint,boolean,jsonb,text)")
