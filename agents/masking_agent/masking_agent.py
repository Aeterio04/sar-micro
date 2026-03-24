"""
masking_agent.py
================
AI-Privacy Guard Layer — SAR Narrative Generator (Team Baymax).

Role
----
Sits between the backend and the LLM pipeline. Masks PII in
AgentState.structured_case before any LLM agent sees it, and
restores real values in the final SAR narrative after Agent 6.

Pipeline position
-----------------
  [Backend — Call 1]
    Agent 1 runs independently → writes sar_worthy, confidence_score,
    typology, risk_score to AgentState → returns to backend.

  [Backend — between calls]
    Backend fetches structured_case from RDS, populates AgentState.
    Backend calls THIS agent  action="mask".
    Returns masked AgentState to backend.

  [Backend — Call 2]
    Agents 2 → 3 → 4 → 5 → 6  all receive masked state.
    LLM (Bedrock / Claude) never sees real PII.

  [Backend — after Agent 6]
    Backend calls THIS agent  action="unmask"  with final SAR narrative.
    Real PII restored.  Narrative goes to Analyst Review UI.

  [Backend — after approval]
    action="delete_map"  purges RDS rows for this case.

What gets masked — from AgentState structured_case schema
----------------------------------------------------------
Per the AgentState contract (state definition document):

  customer  (dict)
    risk_rating        : str   "LOW"|"MEDIUM"|"HIGH"  — NOT PII
    customer_type      : str   "individual"|"corporate" — NOT PII
    nationality        : str   ISO-2  — NOT PII
    pep_flag           : bool  — NOT PII
    previous_sar_count : int   — NOT PII
    ➜ No PII fields.  Passed through unchanged.

  accounts[]  (list of dicts)
    account_id         : str   internal system ID — NOT PII
    account_type       : str   — NOT PII
    account_age_days   : int   — NOT PII
    international_txn  : bool  — NOT PII
    ➜ No PII fields.  Passed through unchanged.

  transactions[]  (list of dicts)
    txn_id              : str   internal ID — NOT PII
    txn_date            : str   ISO-8601 — NOT PII
    txn_type            : str   CREDIT|DEBIT|WIRE_OUT|WIRE_IN|INTERNAL_TRANSFER — NOT PII
    amount              : float — NOT PII
    currency            : str   ISO-4217 — NOT PII
    channel             : str   NEFT|RTGS|IMPS|CASH|SWIFT|BRANCH — NOT PII
    counterparty_name   : str   ← PII  →  <NAME_XXXXXXXX>
    counterparty_account: str   ← PII  →  <ACCOUNT_XXXXXXXX>
    counterparty_country: str   ISO-2 — NOT PII
    is_high_value       : bool  — NOT PII
    velocity_score      : float — NOT PII
    ➜ ONLY counterparty_name and counterparty_account are masked.

Token format
------------
  <ENTITY_TYPE_XXXXXXXX>
  counterparty_name    → <NAME_4A3F1B2C>
  counterparty_account → <ACCOUNT_9D7E2A0F>

  Same (case_id, raw_value) → same token always (deterministic per case).
  Tokens are globally unique (UNIQUE constraint on token column in RDS).

Note on Agent 3 compatibility
------------------------------
Agent 3's analyse_case() reads counterparty_name and counterparty_country
from transactions.  After masking, counterparty_name will be a token string.
Agent 3 will classify and flag based on the token — this is intentional.
The narrative agent (Agent 5) receives the token in its output and
unmask_sar_narrative() restores it before the Analyst UI.
counterparty_country is NOT masked so FATF/jurisdiction logic in Agent 3
continues to work correctly on the real ISO-2 code.
"""

from __future__ import annotations

import copy
import logging
import re
import uuid
from typing import Any

import psycopg2
import psycopg2.errors
import psycopg2.extras

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


# ---------------------------------------------------------------------------
# PII field registry
# Derived directly from the AgentState structured_case schema.
# ---------------------------------------------------------------------------

# transactions[] — the ONLY sub-dict containing PII per the state definition
TRANSACTION_PII_FIELDS: dict[str, str] = {
    "counterparty_name":    "NAME",
    "counterparty_account": "ACCOUNT",
}

# customer and accounts have NO PII fields per the state definition.
# Kept as explicit empty dicts so downstream code has a single registry to query.
CUSTOMER_PII_FIELDS: dict[str, str] = {}
ACCOUNT_PII_FIELDS:  dict[str, str] = {}


# ---------------------------------------------------------------------------
# Free-text PII patterns
# Used by mask_text() only — for unstructured strings outside structured_case.
# Not applied to structured_case fields (those use the registry above).
# ---------------------------------------------------------------------------

PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SSN",     re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL",   re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("PHONE",   re.compile(
        r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?)?\d{3,4}[-.\s]?\d{4}\b"
    )),
    ("ADDRESS", re.compile(
        r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,4}"
        r"(?:St(?:reet)?|Ave(?:nue)?|Blvd|Boulevard|Rd|Road|"
        r"Ln|Lane|Dr|Drive|Ct|Court|Pl|Place|Way|Terrace|Trl|Trail)"
        r"(?:[,\s]+(?:[A-Z]{2}|\d{5}(?:-\d{4})?))?",
        re.IGNORECASE,
    )),
    ("NAME",    re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}\b")),
]


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def get_connection(db_config: dict[str, Any]) -> psycopg2.extensions.connection:
    """Open and return a new psycopg2 connection from a config dict."""
    return psycopg2.connect(
        host=db_config["host"],
        port=int(db_config.get("port", 5432)),
        dbname=db_config["dbname"],
        user=db_config["user"],
        password=db_config["password"],
        sslmode=db_config.get("sslmode", "require"),
    )


def ensure_table(conn: psycopg2.extensions.connection) -> None:
    """Create pii_mask_map + indexes if they do not exist (idempotent)."""
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pii_mask_map (
                id          SERIAL       PRIMARY KEY,
                case_id     TEXT         NOT NULL,
                token       TEXT         NOT NULL UNIQUE,
                entity_type TEXT         NOT NULL,
                real_value  TEXT         NOT NULL,
                created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
                CONSTRAINT  uq_case_value UNIQUE (case_id, real_value)
            );
            CREATE INDEX IF NOT EXISTS idx_pii_case_id ON pii_mask_map (case_id);
            CREATE INDEX IF NOT EXISTS idx_pii_token   ON pii_mask_map (token);
        """)
    conn.commit()


# ---------------------------------------------------------------------------
# Token management
# ---------------------------------------------------------------------------

def _make_token(entity_type: str) -> str:
    suffix = uuid.uuid4().hex[:8].upper()
    return f"<{entity_type}_{suffix}>"


def _get_or_create_token(
    conn: psycopg2.extensions.connection,
    case_id: str,
    entity_type: str,
    real_value: str,
) -> str:
    """
    Return the existing token for (case_id, real_value) or create one.

    Uses two separate cursor contexts (SELECT then INSERT) so no cursor
    is reused across operations.  ON CONFLICT DO NOTHING handles concurrent
    Lambda invocations.  Retries up to 5× on token UNIQUE collision (rare).
    """
    # SELECT
    with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
        cur.execute(
            "SELECT token FROM pii_mask_map WHERE case_id = %s AND real_value = %s",
            (case_id, real_value),
        )
        row = cur.fetchone()
    if row:
        return row["token"]

    # INSERT with collision retry
    for _ in range(5):
        token = _make_token(entity_type)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO pii_mask_map (case_id, token, entity_type, real_value)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (case_id, real_value) DO NOTHING
                    RETURNING token
                    """,
                    (case_id, token, entity_type, real_value),
                )
                returned = cur.fetchone()
            conn.commit()

            if returned:
                logger.debug("TOKEN CREATE [%s] '%s' → '%s'  case=%s",
                             entity_type, real_value, token, case_id)
                return token

            # Concurrent writer won the race — re-fetch their token
            with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute(
                    "SELECT token FROM pii_mask_map WHERE case_id = %s AND real_value = %s",
                    (case_id, real_value),
                )
                row = cur.fetchone()
            if row:
                return row["token"]

        except psycopg2.errors.UniqueViolation:
            conn.rollback()   # token column collision — retry with new token

    raise RuntimeError(
        f"Could not create unique token after 5 attempts "
        f"(case_id={case_id!r}, entity_type={entity_type!r})"
    )


def _mask_value(
    value: Any,
    entity_type: str,
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> Any:
    """
    Tokenise a single scalar value.
    Non-strings and empty/whitespace-only strings are returned unchanged.
    """
    if not isinstance(value, str) or not value.strip():
        return value
    return _get_or_create_token(conn, case_id, entity_type, value)


# ---------------------------------------------------------------------------
# PUBLIC: mask_structured_case
# ---------------------------------------------------------------------------

def mask_structured_case(
    structured_case: dict[str, Any],
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> dict[str, Any]:
    """
    Mask PII in AgentState.structured_case before the LLM pipeline runs.

    Per the AgentState schema only transactions[].counterparty_name and
    transactions[].counterparty_account are PII.  Everything else —
    customer fields, account fields, all other transaction fields — is
    returned exactly as received.

    Deep-copies the input so the caller's dict is never mutated.

    Args:
        structured_case : AgentState.structured_case populated by the backend.
        case_id         : SAR case ID — partition key in RDS pii_mask_map.
        conn            : Open psycopg2 connection.

    Returns:
        New dict with PII tokens in transactions[].counterparty_name /
        counterparty_account.  All other values identical to input.
    """
    sc = copy.deepcopy(structured_case)

    # customer — no PII fields, nothing to do
    # accounts — no PII fields, nothing to do

    # transactions — mask counterparty_name and counterparty_account only
    transactions: list[dict[str, Any]] = sc.get("transactions", [])
    for idx, txn in enumerate(transactions):
        for field, entity_type in TRANSACTION_PII_FIELDS.items():
            if field in txn:
                original = txn[field]
                txn[field] = _mask_value(original, entity_type, case_id, conn)
                if txn[field] != original:
                    logger.info(
                        "MASK  transactions[%d].%s  [%s]  case=%s",
                        idx, field, entity_type, case_id,
                    )
    sc["transactions"] = transactions
    return sc


# ---------------------------------------------------------------------------
# PUBLIC: unmask_sar_narrative
# ---------------------------------------------------------------------------

def unmask_sar_narrative(
    narrative: str | dict[str, Any],
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> str | dict[str, Any]:
    """
    Restore all tokens in the final SAR output to real PII values.

    Fetches the complete token → real_value map in ONE query, then
    replaces all tokens in Python — zero per-token DB round-trips.

    Args:
        narrative : SAR output from Agent 6 — str or dict.
        case_id   : SAR case ID.
        conn      : Open psycopg2 connection.

    Returns:
        Same type as input with all tokens replaced by real values.
    """
    with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
        cur.execute(
            "SELECT token, real_value FROM pii_mask_map WHERE case_id = %s",
            (case_id,),
        )
        rows = cur.fetchall()

    if not rows:
        logger.warning("unmask_sar_narrative: no mappings for case_id=%s", case_id)
        return narrative

    token_map: dict[str, str] = {r["token"]: r["real_value"] for r in rows}
    logger.info("UNMASK  %d tokens loaded  case=%s", len(token_map), case_id)

    def _replace(text: str) -> str:
        for token, real_value in token_map.items():
            if token in text:
                text = text.replace(token, real_value)
                logger.info("UNMASK  '%s' → '%s'  case=%s", token, real_value, case_id)
        return text

    def _recurse(obj: Any) -> Any:
        if isinstance(obj, str):
            return _replace(obj)
        if isinstance(obj, dict):
            return {k: _recurse(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_recurse(item) for item in obj]
        return obj

    return _recurse(narrative)


# ---------------------------------------------------------------------------
# PUBLIC: mask_text  (free-text / unstructured fields)
# ---------------------------------------------------------------------------

def mask_text(
    text: str,
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> str:
    """
    Regex-based PII masking for unstructured free-text strings.

    Use this for alert descriptions, agent notes, or any text arriving
    OUTSIDE structured_case.  Do NOT call this on structured_case fields —
    those go through mask_structured_case() via the registry.

    Pattern priority (first match wins): SSN > EMAIL > PHONE > ADDRESS > NAME.
    Overlapping spans are deduplicated.
    """
    if not isinstance(text, str) or not text.strip():
        return text

    matches: list[tuple[int, int, str, str]] = []
    consumed: list[tuple[int, int]] = []

    for entity_type, pattern in PII_PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.start(), m.end()
            if any(cs < end and start < ce for cs, ce in consumed):
                continue
            matches.append((start, end, entity_type, m.group()))
            consumed.append((start, end))

    if not matches:
        return text

    matches.sort(key=lambda x: x[0])
    parts: list[str] = []
    cursor = 0
    for start, end, entity_type, raw_value in matches:
        parts.append(text[cursor:start])
        token = _get_or_create_token(conn, case_id, entity_type, raw_value)
        parts.append(token)
        logger.info("MASK  text [%s] '%s' → '%s'  case=%s",
                    entity_type, raw_value, token, case_id)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


# ---------------------------------------------------------------------------
# Audit helpers
# ---------------------------------------------------------------------------

def get_mask_map(
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> list[dict[str, str]]:
    """Return all token ↔ real_value entries for a case (for audit trail)."""
    with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
        cur.execute(
            """
            SELECT token, entity_type, real_value, created_at
            FROM   pii_mask_map
            WHERE  case_id = %s
            ORDER  BY created_at
            """,
            (case_id,),
        )
        return [dict(r) for r in cur.fetchall()]


def delete_mask_map(
    case_id: str,
    conn: psycopg2.extensions.connection,
) -> int:
    """
    Purge all token mappings for a case after the approved SAR is archived.
    Returns the number of rows deleted.
    """
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM pii_mask_map WHERE case_id = %s RETURNING id",
            (case_id,),
        )
        deleted = cur.rowcount
    conn.commit()
    logger.info("delete_mask_map: %d rows deleted  case=%s", deleted, case_id)
    return deleted
