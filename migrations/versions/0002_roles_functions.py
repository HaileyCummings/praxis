"""least-privilege role, sandbox lifecycle functions"""
from pathlib import Path
from alembic import op
revision = "0002"
down_revision = "0001"
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0002_roles_and_functions.sql").read_text())

def downgrade() -> None:
    op.execute("""
      DROP FUNCTION IF EXISTS create_demo_org(interval,int), curated_org_id(), resolve_key(text), resolve_demo(text,int);
    """)
