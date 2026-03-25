"""
json_parser.py — safely parse JSON from LLM output with retry + fallback.

LLMs sometimes wrap JSON in markdown fences or add extra commentary.
This module strips noise and retries before giving up.

Usage:
    from utils.json_parser import parse_llm_json

    result = parse_llm_json(llm_response_text, fallback={"error": "parse_failed"})
"""

import json
import re
import logging

logger = logging.getLogger(__name__)


def _strip_fences(text: str) -> str:
    """Remove markdown code fences like ```json ... ``` or ``` ... ```"""
    text = text.strip()
    # remove ```json or ``` at start
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    # remove ``` at end
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_json_block(text: str) -> str:
    """
    Try to extract the first {...} or [...] block from the text.
    Handles cases where the LLM adds preamble like 'Here is the JSON:'.
    """
    # find first { or [
    for start_char, end_char in [('{', '}'), ('[', ']')]:
        start = text.find(start_char)
        if start == -1:
            continue

        # walk forward tracking nesting depth
        depth = 0
        for i, ch in enumerate(text[start:], start=start):
            if ch == start_char:
                depth += 1
            elif ch == end_char:
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]

    return text  # return as-is and let json.loads raise


def parse_llm_json(text: str, fallback: dict | list | None = None) -> dict | list:
    """
    Parse JSON from an LLM response string.

    Strategy:
      1. Strip markdown fences
      2. Try direct json.loads
      3. Extract first JSON block and retry
      4. Return fallback if all attempts fail

    Args:
        text:     Raw LLM output string.
        fallback: Value to return if parsing fails entirely.
                  Defaults to {"error": "json_parse_failed", "raw": <text>}.

    Returns:
        Parsed dict or list.
    """
    if fallback is None:
        fallback = {"error": "json_parse_failed", "raw": text[:300]}

    if not text or not text.strip():
        logger.warning("parse_llm_json received empty text")
        return fallback

    # attempt 1 — strip fences and parse directly
    cleaned = _strip_fences(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # attempt 2 — extract first JSON block
    extracted = _extract_json_block(cleaned)
    try:
        return json.loads(extracted)
    except json.JSONDecodeError:
        pass

    # attempt 3 — aggressive: remove single-line comments (some LLMs add // ...)
    no_comments = re.sub(r"//.*", "", extracted)
    try:
        return json.loads(no_comments)
    except json.JSONDecodeError:
        pass

    logger.error("parse_llm_json failed all attempts. Raw text: %s", text[:300])
    return fallback


def safe_parse_json(text: str, fallback: dict | list | None = None) -> dict | list | None:
    """
    Alias for parse_llm_json — kept for backward compatibility with agent2_planner.
    """
    return parse_llm_json(text, fallback=fallback)
    """
    Same as parse_llm_json but raises ValueError on failure instead of
    returning a fallback. Use this when a parse failure should halt the agent.
    """
    result = parse_llm_json(text, fallback=None)
    if result is None or (isinstance(result, dict) and result.get("error") == "json_parse_failed"):
        raise ValueError(f"Could not parse LLM output as JSON: {text[:300]}")
    return result