"""
retriever.py — cosine similarity search over sar_vector DB.

Called by agent5_narrative.py to fetch relevant SAR template
chunks before passing them to the LLM.
"""

import os
import psycopg2
from rag.embeddings import embed


def retrieve(query: str, top_k: int = 3) -> list[str]:
    """
    Embed the query and return the top_k most relevant document chunks.

    Args:
        query:  Free-text description of the current case / typology.
        top_k:  Number of chunks to return (default 3).

    Returns:
        List of raw text chunks, most relevant first.
    """
    query_vec = embed(query)

    conn = psycopg2.connect(os.environ["VECTOR_DB_URL"])
    cur = conn.cursor()

    cur.execute(
        """
        SELECT chunk_text
        FROM sar_documents
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """,
        (query_vec, top_k)
    )

    results = [row[0] for row in cur.fetchall()]
    cur.close()
    conn.close()

    return results


def retrieve_with_scores(query: str, top_k: int = 3) -> list[dict]:
    """
    Same as retrieve() but also returns the cosine distance score.
    Useful for debugging relevance quality.
    """
    query_vec = embed(query)

    conn = psycopg2.connect(os.environ["VECTOR_DB_URL"])
    cur = conn.cursor()

    cur.execute(
        """
        SELECT chunk_text, embedding <=> %s::vector AS score
        FROM sar_documents
        ORDER BY score
        LIMIT %s
        """,
        (query_vec, top_k)
    )

    results = [{"chunk": row[0], "score": round(float(row[1]), 4)} for row in cur.fetchall()]
    cur.close()
    conn.close()

    return results