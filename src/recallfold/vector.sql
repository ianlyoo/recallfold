-- Optional: vectors for search by meaning (pgvector). Without this table, search is PGroonga full text only.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS embeddings (
    memory_id bigint NOT NULL REFERENCES memories (id) ON DELETE CASCADE,
    chunk smallint NOT NULL,                      -- a long memory gets one vector per chunk of <= 1,000 characters
    sha text NOT NULL,                            -- sha256 of model name + text: a changed text is embedded again
    embedding vector(1024) NOT NULL,              -- bge-m3 dense vectors, unit length
    PRIMARY KEY (memory_id, chunk)
);

CREATE INDEX IF NOT EXISTS embeddings_hnsw ON embeddings USING hnsw (embedding vector_cosine_ops);
