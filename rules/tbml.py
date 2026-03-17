"""
Rule Engine — Typology 4: Trade-Based Money Laundering (TBML)
=============================================================
Detects illicit funds disguised through international trade transactions —
over/under-invoicing, phantom shipments, or transactions with no valid
trade documentation.

Criminal logic:  make dirty money look like legitimate trade revenue.
Statistical signature: large international transfers to/from businesses,
                       low frequency, missing documentation, high-risk
                       jurisdictions, amounts inconsistent with customer profile.

Input  : structured_case dict
Output : RuleEngineResult
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import mean
from typing import Optional


# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────
WINDOW_DAYS                    = 30
SAR_TRIGGER_THRESHOLD          = 65

# Rule weights
W_INTERNATIONAL_COUNTERPARTY   = 30
W_HIGH_VALUE                   = 25
W_BUSINESS_COUNTERPARTY        = 20
W_LOW_FREQUENCY                = 15
W_MISSING_DOCUMENTATION        = 10

# Thresholds
TBML_HIGH_VALUE_THRESHOLD      = 5_000_000     # ₹50L
LOW_FREQUENCY_MAX_TXNS         = 3

# FATF high-risk + secrecy jurisdictions (ISO 3166-1 alpha-2)
FATF_HIGH_RISK_JURISDICTIONS = {
    "AF","BY","CF","CD","CU","ET","IR","IQ","LY",
    "ML","MM","NI","KP","RU","SO","SS","SY","TT",
    "UG","VE","YE","ZW",
}
SECRECY_JURISDICTIONS = {
    "KY","VG","PA","MU","SC","WS","VU","LI","MC","AD","GG","JE","IM",
}
HIGH_RISK_JURISDICTIONS = FATF_HIGH_RISK_JURISDICTIONS | SECRECY_JURISDICTIONS


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict] = field(default_factory=list)
    quantified_indicators: dict       = field(default_factory=dict)
    composite_score:       float      = 0.0
    typology:              str        = "TBML"


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _parse_txn_datetime(txn: dict) -> datetime:
    date_part = txn.get("txn_date", "")
    time_part = txn.get("txn_time", "00:00:00")
    if isinstance(date_part, datetime):
        return date_part
    if isinstance(date_part, str) and date_part:
        try:
            return datetime.strptime(f"{date_part} {time_part}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                return datetime.strptime(date_part, "%Y-%m-%d")
            except ValueError:
                return datetime.min
    return datetime.min


def _filter_window(transactions: list[dict], days: int) -> list[dict]:
    cutoff = datetime.now() - timedelta(days=days)
    return [t for t in transactions if _parse_txn_datetime(t) >= cutoff]


def _is_international(txn: dict) -> bool:
    """
    True if ANY of these international signals are present:
    - counterparty_country != IN
    - originator_country != IN
    - swift_message_type is populated  (SWIFT = cross-border wire)
    - correspondent_bank is populated  (cross-border routing bank)
    All four fields exist on the transactions table schema.
    """
    cp      = str(txn.get("counterparty_country") or "").upper().strip()
    orig    = str(txn.get("originator_country")   or "").upper().strip()
    swift   = txn.get("swift_message_type")
    corr    = txn.get("correspondent_bank")

    if cp   and cp   != "IN": return True
    if orig and orig != "IN": return True
    if swift:                 return True
    if corr:                  return True
    return False


def _get_country(txn: dict) -> str:
    return (
        str(txn.get("counterparty_country") or "").upper().strip()
        or str(txn.get("originator_country") or "").upper().strip()
        or "UNKNOWN"
    )


def _has_documentation(txn: dict) -> bool:
    """
    A transaction has documentation if transaction_reference is present
    and non-trivial. In real usage you'd also validate LC/SWIFT format.
    """
    ref = str(txn.get("transaction_reference") or "").strip()
    return bool(ref) and ref.upper() not in {"N/A", "NA", "NONE", "NULL", "-"} and len(ref) >= 6


def _compute_amount_anomaly(intl_amounts: list[float], historical_avg: float) -> float:
    """
    How many times larger are current intl transactions vs the customer's
    historical average? Returns a multiplier (e.g. 4.2 = 4.2x larger than avg).
    A multiplier > 3x is anomalous — signals the transaction is outside the
    customer's established business scale.
    """
    if not intl_amounts or historical_avg == 0:
        return 0.0
    return round(mean(intl_amounts) / historical_avg, 2)


def _analyse_international_txns(transactions: list[dict]) -> dict:
    """Single-pass analysis of all international transactions in the window."""
    intl   = [t for t in transactions if _is_international(t)]
    inb    = [t for t in intl if str(t.get("direction","")).upper() == "IN"]
    outb   = [t for t in intl if str(t.get("direction","")).upper() == "OUT"]
    risky  = [t for t in intl if _get_country(t) in HIGH_RISK_JURISDICTIONS]
    no_doc = [t for t in intl if not _has_documentation(t)]
    amounts = [float(t.get("amount", 0)) for t in intl]

    return {
        "intl_txns":          intl,
        "intl_count":         len(intl),
        "intl_in_count":      len(inb),
        "intl_out_count":     len(outb),
        "risky_count":        len(risky),
        "risky_countries":    {_get_country(t) for t in risky} - {"UNKNOWN"},
        "all_countries":      {_get_country(t) for t in intl} - {"UNKNOWN"},
        "no_doc_count":       len(no_doc),
        "total_intl_amount":  round(sum(amounts), 2),
        "max_intl_amount":    round(max(amounts, default=0), 2),
        "intl_amounts":       amounts,
    }


# ─────────────────────────────────────────────
# Rule evaluators
# ─────────────────────────────────────────────
def _rule_international_counterparty(intl_count: int, rules: list[dict]) -> int:
    """
    TBML-001 | International counterparty detected
    ────────────────────────────────────────────────
    Why: TBML requires a cross-border component — the trade wrapper only works
         internationally. This is the prerequisite gate. If no international
         signal, TBML score drops sharply.
    """
    triggered = intl_count >= 1
    rules.append({
        "rule_id": "TBML-001",
        "description": f"{intl_count} international transaction(s) in {WINDOW_DAYS}-day window",
        "severity": round(W_INTERNATIONAL_COUNTERPARTY / 100, 2),
        "triggered": triggered, "value": intl_count, "threshold": 1,
    })
    return W_INTERNATIONAL_COUNTERPARTY if triggered else 0


def _rule_high_value(max_amount: float, rules: list[dict]) -> int:
    """
    TBML-002 | Transaction value exceeds ₹50L
    ──────────────────────────────────────────
    Why: TBML is value-efficient — launderers prefer fewer, larger transactions.
         A single ₹50L+ wire to a foreign business with no documentation is a
         primary TBML indicator. Uses transactions.is_high_value + amount.
    """
    triggered = max_amount > TBML_HIGH_VALUE_THRESHOLD
    rules.append({
        "rule_id": "TBML-002",
        "description": (
            f"Max intl txn ₹{max_amount:,.0f} "
            f"(threshold: > ₹{TBML_HIGH_VALUE_THRESHOLD:,.0f})"
        ),
        "severity": round(W_HIGH_VALUE / 100, 2),
        "triggered": triggered, "value": max_amount, "threshold": TBML_HIGH_VALUE_THRESHOLD,
    })
    return W_HIGH_VALUE if triggered else 0


def _rule_business_counterparty(customer: dict, rules: list[dict]) -> int:
    """
    TBML-003 | Corporate customer involved in B2B trade
    ─────────────────────────────────────────────────────
    Why: TBML needs a business front — invoices must be between companies.
         Corporate accounts doing high-value international transfers with
         missing documentation are the primary TBML vehicle.
         Source: customers.customer_type
    """
    ctype     = str(customer.get("customer_type") or "").upper()
    triggered = ctype in {"CORPORATE", "BUSINESS", "COMPANY", "SME"}
    rules.append({
        "rule_id": "TBML-003",
        "description": (
            f"Customer type '{customer.get('customer_type')}' — "
            f"{'B2B corporate entity' if triggered else 'individual (lower TBML risk)'}"
        ),
        "severity": round(W_BUSINESS_COUNTERPARTY / 100, 2),
        "triggered": triggered,
        "value": customer.get("customer_type"), "threshold": "CORPORATE/BUSINESS",
    })
    return W_BUSINESS_COUNTERPARTY if triggered else 0


def _rule_low_frequency_high_value(intl_count: int, total_amount: float, rules: list[dict]) -> int:
    """
    TBML-004 | Low transaction count, very high total value
    ─────────────────────────────────────────────────────────
    Why: This is the TBML efficiency fingerprint. Launderers don't want many
         transactions. 1–3 transfers moving ₹50L+ is far less detectable than
         hundreds of small ones. Low count + high value per txn = TBML pattern.
    """
    avg_per_txn = total_amount / intl_count if intl_count > 0 else 0
    triggered   = intl_count <= LOW_FREQUENCY_MAX_TXNS and total_amount > TBML_HIGH_VALUE_THRESHOLD
    rules.append({
        "rule_id": "TBML-004",
        "description": (
            f"{intl_count} intl txn(s) totalling ₹{total_amount:,.0f} "
            f"(avg ₹{avg_per_txn:,.0f}/txn)"
        ),
        "severity": round(W_LOW_FREQUENCY / 100, 2),
        "triggered": triggered,
        "value": {"count": intl_count, "total": total_amount},
        "threshold": f"≤{LOW_FREQUENCY_MAX_TXNS} txns AND > ₹{TBML_HIGH_VALUE_THRESHOLD:,.0f}",
    })
    return W_LOW_FREQUENCY if triggered else 0


def _rule_missing_documentation(no_doc_count: int, intl_count: int, rules: list[dict]) -> int:
    """
    TBML-005 | International transactions lack trade document reference
    ────────────────────────────────────────────────────────────────────
    Why: Every legitimate international trade transaction must reference
         an invoice, LC (Letter of Credit), or SWIFT message traceable to
         real goods/services. Missing documentation is direct evidence of
         phantom shipments — the most legally significant TBML indicator.
         Source: transactions.transaction_reference (NULL/empty = missing)
    """
    ratio     = round(no_doc_count / intl_count, 4) if intl_count > 0 else 0.0
    triggered = no_doc_count >= 1
    rules.append({
        "rule_id": "TBML-005",
        "description": (
            f"{no_doc_count}/{intl_count} intl txns missing documentation "
            f"({ratio:.0%} undocumented)"
        ),
        "severity": round(W_MISSING_DOCUMENTATION / 100, 2),
        "triggered": triggered, "value": no_doc_count, "threshold": 0,
    })
    return W_MISSING_DOCUMENTATION if triggered else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_tbml_rules(structured_case: dict) -> RuleEngineResult:
    transactions = structured_case.get("transactions", [])
    customer     = structured_case.get("customer", {})
    agg          = structured_case.get("behavioural_aggregates", {})
    result       = RuleEngineResult()

    window_txns  = _filter_window(transactions, days=WINDOW_DAYS)
    summary      = _analyse_international_txns(window_txns)

    historical_avg  = float(agg.get("avg_txn_amount") or 0)
    amount_anomaly  = _compute_amount_anomaly(summary["intl_amounts"], historical_avg)

    score = 0
    rules = []
    score += _rule_international_counterparty(summary["intl_count"], rules)
    score += _rule_high_value(summary["max_intl_amount"], rules)
    score += _rule_business_counterparty(customer, rules)
    score += _rule_low_frequency_high_value(summary["intl_count"], summary["total_intl_amount"], rules)
    score += _rule_missing_documentation(summary["no_doc_count"], summary["intl_count"], rules)

    composite = min(float(score), 100.0)

    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        "total_txn_count":              len(window_txns),
        "intl_txn_count":               summary["intl_count"],
        "intl_inbound_count":           summary["intl_in_count"],
        "intl_outbound_count":          summary["intl_out_count"],
        "total_intl_amount":            summary["total_intl_amount"],
        "max_intl_txn_amount":          summary["max_intl_amount"],
        "avg_intl_txn_amount":          round(mean(summary["intl_amounts"]), 2) if summary["intl_amounts"] else 0,
        "amount_anomaly_multiplier":    amount_anomaly,
        "distinct_countries":           list(summary["all_countries"]),
        "country_count":                len(summary["all_countries"]),
        "high_risk_jurisdiction_count": summary["risky_count"],
        "high_risk_countries":          list(summary["risky_countries"]),
        "undocumented_txn_count":       summary["no_doc_count"],
        "documentation_gap_ratio":      (
            round(summary["no_doc_count"] / summary["intl_count"], 4)
            if summary["intl_count"] > 0 else 0
        ),
        "customer_type":                customer.get("customer_type"),
        "customer_risk_rating":         customer.get("risk_rating"),
        "window_days":                  WINDOW_DAYS,
        "composite_score":              composite,
        "sar_triggered":                composite >= SAR_TRIGGER_THRESHOLD,
    }
    return result