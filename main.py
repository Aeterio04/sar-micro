"""
main.py — SAR Generator FastAPI Microservice
=============================================
Two-call workflow:

  POST /ingest      — Call 1: receive S3 location, run Agent 1 (ingestion +
                      ML classification), return SAR worthiness + typology.

  POST /analyse     — Call 2: receive case_id + structured_case from backend
                      (populated from RDS), run Agents 2-6, return full SAR output.

  GET  /health      — liveness check

Run:
    uvicorn main:app --reload --port 8080
"""

import json
import logging
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")

app = FastAPI(
    title="SAR Generator",
    description="Agentic SAR generation pipeline — two-call workflow",
    version="1.0.0",
)


# ── In-memory state store ─────────────────────────────────────────────────────
# Holds pipeline state between Call 1 and Call 2.
# In production replace with Redis or a DB-backed session store.
_state_store: dict[str, dict] = {}


# ── Request / Response models ─────────────────────────────────────────────────

class IngestRequest(BaseModel):
    case_id:   str = Field(..., description="Unique case identifier e.g. CASE-2026-007")
    s3_bucket: str = Field(..., description="Main S3 bucket name")
    # s3_prefix is derived from case_id — the sub-folder inside the bucket is the case_id itself

class IngestResponse(BaseModel):
    case_id:          str
    sar_worthy:       bool
    confidence_score: float
    typology:         str
    risk_score:       float
    errors:           list[str]


class CustomerKYC(BaseModel):
    # Accepts both camelCase (from backend) and snake_case
    riskRating:        str   = Field(..., alias="riskRating",        description="LOW | MEDIUM | HIGH")
    customerType:      str   = Field(..., alias="customerType",      description="individual | corporate")
    nationality:       str   = Field(..., description="ISO-2 country code")
    pepFlag:           bool  = Field(..., alias="pepFlag")
    previousSarCount:  int   = Field(0,   alias="previousSarCount")

    model_config = {"populate_by_name": True}

    def to_state(self) -> dict:
        return {
            "risk_rating":        self.riskRating,
            "customer_type":      self.customerType,
            "nationality":        self.nationality,
            "pep_flag":           self.pepFlag,
            "previous_sar_count": self.previousSarCount,
        }

class AccountRecord(BaseModel):
    accountId:        str  = Field(..., alias="accountId")
    accountType:      str  = Field(..., alias="accountType",  description="savings | current | wallet")
    accountAgeDays:   int  = Field(..., alias="accountAgeDays")
    internationalTxn: bool = Field(False, alias="internationalTxn")

    model_config = {"populate_by_name": True}

    def to_state(self) -> dict:
        return {
            "account_id":        self.accountId,
            "account_type":      self.accountType,
            "account_age_days":  self.accountAgeDays,
            "international_txn": self.internationalTxn,
        }

class TransactionRecord(BaseModel):
    txnId:               str   = Field(..., alias="txnId")
    txnDate:             str   = Field("", alias="txnDate",  description="ISO-8601 datetime string")
    txnType:             str   = Field(..., alias="txnType",  description="CREDIT | DEBIT | WIRE_OUT | WIRE_IN | INTERNAL_TRANSFER")
    amount:              float
    currency:            str   = Field(..., description="ISO-4217 e.g. INR, USD")
    channel:             str   = Field(..., description="NEFT | RTGS | IMPS | CASH | SWIFT | BRANCH")
    counterpartyName:    str   = Field(..., alias="counterpartyName")
    counterpartyAccount: str   = Field(..., alias="counterpartyAccount")
    counterpartyCountry: str   = Field(..., alias="counterpartyCountry", description="ISO-2 country code")
    isHighValue:         bool  = Field(False, alias="isHighValue")
    velocityScore:       float = Field(0.0,   alias="velocityScore", ge=0.0, le=1.0)

    model_config = {"populate_by_name": True}

    def to_state(self) -> dict:
        return {
            "txn_id":               self.txnId,
            "txn_date":             self.txnDate,
            "txn_type":             self.txnType,
            "amount":               self.amount,
            "currency":             self.currency,
            "channel":              self.channel,
            "counterparty_name":    self.counterpartyName,
            "counterparty_account": self.counterpartyAccount,
            "counterparty_country": self.counterpartyCountry,
            "is_high_value":        self.isHighValue,
            "velocity_score":       self.velocityScore,
        }

class BankRecord(BaseModel):
    bankName:  str = Field(..., alias="bankName")
    country:   str
    swiftCode: str = Field("", alias="swiftCode")

    model_config = {"populate_by_name": True}

    def to_state(self) -> dict:
        return {
            "bank_name":  self.bankName,
            "country":    self.country,
            "swift_code": self.swiftCode,
        }

class StructuredCase(BaseModel):
    customer:     CustomerKYC
    accounts:     list[AccountRecord]
    transactions: list[TransactionRecord]
    banks:        list[BankRecord] = []

    def to_state(self) -> dict:
        """Convert camelCase backend payload to snake_case state contract."""
        return {
            "customer":     self.customer.to_state(),
            "accounts":     [a.to_state() for a in self.accounts],
            "transactions": [t.to_state() for t in self.transactions],
            "banks":        [b.to_state() for b in self.banks],
        }

class AnalyseRequest(BaseModel):
    case_id:         str            = Field(..., description="Must match the case_id from Call 1")
    structured_case: StructuredCase
    analyst_prompt:  str            = Field("", description="Optional analyst guidance to include in the SAR narrative context")

class AnalyseResponse(BaseModel):
    case_id:           str
    compliance_passed: bool
    quality_score:     float
    typology:          str
    sar_sections:      dict[str, Any]
    reasoning_traces:  list[dict]
    cognitive_event_flow: dict[str, Any]
    errors:            list[str]
    token_usage:       dict[str, int] = Field(
        default_factory=dict,
        description="Total LLM token usage for this request: prompt_tokens, completion_tokens, total_tokens"
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}


# ── Test-only endpoint — seed state without running Agent 1 ──────────────────

class SeedRequest(BaseModel):
    case_id:          str
    sar_worthy:       bool  = True
    confidence_score: float = 0.5
    typology:         str   = "Unknown"
    risk_score:       float = 0.5

@app.post("/test/seed", include_in_schema=False)
def test_seed(req: SeedRequest):
    """
    TEST ONLY — injects pre-classified state directly into the state store,
    bypassing Agent 1 and S3. Used by test_microservice.py when S3 is unavailable.
    Remove or gate behind an env flag before production deployment.
    """
    _state_store[req.case_id] = {
        "case_id":               req.case_id,
        "s3_bucket":             "",
        "s3_prefix":             "",
        "transactions_csv":      "",
        "sar_worthy":            req.sar_worthy,
        "confidence_score":      req.confidence_score,
        "typology":              req.typology,
        "risk_score":            req.risk_score,
        "structured_case":       {},
        "plan":                  {},
        "requires_enrichment":   False,
        "triggered_rules":       [],
        "quantified_indicators": {},
        "cognitive_event_flow":  {},
        "enrichment_data":       {},
        "sar_draft":             "",
        "sar_context_tree":      {},
        "analyst_prompt":        "",
        "reasoning_traces":      [],
        "compliance_passed":     False,
        "compliance_issues":     [],
        "quality_score":         0.0,
        "revision_count":        0,
        "error_log":             [],
    }
    return {"seeded": req.case_id, "sar_worthy": req.sar_worthy, "typology": req.typology}


@app.post("/ingest", response_model=IngestResponse)
def ingest(req: IngestRequest):
    """
    Call 1 — Ingestion and ML classification.

    Fetches the 4 input files from S3 (account_transactions.csv,
    transaction_alerts.csv, customer_kyc.json, case_management.json),
    runs the ML pipeline via Agent 1, and returns the classification result.

    The pipeline state is stored server-side keyed by case_id.
    The backend should call /analyse once it has populated RDS.
    """
    from testing.nodes import node_agent1, route_after_agent1

    logger.info(f"Call 1 — ingestion for case {req.case_id}")
    logger.info(f"  s3_bucket : {req.s3_bucket!r}")
    logger.info(f"  s3_prefix : {req.case_id!r}  (derived from case_id)")

    # Build initial state — s3_prefix is the case_id (sub-folder inside the bucket)
    initial_state: dict = {
        "case_id":         req.case_id,
        "s3_bucket":       req.s3_bucket,
        "s3_prefix":       req.case_id,   # sub-folder name = case_id
        "transactions_csv": "",
        # Downstream fields initialised to zero-values
        "sar_worthy":            None,
        "confidence_score":      0.0,
        "typology":              "",
        "risk_score":            0.0,
        "structured_case":       {},
        "plan":                  {},
        "requires_enrichment":   False,
        "triggered_rules":       [],
        "quantified_indicators": {},
        "cognitive_event_flow":  {},
        "enrichment_data":       {},
        "sar_draft":             "",
        "sar_context_tree":      {},
        "reasoning_traces":      [],
        "compliance_passed":     False,
        "compliance_issues":     [],
        "quality_score":         0.0,
        "revision_count":        0,
        "error_log":             [],
    }

    try:
        result = node_agent1(initial_state)
    except Exception as e:
        logger.error(f"Agent 1 failed for {req.case_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Agent 1 error: {e}")

    # Persist state for Call 2
    _state_store[req.case_id] = result

    response = IngestResponse(
        case_id          = req.case_id,
        sar_worthy       = bool(result.get("sar_worthy", False)),
        confidence_score = float(result.get("confidence_score", 0.0)),
        typology         = str(result.get("typology", "")),
        risk_score       = float(result.get("risk_score", 0.0)),
        errors           = result.get("error_log", []),
    )

    # If Agent 1 failed entirely (S3 errors, no files downloaded), surface as 500
    if not response.sar_worthy and response.errors:
        logger.error(f"Call 1 failed for {req.case_id}: {response.errors}")
        raise HTTPException(status_code=500, detail={
            "message": "Ingestion failed — could not fetch input files",
            "errors":  response.errors,
        })

    logger.info(f"Call 1 result: {response.model_dump_json(indent=2)}")
    return response


@app.post("/analyse", response_model=AnalyseResponse)
def analyse(req: AnalyseRequest):
    """
    Call 2 — Full SAR generation pipeline (Agents 2-6).

    Receives the structured_case populated by the backend from RDS,
    merges it into the state from Call 1, and runs the full pipeline.

    Returns the final SAR sections, reasoning traces, cognitive event flow,
    and compliance result.
    """
    from testing.pipeline import build_graph
    from langchain_core.callbacks import BaseCallbackHandler

    logger.info(f"Call 2 — analysis for case {req.case_id}")

    # ── Token usage tracker ───────────────────────────────────────────────────
    class TokenTracker(BaseCallbackHandler):
        def __init__(self):
            self.prompt_tokens     = 0
            self.completion_tokens = 0
            self.total_tokens      = 0

        def on_llm_end(self, response, **kwargs):
            try:
                usage = response.llm_output.get("token_usage", {})
                self.prompt_tokens     += int(usage.get("prompt_tokens", 0))
                self.completion_tokens += int(usage.get("completion_tokens", 0))
                self.total_tokens      += int(usage.get("total_tokens", 0))
            except Exception:
                pass

    tracker = TokenTracker()

    # Retrieve state from Call 1
    state = _state_store.get(req.case_id)
    if not state:
        raise HTTPException(
            status_code=404,
            detail=f"No ingestion state found for case_id '{req.case_id}'. Run /ingest first."
        )

    if not state.get("sar_worthy"):
        # Non-SAR case — return immediately, no pipeline needed
        return AnalyseResponse(
            case_id              = req.case_id,
            compliance_passed    = False,
            quality_score        = 0.0,
            typology             = state.get("typology", ""),
            sar_sections         = {},
            reasoning_traces     = [],
            cognitive_event_flow = {},
            errors               = ["Case flagged as non-SAR by Agent 1. No narrative generated."],
        )

    # Merge structured_case from backend into state — convert camelCase to snake_case
    state["structured_case"] = req.structured_case.to_state()

    # Inject analyst prompt if provided
    if req.analyst_prompt:
        state["analyst_prompt"] = req.analyst_prompt.strip()
        logger.info(f"Analyst prompt received ({len(req.analyst_prompt)} chars)")

    try:
        graph  = build_graph()
        result = graph.invoke(state, config={"callbacks": [tracker]})
    except Exception as e:
        logger.error(f"Pipeline failed for {req.case_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Pipeline error: {e}")

    # Clean up state store after successful completion
    _state_store.pop(req.case_id, None)

    # Parse sar_draft back to dict for the response.
    # sar_draft is one of:
    #   a) JSON string of sar_sections dict (happy path)
    #   b) raw LLM output string (parse failed in agent5)
    #   c) cleaned text with no sar_sections key
    sar_sections: dict = {}
    sar_draft = result.get("sar_draft", "")
    if sar_draft:
        try:
            parsed = json.loads(sar_draft)
            # If the parsed result is a dict with sar_sections inside (shouldn't happen
            # but defensive), unwrap it
            if isinstance(parsed, dict) and "sar_sections" in parsed:
                sar_sections = parsed["sar_sections"]
            elif isinstance(parsed, dict):
                sar_sections = parsed
            else:
                sar_sections = {"raw": sar_draft}
        except (json.JSONDecodeError, TypeError):
            # Raw LLM output — store as-is so backend can see what came back
            sar_sections = {"raw": sar_draft}
    
    
    token_usage = {
        "prompt_tokens":     tracker.prompt_tokens,
        "completion_tokens": tracker.completion_tokens,
        "total_tokens":      tracker.total_tokens,
    }
    logger.info(f"Call 2 token usage: {token_usage}")

    response = AnalyseResponse(
        case_id              = req.case_id,
        compliance_passed    = bool(result.get("compliance_passed", False)),
        quality_score        = float(result.get("quality_score", 0.0)),
        typology             = str(result.get("typology", "")),
        sar_sections         = sar_sections,
        reasoning_traces     = result.get("reasoning_traces", []),
        cognitive_event_flow = result.get("cognitive_event_flow", {}),
        errors               = result.get("error_log", []),
        token_usage          = token_usage,
    )

    logger.info(f"Call 2 result: {response}")
    return response
