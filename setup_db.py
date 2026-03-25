"""
setup_db.py — Create pgvector extension and sar_documents table.
Run once before indexing.

Usage:
    python setup_db.py
"""

from config import VECTOR_DB_URL
import psycopg2

conn = psycopg2.connect(VECTOR_DB_URL)
cur  = conn.cursor()

print("Creating pgvector extension...")
cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")

print("Creating sar_documents table...")
cur.execute("""
    CREATE TABLE IF NOT EXISTS sar_documents (
        id         SERIAL PRIMARY KEY,
        filename   TEXT   NOT NULL,
        chunk_text TEXT   NOT NULL,
        embedding  vector(384)
    );
""")

print("Creating ivfflat index...")
cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_sar_docs_embedding
    ON sar_documents USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
""")

conn.commit()
cur.close()
conn.close()
print("Done. Run python -m rag.indexer next.")
