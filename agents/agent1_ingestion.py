"""
agents/agent1_ingestion.py — Case Intake & Structuring
=======================================================
Thin LangGraph wrapper around the existing ML pipeline.

What this does:
  1. Reads file paths from state (alerts_csv, transactions_csv,
     customers_csv, accounts_csv).
  2. Calls your already-written pipeline.run(paths) which returns
     the full classification result.
  3. Parses that result into SARAgentState fields.
  4. Sets the sar_worthy flag — if False, the graph exits here
     and no LLM is ever called.

Your pipeline.py is the heavy lifter.
This file is just the handshake between pipeline.py and LangGraph.
"""

import logging
from datetime import datetime, timezone

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ML_DIR = _PROJECT_ROOT / "ml" / "hack-o-hire"

if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_ML_DIR) not in sys.path:
    sys.path.insert(0, str(_ML_DIR))

from state import SARState as SARAgentState

# ── Import your existing ML pipeline ──────────────────────────────────
# pipeline.py lives at ml/hack-o-hire/pipeline.py
# It already handles: CSV parsing, feature extraction, classification,
# structured_case assembly.
# The only contract this agent needs: pipeline.run_pipeline(paths) → dict
from pipeline import run_pipeline as run_ml_pipeline

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
# Agent node                                                          #
# ------------------------------------------------------------------ #

def agent1_ingestion(state: SARAgentState) -> SARAgentState:
    """
    LangGraph node for Agent 1.

    Expects these keys in state on entry (set by main.py before graph.invoke):
        case_id          : str  — e.g. "CASE-2026-007"
        alerts_csv       : str  — absolute path to alerts CSV
        transactions_csv : str  — absolute path to transactions CSV
        customers_csv    : str  — absolute path to customers CSV
        accounts_csv     : str  — absolute path to accounts CSV

    Sets on return:
        sar_worthy, confidence_score, typology, risk_score,
        structured_case, error_log
    """
    case_id: str = state.get("case_id", f"CASE-UNKNOWN-{_ts()}")
    logger.info(f"Agent 1 — starting ingestion for {case_id}")

    errors: list[str] = []

    # ── 1. Collect file paths from state ──────────────────────────
    # ML pipeline expects an 'input_dir' containing the required CSVs/JSONs.
    # We infer it from 'transactions_csv' or 'input_dir' in state.
    input_dir = state.get("input_dir", "")
    if not input_dir and state.get("transactions_csv"):
        input_dir = str(Path(state.get("transactions_csv")).parent)

    if not input_dir:
        msg = (
            f"[{_ts()}] Agent1 [{case_id}]: "
            "Missing input_dir or transactions_csv in state. "
            "Cannot run ML pipeline."
        )
        logger.error(msg)
        # Conservative fallback: flag as SAR-worthy so a human reviews it.
        return {
            **state,
            "sar_worthy":       True,
            "confidence_score": 0.5,
            "typology":         "Unknown",
            "risk_score":       0.5,
            "structured_case":  {},
            "error_log":        [msg],
        }

    # ── 2. Call your existing ML pipeline ─────────────────────────
    try:
        result: dict = run_ml_pipeline(
            input_dir=input_dir,
            output_csv=Path(input_dir) / "data_aggregated.csv" if input_dir else None
        )
    except Exception as e:
        msg = f"[{_ts()}] Agent1 [{case_id}]: ML pipeline raised an exception — {e}"
        logger.error(msg, exc_info=True)
        errors.append(msg)
        # Conservative fallback
        result = {
            "sar_worthy":       True,
            "confidence_score": 0.5,
            "typology":         "Unknown",
            "risk_score":       0.5,
            "structured_case":  {},
        }

    # ── 3. Parse pipeline output ───────────────────────────────────
    # pipeline.run() is expected to return a dict with these keys.
    # If any key is missing we use a safe default and log it.
    sar_worthy       = bool(result.get("sar_worthy", True))
    confidence_score = float(result.get("confidence_score", 0.5))
    typology         = str(result.get("typology", "Unknown"))
    risk_score       = float(result.get("risk_score", 0.5))
    structured_case  = result.get("structured_case", {})

    # Validate structured_case has the three required keys
    for required_key in ("customer", "accounts", "transactions"):
        if required_key not in structured_case:
            msg = (
                f"[{_ts()}] Agent1 [{case_id}]: "
                f"structured_case missing key '{required_key}' — "
                "downstream agents may behave unexpectedly."
            )
            logger.warning(msg)
            errors.append(msg)
            structured_case.setdefault(
                required_key, {} if required_key == "customer" else []
            )

    # ── 4. Log summary ─────────────────────────────────────────────
    logger.info(
        f"Agent 1 — {case_id} | "
        f"SAR-worthy: {sar_worthy} (conf: {confidence_score:.2f}) | "
        f"Typology: {typology} | Risk: {risk_score:.2f}"
    )

    if not sar_worthy:
        logger.info(
            f"Agent 1 — {case_id} is NON-SAR. "
            "Pipeline exits here — no LLM will be called."
        )

    # ── 5. Write to state ──────────────────────────────────────────
    return {
        **state,
        "sar_worthy":       sar_worthy,
        "confidence_score": round(confidence_score, 4),
        "typology":         typology,
        "risk_score":       round(risk_score, 4),
        "structured_case":  structured_case,
        "error_log":        errors,
        # Initialise all downstream fields so LangGraph
        # never hits a KeyError on a conditional bypass path.
        "plan":                  state.get("plan", {}),
        "requires_enrichment":   state.get("requires_enrichment", False),
        "triggered_rules":       state.get("triggered_rules", []),
        "quantified_indicators": state.get("quantified_indicators", {}),
        "cognitive_event_flow":  state.get("cognitive_event_flow", {}),
        "enrichment_data":       state.get("enrichment_data", {}),
        "sar_draft":             state.get("sar_draft", ""),
        "reasoning_traces":      state.get("reasoning_traces", []),
        "compliance_passed":     state.get("compliance_passed", False),
        "compliance_issues":     state.get("compliance_issues", []),
        "quality_score":         state.get("quality_score", 0.0),
        "revision_count":        state.get("revision_count", 0),
    }


# ------------------------------------------------------------------ #
# Conditional edge — read by LangGraph graph wiring in pipeline.py   #
# ------------------------------------------------------------------ #

def route_after_ingestion(state: SARAgentState) -> str:
    """
    Called by LangGraph after agent1_ingestion completes.

    Returns:
        "planner"  — SAR-worthy case, continue to Agent 2.
        "end"      — Non-SAR case, stop here, no LLM called.

    Wire this in pipeline.py:
        graph.add_conditional_edges(
            "agent1_ingestion",
            route_after_ingestion,
            {"planner": "agent2_planner", "end": END},
        )
    """
    return "planner" if state.get("sar_worthy", False) else "end"


# ------------------------------------------------------------------ #
# Helper                                                              #
# ------------------------------------------------------------------ #

def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()