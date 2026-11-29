CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    doc_id text PRIMARY KEY,
    sha256 text NOT NULL,
    pipeline_version text NOT NULL,
    indexed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    chunk_id text PRIMARY KEY,
    doc_id text NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    location text NOT NULL,
    content text NOT NULL,
    embedding vector(384) NOT NULL,
    search_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('russian', content) || to_tsvector('simple', content)
    ) STORED
);

CREATE INDEX chunks_embedding_hnsw ON chunks
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
CREATE INDEX chunks_text_gin ON chunks USING gin (search_tsv);
CREATE INDEX chunks_doc_id ON chunks (doc_id);
