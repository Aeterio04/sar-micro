"""
retriever.py — cosine similarity search over sar_vector DB.

Two retrieval modes:
  retrieve(query, top_k)                    — searches entire table
  retrieve_from_folder(folder, query, top_k) — scoped to a subfolder prefix

Folder values match the subdirectory names used by the indexer:
  "typology"           → rag/docs/typology/
  "guideline how to"   → rag/docs/guideline how to/
  "sar case examples"  → rag/docs/sar case examples/
"""

import os
import psycopg2
from rag.embeddings import embed
from config import VECTOR_DB_URL


def _connect():
    return psycopg2.connect(VECTOR_DB_URL or os.environ["VECTOR_DB_URL"])


def retrieve(query: str, top_k: int = 3) -> list[str]:
    """Semantic search across the entire sar_documents table."""
    query_vec = embed(query)
    conn = _connect()
    cur  = conn.cursor()
    cur.execute(
        "SELECT chunk_text FROM sar_documents "
        "ORDER BY embedding <=> %s::vector LIMIT %s",
        (query_vec, top_k),
    )
    results = [row[0] for row in cur.fetchall()]
    cur.close()
    conn.close()
    return results


def retrieve_from_folder(folder: str, query: str, top_k: int = 3) -> list[str]:
    """
    Semantic search scoped to a specific subfolder.

    Uses a LIKE prefix filter on the filename column so only chunks
    from that folder participate in the similarity ranking.

    Args:
        folder : subfolder name, e.g. 'typology', 'guideline how to',
                 'sar case examples'
        query  : free-text search query
        top_k  : number of chunks to return
    """
    query_vec = embed(query)
    prefix    = folder.rstrip("/") + "/%"   # matches 'typology/structuring.pdf' etc.
    conn = _connect()
    cur  = conn.cursor()
    cur.execute(
        "SELECT chunk_text FROM sar_documents "
        "WHERE filename LIKE %s "
        "ORDER BY embedding <=> %s::vector LIMIT %s",
        (prefix, query_vec, top_k),
    )
    results = [row[0] for row in cur.fetchall()]
    cur.close()
    conn.close()
    return results


def retrieve_with_scores(query: str, top_k: int = 3) -> list[dict]:
    """Full-table search that also returns cosine distance scores (for debugging)."""
    query_vec = embed(query)
    conn = _connect()
    cur  = conn.cursor()
    cur.execute(
        "SELECT chunk_text, embedding <=> %s::vector AS score "
        "FROM sar_documents ORDER BY score LIMIT %s",
        (query_vec, top_k),
    )
    results = [{"chunk": row[0], "score": round(float(row[1]), 4)} for row in cur.fetchall()]
    cur.close()
    conn.close()
    return results