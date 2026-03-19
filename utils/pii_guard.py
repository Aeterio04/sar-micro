"""
pii_guard.py — redact sensitive fields before every LLM call.

Usage:
    from utils.pii_guard import redact

    safe_text = redact(raw_text)
"""

import re

# Each tuple: (label, compiled regex)
_PII_PATTERNS = [
    ("ACCOUNT_NUMBER",  re.compile(r"\b\d{8,20}\b")),
    ("IBAN",            re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{4}\d{7}([A-Z0-9]?){0,16}\b")),
    ("SWIFT_BIC",       re.compile(r"\b[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?\b")),
    ("CARD_NUMBER",     re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("EMAIL",           re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Z|a-z]{2,}\b")),
    ("PHONE",           re.compile(r"\b(\+?\d[\d\s\-().]{7,}\d)\b")),
    ("DATE_OF_BIRTH",   re.compile(r"\b(dob|date of birth|born on)[:\s]+[\d/\-]{6,10}\b", re.IGNORECASE)),
    ("NATIONAL_ID",     re.compile(r"\b[A-Z]{1,2}\d{6,9}[A-Z]?\b")),
    ("IP_ADDRESS",      re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")),
]


def redact(text: str) -> str:
    """
    Redact all PII patterns from text.
    Replaces each match with [LABEL_REDACTED].

    Args:
        text: Raw string that may contain PII.

    Returns:
        Cleaned string safe to pass to an LLM.
    """
    for label, pattern in _PII_PATTERNS:
        text = pattern.sub(f"[{label}_REDACTED]", text)
    return text


def redact_dict(data: dict) -> dict:
    """
    Recursively redact all string values in a dict.
    Useful for redacting the full state before logging or LLM calls.

    Args:
        data: Dict (can be nested) with potential PII in string values.

    Returns:
        New dict with all string values redacted.
    """
    cleaned = {}
    for key, value in data.items():
        if isinstance(value, str):
            cleaned[key] = redact(value)
        elif isinstance(value, dict):
            cleaned[key] = redact_dict(value)
        elif isinstance(value, list):
            cleaned[key] = [
                redact(item) if isinstance(item, str)
                else redact_dict(item) if isinstance(item, dict)
                else item
                for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned