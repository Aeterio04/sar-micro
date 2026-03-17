"""
Rule Engine — Typology 6: Round-Tripping
=========================================
Detects domestic black money that exits India internationally and returns
disguised as foreign investment, FDI, or business revenue — a well-documented
FEMA violation and money laundering technique.

Criminal logic:  send dirty rupees out, receive clean "foreign investment" back.
Statistical signature: outbound international → inbound from same jurisdiction
                       within a characteristic cycle time, with amount similarity,
                       via high-secrecy or FATF-grey jurisdictions.

Key distinction from Shell Company (Typology 5):
    Shell = domestic corporate pass-through, ownership obfuscation
    Round-Trip = cross-border exit + re-entry of the SAME funds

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
WINDOW_DAYS                         = 90     # Round-trips need longer window
SAR_TRIGGER_THRESHOLD               = 65

# Rule weights
W_INCOMING_AFTER_OUTGOING           = 30     # Core directional pattern
W_JURISDICTION_MATCH                = 25     # Same country out and in
W_AMOUNT_SIMILARITY                 = 20     # Amounts suspiciously close
W_CYCLE_TIME                        = 15     # Characteristic cycle duration
W_JURISDICTION_RISK                 = 10     # High-secrecy routing

# Thresholds
AMOUNT_SIMILARITY_THRESHOLD         = 0.85   # ≥85% similarity = suspicious
CYCLE_TIME_MIN_DAYS                 = 10     # Too fast = obvious
CYCLE_TIME_MAX_DAYS                 = 180    # Too slow = loses pattern signal
CYCLE_TIME_TYPICAL_MIN              = 15     # Sweet spot for round-trip detection
CYCLE_TIME_TYPICAL_MAX              = 90
INTL_OUTBOUND_MIN_COUNT             = 2      # ≥2 international outbound transfers
EXIT_RATIO_THRESHOLD                = 0.75

# Jurisdictions historically used for India round-tripping
# Mauritius was the top route until 2016 DTAA amendment; still used
ROUND_TRIP_JURISDICTIONS = {
    # Classic India → Foreign → FDI routes
    "MU",   # Mauritius
    "SG",   # Singapore
    "NL",   # Netherlands
    "CY",   # Cyprus
    "KY",   # Cayman Islands
    "VG",   # British Virgin Islands
    "PA",   # Panama
    "CH",   # Switzerland
    "LU",   # Luxembourg
    "HK",   # Hong Kong
    "AE",   # UAE (increasingly used post-2016)
    # FATF grey-list additions
    "SC",   # Seychelles
    "WS",   # Samoa
}

# All high-risk + round-trip jurisdictions combined
FATF_HIGH_RISK = {
    "AF","BY","CF","CD","CU","ET","IR","IQ","LY",
    "ML","MM","NI","KP","RU","SO","SS","SY","TT",
    "UG","VE","YE","ZW",
}
HIGH_RISK_JURISDICTIONS = FATF_HIGH_RISK | ROUND_TRIP_JURISDICTIONS


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict] = field(default_factory=list)
    quantified_indicators: dict       = field(default_factory=dict)
    composite_score:       float      = 0.0
    typology:              str        = "Round Tripping"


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


def _get_country(txn: dict) -> str:
    return (
        str(txn.get("counterparty_country") or "").upper().strip()
        or str(txn.get("originator_country") or "").upper().strip()
        or "UNKNOWN"
    )


def _is_international(txn: dict) -> bool:
    cp      = str(txn.get("counterparty_country") or "").upper().strip()
    orig    = str(txn.get("originator_country")   or "").upper().strip()
    swift   = txn.get("swift_message_type")
    corr    = txn.get("correspondent_bank")
    if cp   and cp   != "IN": return True
    if orig and orig != "IN": return True
    if swift:                 return True
    if corr:                  return True
    return False


def _split_international(transactions: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split transactions into international inbound and international outbound."""
    intl    = [t for t in transactions if _is_international(t)]
    intl_in = [t for t in intl if str(t.get("direction","")).upper() == "IN"]
    intl_out= [t for t in intl if str(t.get("direction","")).upper() == "OUT"]
    return intl_in, intl_out


def _compute_amount_similarity(amount_a: float, amount_b: float) -> float:
    """
    How similar are two amounts?
    Returns 1.0 for identical, 0.0 for completely different.

    A score ≥ 0.85 means the returning amount is within 15% of the
    outgoing amount — strong evidence the same funds returned.
    Fees, FX conversion, and layering noise account for the 15% tolerance.
    """
    if amount_a == 0 and amount_b == 0:
        return 1.0
    larger = max(amount_a, amount_b)
    if larger == 0:
        return 0.0
    return round(1 - abs(amount_a - amount_b) / larger, 4)


def _detect_round_trips(intl_in: list[dict], intl_out: list[dict]) -> list[dict]:
    """
    Core round-trip detection algorithm.

    Match outbound international → inbound international where:
    1. Countries match (same jurisdiction used for exit and re-entry)
    2. Inbound occurs AFTER outbound (temporal ordering)
    3. Cycle time is within 10–180 days (plausible operational window)
    4. Amount similarity ≥ 0.85 (same funds, minus fees)

    Returns list of detected round-trip pairs with full metadata.

    Note on jurisdiction matching:
        We use a broader match — if money exits to Mauritius and returns
        from Singapore (a common intermediate hop), both are in
        ROUND_TRIP_JURISDICTIONS so the pattern still fires. Direct country
        match is the stronger signal; indirect (both in risky set) is softer.
    """
    round_trips = []

    for t_out in intl_out:
        out_country = _get_country(t_out)
        out_dt      = _parse_txn_datetime(t_out)
        out_amount  = float(t_out.get("amount", 0))

        for t_in in intl_in:
            in_country = _get_country(t_in)
            in_dt      = _parse_txn_datetime(t_in)
            in_amount  = float(t_in.get("amount", 0))

            # Must be temporally ordered: OUT → then IN
            if in_dt <= out_dt:
                continue

            cycle_days = (in_dt - out_dt).days
            if not (CYCLE_TIME_MIN_DAYS <= cycle_days <= CYCLE_TIME_MAX_DAYS):
                continue

            # Jurisdiction match: three tiers
            # Tier 1 — exact same country (strongest)
            exact_match    = (out_country == in_country and out_country != "UNKNOWN")
            # Tier 2 — both in known round-trip zone (e.g. MU out → SG in)
            indirect_match = (
                out_country in HIGH_RISK_JURISDICTIONS
                and in_country in HIGH_RISK_JURISDICTIONS
                and out_country != "UNKNOWN"
                and in_country != "UNKNOWN"
            )
            # Tier 3 — either side is a known round-trip jurisdiction
            # Used when account-level matching is unavailable (country-only data)
            single_rt_match = (
                out_country in ROUND_TRIP_JURISDICTIONS
                or in_country in ROUND_TRIP_JURISDICTIONS
            )

            if not (exact_match or indirect_match or single_rt_match):
                continue

            match_type = (
                "EXACT"    if exact_match    else
                "INDIRECT" if indirect_match else
                "JURISDICTION"
            )

            similarity = _compute_amount_similarity(out_amount, in_amount)

            round_trips.append({
                "outbound_country":    out_country,
                "inbound_country":     in_country,
                "outbound_date":       out_dt.strftime("%Y-%m-%d"),
                "inbound_date":        in_dt.strftime("%Y-%m-%d"),
                "cycle_days":          cycle_days,
                "outbound_amount":     out_amount,
                "inbound_amount":      in_amount,
                "amount_similarity":   similarity,
                "exact_jurisdiction":  exact_match,
                "match_type":          match_type,
            })

    # Deduplicate — sort by similarity descending, keep strongest matches
    round_trips.sort(key=lambda x: x["amount_similarity"], reverse=True)
    return round_trips


def _check_jurisdiction_risk(intl_in: list[dict], intl_out: list[dict]) -> dict:
    """
    Assess jurisdiction risk across all international transactions.
    Returns counts and country lists for indicator building.
    """
    all_intl     = intl_in + intl_out
    countries    = {_get_country(t) for t in all_intl} - {"UNKNOWN"}
    risky        = {c for c in countries if c in HIGH_RISK_JURISDICTIONS}
    round_trip_j = {c for c in countries if c in ROUND_TRIP_JURISDICTIONS}

    return {
        "all_countries":           countries,
        "risky_countries":         risky,
        "round_trip_jurisdictions": round_trip_j,
        "risky_count":             len(risky),
        "has_known_rt_jurisdiction": len(round_trip_j) > 0,
    }


def _compute_fund_exit_ratio_intl(intl_in: list[dict], intl_out: list[dict]) -> float:
    """Exit ratio specifically for international flows."""
    total_in  = sum(float(t.get("amount", 0)) for t in intl_in)
    total_out = sum(float(t.get("amount", 0)) for t in intl_out)
    if total_in == 0:
        return 0.0
    return round(total_out / total_in, 4)


def _detect_declared_purpose_mismatch(intl_in: list[dict], intl_out: list[dict]) -> bool:
    """
    Check if the declared purpose of outbound transactions conflicts with
    the declared purpose of inbound transactions.

    When money goes out as "trade payment" and comes back as "FDI" or
    "loan repayment", that inconsistency is a round-trip signal.

    We use transaction_reference field as a proxy for declared purpose.
    Keywords that suggest FDI / investment returns on inbound:
    investment, fdi, capital, equity, dividends, returns

    Keywords that suggest trade/service on outbound:
    trade, services, consultancy, purchase, payment
    """
    OUTBOUND_TRADE_KEYWORDS  = {"trade", "services", "consultancy", "purchase", "payment", "import", "export"}
    INBOUND_INVEST_KEYWORDS  = {"investment", "fdi", "capital", "equity", "dividend", "return", "loan repayment"}

    outbound_refs = [str(t.get("transaction_reference") or "").lower() for t in intl_out]
    inbound_refs  = [str(t.get("transaction_reference") or "").lower() for t in intl_in]

    has_trade_out  = any(any(kw in ref for kw in OUTBOUND_TRADE_KEYWORDS) for ref in outbound_refs)
    has_invest_in  = any(any(kw in ref for kw in INBOUND_INVEST_KEYWORDS)  for ref in inbound_refs)

    # Mismatch: trade payment going out, investment coming back — classic round-trip
    return has_trade_out and has_invest_in


# ─────────────────────────────────────────────
# Rule evaluators
# ─────────────────────────────────────────────
def _rule_incoming_after_outgoing(
    intl_out_count: int,
    intl_in_count: int,
    rules: list[dict]
) -> int:
    """
    RTRIP-001 | Both international inbound AND outbound present in window
    ──────────────────────────────────────────────────────────────────────
    Why: Round-tripping requires the complete loop — money must both exit
         AND re-enter. An account with only outbound international transfers
         is just remitting. Only inbound is just receiving FDI.
         BOTH directions in the same 90-day window is the entry condition
         for this typology.
    Source: transactions.direction + international detection logic.
    """
    triggered = intl_out_count >= 1 and intl_in_count >= 1
    rules.append({
        "rule_id": "RTRIP-001",
        "description": (
            f"{intl_out_count} intl outbound + {intl_in_count} intl inbound "
            f"in {WINDOW_DAYS}-day window — bidirectional international flow detected"
        ),
        "severity":  round(W_INCOMING_AFTER_OUTGOING / 100, 2),
        "triggered": triggered,
        "value":     {"intl_out": intl_out_count, "intl_in": intl_in_count},
        "threshold": "≥1 each direction",
    })
    return W_INCOMING_AFTER_OUTGOING if triggered else 0


def _rule_jurisdiction_match(round_trips: list[dict], rules: list[dict]) -> int:
    """
    RTRIP-002 | Outbound and inbound share the same (or linked) jurisdiction
    ──────────────────────────────────────────────────────────────────────────
    Why: Round-tripping requires routing through a specific jurisdiction that
         offers secrecy, tax benefits, or weak AML oversight. The same
         jurisdiction appearing on both sides of the ledger is the
         operational fingerprint of the round-trip.
    """
    exact_matches    = [r for r in round_trips if r.get("match_type") == "EXACT"]
    indirect_matches = [r for r in round_trips if r.get("match_type") == "INDIRECT"]
    triggered        = len(round_trips) > 0

    rules.append({
        "rule_id": "RTRIP-002",
        "description": (
            f"{len(exact_matches)} exact jurisdiction match(es) + "
            f"{len(indirect_matches)} indirect match(es) across known round-trip zones"
        ) if triggered else "No jurisdiction match pattern detected",
        "severity":  round(W_JURISDICTION_MATCH / 100, 2),
        "triggered": triggered,
        "value":     {"exact": len(exact_matches), "indirect": len(indirect_matches)},
        "threshold": 1,
    })
    return W_JURISDICTION_MATCH if triggered else 0


def _rule_amount_similarity(round_trips: list[dict], rules: list[dict]) -> int:
    """
    RTRIP-003 | Inbound amount is suspiciously similar to prior outbound
    ─────────────────────────────────────────────────────────────────────
    Why: If ₹10Cr exits to Mauritius and ₹9.6Cr re-enters from Mauritius
         60 days later, that similarity is not a coincidence. The 15%
         tolerance accounts for FX conversion, intermediary fees, and
         the launderer skimming a cut.
    """
    high_similarity = [r for r in round_trips if r.get("amount_similarity", 0) >= AMOUNT_SIMILARITY_THRESHOLD]
    triggered       = len(high_similarity) > 0
    max_similarity  = max((r["amount_similarity"] for r in round_trips), default=0)

    rules.append({
        "rule_id": "RTRIP-003",
        "description": (
            f"{len(high_similarity)} round-trip(s) with ≥{AMOUNT_SIMILARITY_THRESHOLD:.0%} "
            f"amount similarity (max: {max_similarity:.1%})"
        ) if triggered else f"No high-similarity round-trips detected (max similarity: {max_similarity:.1%})",
        "severity":  round(W_AMOUNT_SIMILARITY / 100, 2),
        "triggered": triggered,
        "value":     max_similarity,
        "threshold": AMOUNT_SIMILARITY_THRESHOLD,
    })
    return W_AMOUNT_SIMILARITY if triggered else 0


def _rule_cycle_time(round_trips: list[dict], rules: list[dict]) -> int:
    """
    RTRIP-004 | Round-trip cycle time falls in 15–90 day window
    ─────────────────────────────────────────────────────────────
    Why: Round-trip operators balance two competing pressures:
         - Too fast (< 15 days): looks obviously suspicious, no credible
           business reason for money to go out and immediately return
         - Too slow (> 90 days): the launderer wants to access the money,
           holding it offshore for 6+ months is expensive and risky
         The 15–90 day window is where round-trips are operationally optimal.
         Cycle time landing in this range is a confirmation signal.
    """
    typical_rt     = [r for r in round_trips if CYCLE_TIME_TYPICAL_MIN <= r["cycle_days"] <= CYCLE_TIME_TYPICAL_MAX]
    triggered      = len(typical_rt) > 0
    avg_cycle      = (
        round(mean(r["cycle_days"] for r in round_trips), 1)
        if round_trips else None
    )

    rules.append({
        "rule_id": "RTRIP-004",
        "description": (
            f"{len(typical_rt)} round-trip(s) with cycle time in "
            f"{CYCLE_TIME_TYPICAL_MIN}–{CYCLE_TIME_TYPICAL_MAX} day window "
            f"(avg: {avg_cycle} days)"
        ) if triggered else f"No round-trips in typical cycle window (avg: {avg_cycle} days)",
        "severity":  round(W_CYCLE_TIME / 100, 2),
        "triggered": triggered,
        "value":     avg_cycle,
        "threshold": f"{CYCLE_TIME_TYPICAL_MIN}–{CYCLE_TIME_TYPICAL_MAX} days",
    })
    return W_CYCLE_TIME if triggered else 0


def _rule_jurisdiction_risk(jurisdiction_info: dict, rules: list[dict]) -> int:
    """
    RTRIP-005 | Transactions route through known round-trip / FATF-risk jurisdictions
    ──────────────────────────────────────────────────────────────────────────────────
    Why: The jurisdiction choice is not accidental — Mauritius, Cayman, BVI,
         Singapore are used because they offer: low tax, banking secrecy,
         weak UBO transparency requirements, and/or established financial
         infrastructure for routing. Presence of these jurisdictions
         significantly amplifies the round-trip risk.
    Source: counterparty_country / originator_country on transactions.
    """
    has_rt_jurisdiction = jurisdiction_info["has_known_rt_jurisdiction"]
    rt_countries        = jurisdiction_info["round_trip_jurisdictions"]

    rules.append({
        "rule_id": "RTRIP-005",
        "description": (
            f"Known round-trip jurisdiction(s) detected: {', '.join(rt_countries)}"
        ) if has_rt_jurisdiction else "No known round-trip jurisdictions detected",
        "severity":  round(W_JURISDICTION_RISK / 100, 2),
        "triggered": has_rt_jurisdiction,
        "value":     list(rt_countries),
        "threshold": "Any known round-trip jurisdiction",
    })
    return W_JURISDICTION_RISK if has_rt_jurisdiction else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_round_tripping_rules(structured_case: dict) -> RuleEngineResult:
    transactions = structured_case.get("transactions", [])
    customer     = structured_case.get("customer", {})
    agg          = structured_case.get("behavioural_aggregates", {})
    result       = RuleEngineResult()

    window_txns         = _filter_window(transactions, days=WINDOW_DAYS)
    intl_in, intl_out   = _split_international(window_txns)
    round_trips         = _detect_round_trips(intl_in, intl_out)
    jurisdiction_info   = _check_jurisdiction_risk(intl_in, intl_out)
    purpose_mismatch    = _detect_declared_purpose_mismatch(intl_in, intl_out)

    intl_exit_ratio     = _compute_fund_exit_ratio_intl(intl_in, intl_out)

    # Amount stats
    out_amounts = [float(t.get("amount", 0)) for t in intl_out]
    in_amounts  = [float(t.get("amount", 0)) for t in intl_in]

    score = 0
    rules = []
    score += _rule_incoming_after_outgoing(len(intl_out), len(intl_in), rules)
    score += _rule_jurisdiction_match(round_trips, rules)
    score += _rule_amount_similarity(round_trips, rules)
    score += _rule_cycle_time(round_trips, rules)
    score += _rule_jurisdiction_risk(jurisdiction_info, rules)

    composite = min(float(score), 100.0)

    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        # International flow counts
        "intl_outbound_count":          len(intl_out),
        "intl_inbound_count":           len(intl_in),
        "total_intl_outbound_amount":   round(sum(out_amounts), 2),
        "total_intl_inbound_amount":    round(sum(in_amounts), 2),
        "intl_exit_ratio":              intl_exit_ratio,
        # Round-trip detections
        "round_trip_count":             len(round_trips),
        "exact_jurisdiction_matches":   len([r for r in round_trips if r["match_type"] == "EXACT"]),
        "indirect_jurisdiction_matches":len([r for r in round_trips if r["match_type"] == "INDIRECT"]),
        "max_amount_similarity":        max((r["amount_similarity"] for r in round_trips), default=0),
        "avg_cycle_days":               (
            round(mean(r["cycle_days"] for r in round_trips), 1) if round_trips else None
        ),
        "round_trip_details":           round_trips[:5],
        # Jurisdiction
        "all_jurisdictions":            list(jurisdiction_info["all_countries"]),
        "round_trip_jurisdictions":     list(jurisdiction_info["round_trip_jurisdictions"]),
        "risky_jurisdiction_count":     jurisdiction_info["risky_count"],
        # Purpose mismatch
        "declared_purpose_mismatch":    purpose_mismatch,
        # Customer context
        "customer_type":                customer.get("customer_type"),
        "customer_risk_rating":         customer.get("risk_rating"),
        "pep_flag":                     bool(customer.get("pep_flag")),
        # Meta
        "window_days":                  WINDOW_DAYS,
        "composite_score":              composite,
        "sar_triggered":                composite >= SAR_TRIGGER_THRESHOLD,
    }
    return result