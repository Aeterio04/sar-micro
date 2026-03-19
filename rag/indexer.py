"""
indexer.py — run once to seed sar_vector DB with document embeddings.

Usage:
    python -m rag.indexer

Place all .txt files in the documents/ folder before running.
"""

import os
import textwrap
import psycopg2
from rag.embeddings import embed_batch

DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "documents")
CHUNK_SIZE = 1200          # characters per chunk (~300 words)
CHUNK_OVERLAP = 100        # overlap between chunks to preserve context


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = start + size
        chunks.append(text[start:end].strip())
        start += size - overlap
    return [c for c in chunks if len(c) > 50]  # drop tiny trailing chunks


def index_documents():
    conn = psycopg2.connect(os.environ["VECTOR_DB_URL"])
    cur = conn.cursor()

    # clear old embeddings so re-runs are idempotent
    cur.execute("DELETE FROM sar_documents")

    for fname in os.listdir(DOCS_DIR):
        if not fname.endswith(".txt"):
            continue

        fpath = os.path.join(DOCS_DIR, fname)
        text = open(fpath, encoding="utf-8").read()
        chunks = chunk_text(text)

        print(f"Indexing {fname} → {len(chunks)} chunks")

        embeddings = embed_batch(chunks)

        for chunk, embedding in zip(chunks, embeddings):
            cur.execute(
                "INSERT INTO sar_documents (filename, chunk_text, embedding) VALUES (%s, %s, %s)",
                (fname, chunk, embedding)
            )

    conn.commit()
    cur.close()
    conn.close()
    print("Indexing complete.")


if __name__ == "__main__":
    index_documents()