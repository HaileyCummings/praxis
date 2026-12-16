-- Neural embeddings beside the lexical ones, and a shared evaluation set so retrieval quality is measured in SQL.
ALTER TABLE knowledge
  ADD COLUMN embedding_neural       vector(384),
  ADD COLUMN embedding_neural_model text,
  ADD CONSTRAINT knowledge_neural_pair CHECK ((embedding_neural IS NULL) = (embedding_neural_model IS NULL));
CREATE INDEX knowledge_neural_hnsw ON knowledge USING hnsw (embedding_neural vector_cosine_ops);

-- Evaluation queries are shared reference data (no tenant). The runtime role may read them and nothing else.
CREATE TABLE eval_queries (
  id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  query              text   NOT NULL UNIQUE CHECK (length(query) BETWEEN 3 AND 300),
  expected_source_id text   NOT NULL,
  kind               text   NOT NULL CHECK (kind IN ('paraphrase','keyword','indirect')),
  embedding          vector(256) NOT NULL,
  embedding_neural   vector(384),
  embedding_model    text   NOT NULL,
  embedding_neural_model text,
  CHECK ((embedding_neural IS NULL) = (embedding_neural_model IS NULL))
);
CREATE INDEX eval_queries_expected ON eval_queries (expected_source_id);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'praxis_app') THEN
    GRANT SELECT ON eval_queries TO praxis_app;
    GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO praxis_app;
  END IF;
END $$;
