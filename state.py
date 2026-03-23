

"""
state.py — SARAgentState
========================
The single source of truth for the entire LangGraph pipeline.

FREEZE THIS FILE after agreeing with teammates.
A field-name change here breaks every agent that imports it.

Fields are grouped by which agent writes them.
Fields marked with Annotated[list, operator.add] ACCUMULATE across
revision loops instead of overwriting — intentional for audit trail.
"""

import operator
from typing import Annotated, Any
from typing_extensions import TypedDict


class SARAgentState(TypedDict):
    # ------------------------------------------------------------------ #
    # INPUT IDENTIFIERS — written by Agent 1, never overwritten           #
    # ------------------------------------------------------------------ #

    case_id: str
    """Unique case identifier (e.g. 'CASE-2026-007').
    Primary key for every RDS write and every audit log entry."""

    sar_worthy: bool
    """ML classifier output. False → pipeline exits after Agent 1.
    The graph's first conditional edge checks this — it's the cost gate."""

    confidence_score: float
    """Classifier probability that the case is SAR-worthy (0.0–1.0).
    Agent 2 reads this to set case priority."""

    typology: str
    """Primary fraud typology from classifier.
    e.g. 'Structuring', 'Rapid Movement of Funds', 'Funnel Account', 
    'TBML', 'Shell Company', 'Round Tripping'.
    Every downstream agent branches on this."""

    risk_score: float
    """Composite risk score from feature engineering (0.0–1.0).
    Distinct from confidence_score — confidence is classifier certainty,
    risk_score is how dangerous the case looks from transaction features."""

    structured_case: dict[str, Any]
    """Cleaned, structured case data. Three keys:
      - customer:     KYC dict
      - accounts:     list of account dicts
      - transactions: list of transaction dicts
    Every agent reads from this. Keep flat — plain dicts from RDS tables."""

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
    # AGENT 3 — typology analysis outputs                                 #
    # ------------------------------------------------------------------ #

    triggered_rules: Annotated[list[dict], operator.add]
    """Rules that fired. Each dict has rule_id, description, severity, triggered.
    ACCUMULATES across revision loops (operator.add) — full audit record."""

    quantified_indicators: dict[str, Any]
    """Computed stats from the rule engine: transaction_count,
    avg_deposit_amount, fund_exit_ratio, days_to_exit, etc.
    Pure Python calculations, no LLM. Agent 5 injects these into narrative."""

    cognitive_event_flow: dict[str, Any]
    """LLM-generated mental model of the fraud — chronological event sequence,
    fund flow narrative, and key anomaly callouts."""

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

    sar_draft: str
    """Full SAR narrative text. OVERWRITTEN on each revision loop —
    you always want the latest version, not an accumulation.
    Agent 7 persists the final value to SAR_narrative_versions in RDS."""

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