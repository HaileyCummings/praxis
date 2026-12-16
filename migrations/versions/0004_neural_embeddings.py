"""neural embedding columns and the retrieval evaluation set"""
from pathlib import Path
from alembic import op
revision = "0004"
down_revision = "0003"
SQL = Path(__file__).resolve().parents[1] / "sql"

def upgrade() -> None:
    op.execute((SQL / "0004_neural_embeddings.sql").read_text())

def downgrade() -> None:
    op.execute("""
      DROP TABLE IF EXISTS eval_queries;
      DROP INDEX IF EXISTS knowledge_neural_hnsw;
      ALTER TABLE knowledge DROP CONSTRAINT IF EXISTS knowledge_neural_pair, DROP COLUMN IF EXISTS embedding_neural, DROP COLUMN IF EXISTS embedding_neural_model;
    """)
