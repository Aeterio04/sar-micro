"""
state.py — SARAgentState
========================
Single source of truth for the entire LangGraph pipeline.

TWO-CALL WORKFLOW
-----------------
Call 1  →  backend sends: case_id, s3_bucket, s3_prefix
           Agent 1 runs: S3 fetch → ML pipeline → classification
           Returns:      sar_worthy, confidence_score, typology, risk_score
           Pipeline PAUSES. Backend writes ingested data to RDS.

Call 2  →  backend sends: case_id + structured_case (populated from RDS)
           Agents 2–6 run: planning → evidence → enrichment → narrative → compliance

S3 INTERACTION
--------------
Agent 1 is the ONLY agent that touches S3.
It fetches all 4 input files from one container (s3_bucket + s3_prefix):
  - account_transactions.csv
  - transaction_alerts.csv
  - customer_kyc.json
  - case_management.json
transactions_csv is a LOCAL FALLBACK for dev/testing when s3_bucket is absent.

FREEZE THIS FILE after agreeing with teammates.
A field-name change here breaks every agent that imports it.

Fields marked Annotated[list, operator.add] ACCUMULATE across revision
loops instead of overwriting — intentional for audit trail.
"""

import operator
from typing import Annotated, Any
from typing_extensions import TypedDict


class SARAgentState(TypedDict):
    # ------------------------------------------------------------------ #
    # CALL 1 INPUTS — provided by backend on first invocation             #
    # ------------------------------------------------------------------ #

    case_id: str
    """Unique case identifier (e.g. 'CASE-2026-007').
    Primary key for every RDS write and every audit log entry."""

    s3_bucket: str
    """S3 bucket name containing the 4 input files.
    Agent 1 fetches all files from s3://s3_bucket/s3_prefix/.
    Leave empty string '' when using transactions_csv fallback."""

    s3_prefix: str
    """S3 key prefix (folder path) inside the bucket.
    e.g. 'cases/CASE-2026-007/inputs'
    Agent 1 appends the filename to this prefix to build each object key."""

    transactions_csv: str
    """Absolute local path to transactions CSV.
    DEV/TESTING FALLBACK ONLY — used when s3_bucket is absent.
    In production this field is ignored."""

    # ------------------------------------------------------------------ #
    # CALL 1 OUTPUTS — written by Agent 1, never overwritten              #
    # ------------------------------------------------------------------ #

    sar_worthy: bool
    """ML classifier output. False → pipeline exits after Agent 1.
    The graph's first conditional edge checks this — it's the cost gate."""

    confidence_score: float
    """Classifier probability that the case is SAR-worthy (0.0–1.0).
    Agent 2 reads this to set case priority."""

    typology: str
    """Primary fraud typology from classifier.
    One of: 'Structuring', 'Rapid Movement of Funds', 'Funnel Account',
    'TBML', 'Shell Company', 'Round Tripping'.
    Every downstream agent branches on this."""

    risk_score: float
    """Composite risk score from feature engineering (0.0–1.0).
    Distinct from confidence_score — confidence is classifier certainty,
    risk_score is how dangerous the case looks from transaction features."""

    # ------------------------------------------------------------------ #
    # CALL 2 INPUT — populated by backend from RDS before second call     #
    # ------------------------------------------------------------------ #

    structured_case: dict[str, Any]
    """Cleaned, structured case data sent by backend on Call 2.
    Four keys:

      customer: dict — KYC record. Key fields:
        risk_rating        : str  — 'LOW' | 'MEDIUM' | 'HIGH'  (NOT a float)
        customer_type      : str  — 'individual' | 'corporate'
        nationality        : str  — ISO-2 country code
        pep_flag           : bool
        previous_sar_count : int

      accounts: list[dict] — accounts involved in the case. Key fields per account:
        account_id         : str
        account_type       : str  — 'savings' | 'current' | 'wallet'
        account_age_days   : int
        international_txn  : bool

      transactions: list[dict] — transaction records. Key fields per transaction:
        txn_id              : str
        txn_date            : str  — ISO-8601 datetime string (empty string if not available)
        txn_type            : str  — 'CREDIT' | 'DEBIT' | 'WIRE_OUT' | 'WIRE_IN' | 'INTERNAL_TRANSFER'
        amount              : float
        currency            : str  — ISO-4217 code e.g. 'INR', 'USD'
        channel             : str  — 'NEFT' | 'RTGS' | 'IMPS' | 'CASH' | 'SWIFT' | 'BRANCH'
        counterparty_name   : str
        counterparty_account: str
        counterparty_country: str  — ISO-2 country code
        is_high_value       : bool
        velocity_score      : float  — 0.0–1.0

      banks: list[dict] — banks involved in the case. Key fields per bank:
        bank_name  : str
        country    : str  — ISO-2 country code
        swift_code : str

    NOTE on txn_type: Agent 3's rule engine checks for 'WIRE_OUT', 'WIRE_IN',
    'INTERNAL_TRANSFER', and 'CREDIT'. Ensure the backend maps RDS txn_type
    values to these exact strings before populating this field.

    NOTE on channel: Agent 3 checks for 'SWIFT', 'RTGS', and 'BRANCH'.
    All six channel values above are valid — do not truncate to NEFT/RTGS/IMPS only.

    Agent 3 reads transactions directly from this dict.
    Keep flat — plain dicts from RDS tables, no nested objects."""

    # ------------------------------------------------------------------ #
    # AGENT 2 — planner outputs                                           #
    # ------------------------------------------------------------------ #

    plan: dict[str, Any]
    """Routing decision. Contains:
      - active_modules:       list of analysis module names
      - priority:             'HIGH' | 'MEDIUM' | 'LOW'
      - requires_enrichment:  bool
      - rationale:            one-sentence explanation"""

    requires_enrichment: bool
    """Pulled out of plan as a top-level field so LangGraph's conditional
    edge function can read a single value cleanly."""

    # ------------------------------------------------------------------ #
    # AGENT 3 — typology evidence extractor outputs                       #
    # ------------------------------------------------------------------ #

    triggered_rules: Annotated[list[dict], operator.add]
    """Rules that fired. Each entry:
      rule_id     : str   — e.g. 'R-STR-01'
      rule_name   : str   — e.g. 'THRESHOLD_STRUCTURING'
      severity    : str   — 'HIGH' | 'MEDIUM'
      triggered   : bool  — always True (only fired rules are appended)
      description : str   — human-readable description with amounts/countries
    ACCUMULATES across revision loops (operator.add) — full audit record."""

    quantified_indicators: dict[str, Any]
    """Computed stats from the rule engine. Key fields:
      transaction_count, total_amount, avg_txn_amount, std_txn_amount,
      max_txn_amount, min_txn_amount, case_cv, avg_velocity_score,
      flagged_txn_count, flagged_amount, pct_flagged,
      has_fatf_exposure, has_regulatory_breach, primary_typology,
      unique_rules_triggered.
    Pure Python calculations, no LLM. Agent 5 injects these into narrative."""

    cognitive_event_flow: dict[str, Any]
    """LLM-generated mental model of the fraud. Keys:
      event_sequence    : list[dict] — chronological steps with date, description, amount
      fund_flow_summary : str        — 2-4 sentence narrative of fund movement
      key_anomalies     : list[str]  — fact-anchored anomaly statements
      analyst_hypothesis: str        — analyst's probable explanation paragraph
      risk_summary      : dict       — primary_concern, supporting_evidence, confidence"""

    # ------------------------------------------------------------------ #
    # AGENT 4 — enrichment outputs                                        #
    # ------------------------------------------------------------------ #

    enrichment_data: dict[str, Any]
    """External intelligence via MCP:
      - sanctions_hits:    list
      - adverse_news:      list
      - regulatory_flags:  list
    Empty dict if requires_enrichment was False — Agent 5 handles gracefully."""

    # ------------------------------------------------------------------ #
    # AGENT 5 — narrative outputs                                         #
    # ------------------------------------------------------------------ #

    analyst_prompt: str
    """Optional guidance from the analyst sent via the /analyse API call.
    Injected into the Agent 5 context tree as 'analyst_instructions' so the
    LLM can incorporate specific focus areas or observations from the analyst."""

    sar_draft: str
    """SAR output from Agent 5. JSON string of sar_sections dict.
    Parse with json.loads(sar_draft) to get the structured sections:
      section1_subject_details      : dict
      section2_narrative            : str (plain prose narrative)
      section3_transaction_summary  : list of transaction dicts
      section4_key_indicators       : dict
      section5_analyst_declaration  : dict
    OVERWRITTEN on each revision loop — always the latest version.
    Agent 7 persists the final value to SAR_narrative_versions in RDS."""

    sar_context_tree: dict[str, Any]
    """The full context tree built by Agent 5 before the LLM call.
    Contains all 10 sections passed to the LLM:
      case, subject, triggered_rules, quantified_indicators,
      cognitive_event_flow, enrichment, rag_typology_reference,
      rag_guidelines, rag_sar_examples, revision (if applicable).
    Agent 6 reads this to cross-check narrative claims against source data."""

    reasoning_traces: Annotated[list[dict], operator.add]
    """Per-claim audit trail linking each SAR statement to a rule_id and
    source data point. ACCUMULATES across revision loops — complete record."""

    # ------------------------------------------------------------------ #
    # AGENT 6 — compliance judge outputs                                  #
    # ------------------------------------------------------------------ #

    compliance_passed: bool
    """Binary pass/fail from the judge.
    True  → route to Agent 7 (output).
    False + revision_count < 3 → route back to Agent 5.
    False + revision_count == 3 → route to Agent 7 with a flag anyway."""

    compliance_issues: list[str]
    """Specific deficiencies from the judge, e.g. 'Missing WHO element',
    'Speculative language detected'. Injected into Agent 5's prompt on
    revision so the LLM knows exactly what to fix."""

    quality_score: float
    """0.0–1.0 score from the judge. Stored for the KPI dashboard.
    PRD target: >90% of drafts pass on first compliance check."""

    # ------------------------------------------------------------------ #
    # CONTROL FLOW — read by graph edges, not agents                      #
    # ------------------------------------------------------------------ #

    revision_count: int
    """Incremented by Agent 6 each time it sends the draft back.
    Conditional edge checks revision_count < 3 — max 3 iterations per PRD.
    Guards against infinite loops."""

    error_log: Annotated[list[str], operator.add]
    """Timestamped error strings from any node that catches an exception.
    ACCUMULATES. Agent 7 writes this to audit_logs in RDS.
    Pipeline continues on recoverable errors — errors are logged, not raised."""
