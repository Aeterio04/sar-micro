"""
agents/agent1_ingestion.py — Case Intake & Structuring
=======================================================
Thin LangGraph wrapper around the existing ML pipeline.

What this does:
  1. Resolves input source from state:
       a) S3 path  — downloads all 4 files from s3_bucket/s3_prefix/ to a temp dir
       b) Local fallback — infers input_dir from transactions_csv (dev/testing only)
  2. Calls pipeline.run_pipeline(input_dir) which returns the classification result.
  3. Parses that result into SARAgentState fields.
  4. Sets the sar_worthy flag — if False, the graph exits here and no LLM is called.

S3 is the ONLY external storage interaction in the entire pipeline.
"""

import logging
import os
import tempfile
from datetime import datetime, timezone

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ML_DIR = _PROJECT_ROOT / "ml" / "hack-o-hire"

if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_ML_DIR) not in sys.path:
    sys.path.insert(0, str(_ML_DIR))

from state import SARAgentState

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

    Call 1 inputs (set by backend before graph.invoke):
        case_id    : str — e.g. "CASE-2026-007"
        s3_bucket  : str — S3 bucket containing the 4 input files
        s3_prefix  : str — S3 key prefix (folder) inside the bucket

    Dev/testing fallback (when s3_bucket is absent):
        transactions_csv : str — local path; input_dir is inferred from its parent

    Sets on return:
        sar_worthy, confidence_score, typology, risk_score, error_log
    Note: structured_case is NOT populated here — it arrives on Call 2 from backend.
    """
    case_id: str = state.get("case_id", f"CASE-UNKNOWN-{_ts()}")
    logger.info(f"Agent 1 — starting ingestion for {case_id}")

    errors: list[str] = []
    _tmp_dir = None  # track temp dir for cleanup

    # ── 1. Resolve input_dir ───────────────────────────────────────
    s3_bucket = state.get("s3_bucket", "")
    s3_prefix = state.get("s3_prefix", "")

    if s3_bucket:
        # Production path: download all 4 files from S3 into a temp dir
        input_dir, _tmp_dir, s3_errors = _fetch_from_s3(s3_bucket, s3_prefix, case_id)
        errors.extend(s3_errors)
        if not input_dir:
            return _error_fallback(state, errors)
    else:
        # Dev/testing fallback: infer input_dir from transactions_csv local path
        txn_csv = state.get("transactions_csv", "")
        if txn_csv:
            input_dir = str(Path(txn_csv).parent)
            logger.info(f"Agent 1 [{case_id}] — using local fallback: {input_dir}")
        else:
            msg = (
                f"[{_ts()}] Agent1 [{case_id}]: "
                "No s3_bucket or transactions_csv in state. Cannot run ML pipeline."
            )
            logger.error(msg)
            errors.append(msg)
            return _error_fallback(state, errors)

    if not input_dir:
        return _error_fallback(state, errors)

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
        result = {
            "sar_worthy":       True,
            "confidence_score": 0.5,
            "typology":         "Unknown",
            "risk_score":       0.5,
        }
    finally:
        # Clean up temp dir if we created one for S3 downloads
        if _tmp_dir:
            import shutil
            shutil.rmtree(_tmp_dir, ignore_errors=True)

    # ── 3. Parse pipeline output ───────────────────────────────────
    sar_worthy       = bool(result.get("sar_worthy", True))
    confidence_score = float(result.get("confidence_score", 0.5))
    typology         = str(result.get("typology", "Unknown"))
    risk_score       = float(result.get("risk_score", 0.5))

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

    # ── 4. Write to state ──────────────────────────────────────────
    # structured_case is NOT set here — it arrives on Call 2 from backend.
    return {
        **state,
        "sar_worthy":       sar_worthy,
        "confidence_score": round(confidence_score, 4),
        "typology":         typology,
        "risk_score":       round(risk_score, 4),
        "error_log":        errors,
        # Initialise all downstream fields so LangGraph
        # never hits a KeyError on a conditional bypass path.
        "structured_case":       state.get("structured_case", {}),
        "plan":                  state.get("plan", {}),
        "requires_enrichment":   state.get("requires_enrichment", False),
        "triggered_rules":       state.get("triggered_rules", []),
        "quantified_indicators": state.get("quantified_indicators", {}),
        "cognitive_event_flow":  state.get("cognitive_event_flow", {}),
        "enrichment_data":       state.get("enrichment_data", {}),
        "sar_draft":             state.get("sar_draft", ""),
        "sar_context_tree":      state.get("sar_context_tree", {}),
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
# S3 fetch helper                                                     #
# ------------------------------------------------------------------ #

# Expected filenames inside the S3 prefix — each file lives in its own subfolder
_S3_INPUT_FILES = [
    ("account_transaction/account_transactions.csv",  "account_transactions.csv"),
    ("transaction_alert/transaction_alerts.csv",      "transaction_alerts.csv"),
    ("customer_kyc/customer_kyc.json",                "customer_kyc.json"),
    ("case_export/case_management.json",              "case_management.json"),
]

def _fetch_from_s3(
    bucket: str, prefix: str, case_id: str
) -> tuple[str, str, list[str]]:
    """
    Download all 4 input files from S3 into a temp directory.

    Returns:
        (input_dir, tmp_dir_path, errors)
        input_dir is '' on failure so caller can detect and bail out.
    """
    errors: list[str] = []
    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        msg = f"[{_ts()}] Agent1 [{case_id}]: boto3 not installed — cannot fetch from S3."
        logger.error(msg)
        return "", "", [msg]

    tmp_dir = tempfile.mkdtemp(prefix=f"sar_{case_id}_")

    # Use credentials from config if set, otherwise boto3 falls back to
    # environment variables / IAM role automatically
    from config import AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION
    session = boto3.Session(
        aws_access_key_id     = AWS_ACCESS_KEY_ID,
        aws_secret_access_key = AWS_SECRET_ACCESS_KEY,
        region_name           = AWS_REGION,
    )
    s3 = session.client("s3")
    prefix = prefix.rstrip("/")

    for s3_subpath, local_filename in _S3_INPUT_FILES:
        key = f"{prefix}/{s3_subpath}"
        local_path = os.path.join(tmp_dir, local_filename)
        try:
            s3.download_file(bucket, key, local_path)
            logger.info(f"Agent 1 [{case_id}] — downloaded s3://{bucket}/{key}")
        except Exception as e:
            msg = f"[{_ts()}] Agent1 [{case_id}]: Failed to download s3://{bucket}/{key} — {e}"
            logger.error(msg)
            errors.append(msg)

    # If none of the files downloaded, bail out
    downloaded = [fn for _, fn in _S3_INPUT_FILES if os.path.exists(os.path.join(tmp_dir, fn))]
    if not downloaded:
        logger.error(f"Agent 1 [{case_id}]: No files downloaded from S3 — all 4 failed")
        return "", tmp_dir, errors

    return tmp_dir, tmp_dir, errors


def _error_fallback(state: SARAgentState, errors: list[str]) -> SARAgentState:
    """S3 or pipeline failure — mark as not sar_worthy so the pipeline stops cleanly."""
    return {
        **state,
        "sar_worthy":       False,
        "confidence_score": 0.0,
        "typology":         "Unknown",
        "risk_score":       0.0,
        "error_log":        errors,
    }


# ------------------------------------------------------------------ #
# Helper                                                              #
# ------------------------------------------------------------------ #

def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()