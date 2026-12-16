"""core schema, RLS, integrity triggers"""
from pathlib import Path
from alembic import op
revision = "0001"
down_revision = None
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0001_core.sql").read_text())

def downgrade() -> None:
    op.execute("""
      DROP TABLE IF EXISTS evidence_runs, demo_sessions, jobs, metrics, reviews, assessments,
                           submissions, knowledge, rubrics, athletes, users, organizations CASCADE;
      DROP FUNCTION IF EXISTS forbid_ai_draft_change(), review_must_match(), current_org();
    """)
