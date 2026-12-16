"""optional event label on submissions"""
from pathlib import Path
from alembic import op
revision = "0005"
down_revision = "0004"
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0005_event_label.sql").read_text())

def downgrade() -> None:
    op.execute("ALTER TABLE submissions DROP COLUMN IF EXISTS event_label;")
