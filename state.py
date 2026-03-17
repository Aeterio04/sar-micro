import operator
from typing import Annotated, TypedDict, Literal

class SARState(TypedDict):

    # ── Input identifiers (set once by Agent 1, never overwritten) ─────────
    case_id:              str
    sar_worthy:           bool
    confidence_score:     float
    typology:             str
    risk_score:           float
    customer_risk_level:  Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]  # predefined input
    structured_case:      dict   # keys: customer, accounts, transactions

    # ── Agent 2 — planner ──────────────────────────────────────────────────
    plan:                 dict   # active_modules, priority, requires_enrichment, rationale
    requires_enrichment:  bool

    # ── Agent 3 — typology analysis ────────────────────────────────────────
    triggered_rules:        Annotated[list[dict], operator.add]  # accumulates across revisions
    quantified_indicators:  dict
    cognitive_event_flow:   dict

    # ── Agent 4 — enrichment (optional, skipped if requires_enrichment=False)
    enrichment_data:      dict   # sanctions_hits, adverse_news, regulatory_flags

    # ── Agent 5 — narrative ────────────────────────────────────────────────
    sar_draft:            str
    reasoning_traces:     Annotated[list[dict], operator.add]  # accumulates across revisions

    # ── Agent 6 — compliance judge ─────────────────────────────────────────
    compliance_passed:    bool
    compliance_issues:    list[str]
    quality_score:        float

    # ── Control flow (read by graph edges) ─────────────────────────────────
    revision_count:       int
    error_log:            Annotated[list[str], operator.add]