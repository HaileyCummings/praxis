"""domain registry, timestamped evidence events, domain measurement view"""
from pathlib import Path
from alembic import op
revision = "0006"
down_revision = "0005"
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0006_domains.sql").read_text())

def downgrade() -> None:
    op.execute("""
      DROP VIEW IF EXISTS v_domain_measurements;
      DROP TABLE IF EXISTS evidence_events;
      DELETE FROM rubrics WHERE domain IN ('gymnastics','automotive');
      ALTER TABLE rubrics DROP CONSTRAINT IF EXISTS rubrics_domain_fk;
      DROP TABLE IF EXISTS domains;
      ALTER TABLE rubrics ADD CONSTRAINT rubrics_domain_check CHECK (domain IN ('culinary','golf','track'));
      DROP FUNCTION IF EXISTS evidence_events_guard();
    """)
