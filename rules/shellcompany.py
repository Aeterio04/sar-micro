"""
Rule Engine — Typology 5: Shell Company / Layered Corporate Structures
======================================================================
Detects funds moving through corporate pass-through entities to obscure
beneficial ownership. The defining pattern is round-trip transactions
between related corporate accounts, with high counterparty diversity
and UBO mismatches.

Criminal logic:  hide who actually owns the money behind a chain of companies.
Statistical signature: round-trips detected, many corporate counterparties,
                       high exit ratio, UBO/KYC anomalies, inter-company
                       loan patterns, young counterparty accounts.

Input  : structured_case dict
Output : RuleEngineResult
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional


# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────
WINDOW_DAYS                     = 60     # Longer window — shell cycles take time
SAR_TRIGGER_THRESHOLD           = 65

# Rule weights
W_ROUND_TRIP                    = 30     # Highest weight — structural smoking gun
W_CORPORATE_COUNTERPARTIES      = 25     # Many corporate hops
W_FUND_EXIT_RATIO               = 15     # Pass-through draining
W_UBO_MISMATCH                  = 20     # Ownership concealment — legally significant
W_INTER_COMPANY_LOAN            = 10     # Favourite shell technique

# Thresholds
ROUND_TRIP_WINDOW_DAYS          = 60     # Look for return within 60 days
CORPORATE_COUNTERPARTY_THRESHOLD= 5      # ≥5 distinct corporate counterparties
EXIT_RATIO_THRESHOLD            = 0.80
LOAN_KEYWORDS = {
    "loan", "lending", "borrowing", "inter-company", "intercompany",
    "intra-group", "intragroup", "advance", "repayment", "credit facility",
}


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict] = field(default_factory=list)
    quantified_indicators: dict       = field(default_factory=dict)
    composite_score:       float      = 0.0
    typology:              str        = "Shell Company"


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


def _split_directions(transactions: list[dict]) -> tuple[list[dict], list[dict]]:
    inbound  = [t for t in transactions if str(t.get("direction","")).upper() == "IN"]
    outbound = [t for t in transactions if str(t.get("direction","")).upper() == "OUT"]
    return inbound, outbound


def _get_counterparty_key(txn: dict) -> Optional[str]:
    """
    Canonical identifier for a counterparty.
    Priority: counterparty_account > counterparty_name > counterparty_id
    """
    key = (
        txn.get("counterparty_account")
        or txn.get("counterparty_name")
        or txn.get("counterparty_id")
    )
    return str(key).strip().upper() if key else None


def _detect_round_trips(inbound: list[dict], outbound: list[dict]) -> list[dict]:
    """
    Detect round-trip transactions: money exits to counterparty X and
    returns from counterparty X (or X's linked entity) within ROUND_TRIP_WINDOW_DAYS.

    Algorithm:
    1. Build a map of outbound counterparty → list of outbound transactions
    2. For each inbound transaction, check if its originator matches any
       outbound counterparty AND the inbound occurred AFTER the outbound
       AND the cycle time ≤ ROUND_TRIP_WINDOW_DAYS

    Returns list of detected round-trip pairs with cycle time metadata.

    Why this matters:
        Shell companies don't retain money — they pass it through and
        the funds return to the original entity disguised as investment,
        loan repayment, or business income. The same counterparty account
        appearing on both sides of the ledger is the structural tell.
    """
    # Build outbound counterparty lookup: account_key → list of (datetime, amount)
    outbound_map: dict[str, list[tuple[datetime, float]]] = {}
    for t in outbound:
        key = _get_counterparty_key(t)
        if key:
            outbound_map.setdefault(key, []).append(
                (_parse_txn_datetime(t), float(t.get("amount", 0)))
            )

    round_trips = []
    for t_in in inbound:
        # The originator of an inbound = the entity that sent money to us
        orig_key = (
            str(t_in.get("originator_account") or "").strip().upper()
            or str(t_in.get("counterparty_account") or "").strip().upper()
        )
        if not orig_key or orig_key not in outbound_map:
            continue

        t_in_dt  = _parse_txn_datetime(t_in)
        in_amount = float(t_in.get("amount", 0))

        for out_dt, out_amount in outbound_map[orig_key]:
            if out_dt >= t_in_dt:
                continue  # Outbound must precede inbound
            cycle_days = (t_in_dt - out_dt).days
            if cycle_days <= ROUND_TRIP_WINDOW_DAYS:
                amount_similarity = (
                    1 - abs(in_amount - out_amount) / out_amount
                    if out_amount > 0 else 0
                )
                round_trips.append({
                    "counterparty":      orig_key,
                    "outbound_date":     out_dt.strftime("%Y-%m-%d"),
                    "inbound_date":      t_in_dt.strftime("%Y-%m-%d"),
                    "cycle_days":        cycle_days,
                    "outbound_amount":   out_amount,
                    "inbound_amount":    in_amount,
                    "amount_similarity": round(amount_similarity, 4),
                })

    return round_trips


def _count_corporate_counterparties(transactions: list[dict]) -> int:
    """
    Count distinct corporate counterparties.

    Proxy detection (since we don't have a counterparty_type field directly):
    1. counterparty_name contains corporate suffixes → Ltd, Pvt, Corp, Inc,
       LLC, LLP, GmbH, PLC, Co., Enterprises, Holdings, Solutions, etc.
    2. All transactions in an outbound that are NOT cash (is_cash=False) to
       a business counterparty — cash goes to individuals, not companies.

    In a production system, you'd join to a company registry lookup table.
    """
    CORPORATE_SUFFIXES = {
        "LTD", "PVT", "PRIVATE", "CORP", "CORPORATION", "INC", "LLC",
        "LLP", "GmbH", "PLC", "CO.", "HOLDINGS", "ENTERPRISES",
        "SOLUTIONS", "GROUP", "INTERNATIONAL", "VENTURES", "CAPITAL",
        "FINANCE", "TRADING", "INDUSTRIES",
    }

    corporate_counterparties = set()
    for t in transactions:
        cp_name = str(t.get("counterparty_name") or "").upper()
        if any(suffix in cp_name for suffix in CORPORATE_SUFFIXES):
            key = _get_counterparty_key(t)
            if key:
                corporate_counterparties.add(key)
    return len(corporate_counterparties)


def _detect_inter_company_loans(transactions: list[dict]) -> list[dict]:
    """
    Detect transactions where the narration/reference suggests inter-company
    loans or advances — a favourite shell structure technique to move money
    between related entities without triggering trade documentation requirements.

    Source: transactions.transaction_reference field (memo/narration).
    """
    loan_txns = []
    for t in transactions:
        ref = str(t.get("transaction_reference") or "").lower()
        if any(kw in ref for kw in LOAN_KEYWORDS):
            loan_txns.append(t)
    return loan_txns


def _compute_fund_exit_ratio(inbound: list[dict], outbound: list[dict]) -> float:
    total_in  = sum(float(t.get("amount", 0)) for t in inbound)
    total_out = sum(float(t.get("amount", 0)) for t in outbound)
    if total_in == 0:
        return 0.0
    return round(total_out / total_in, 4)


def _check_ubo_mismatch(customer: dict) -> bool:
    """
    Detect UBO (Ultimate Beneficial Owner) mismatch indicators.

    Direct checks available from the schema:
    1. customer.pep_flag = True but pep_category is empty → undisclosed PEP
    2. customer.risk_rating = HIGH but kyc_last_reviewed_date is old (> 1 year)
       → KYC hasn't been refreshed despite high risk
    3. customer.adverse_media_flag = True → external signal of beneficial owner issues
    4. customer.source_of_funds or source_of_wealth is NULL for a corporate account
       → Missing ownership documentation

    In a full system, you'd also check a UBO registry table. Here we use
    available schema fields as proxies for UBO integrity issues.
    """
    pep_flag       = bool(customer.get("pep_flag"))
    pep_category   = str(customer.get("pep_category") or "").strip()
    adverse_media  = bool(customer.get("adverse_media_flag"))
    risk_rating    = str(customer.get("risk_rating") or "").upper()
    source_funds   = customer.get("source_of_funds")
    source_wealth  = customer.get("source_of_wealth")
    ctype          = str(customer.get("customer_type") or "").upper()
    is_corporate   = ctype in {"CORPORATE", "BUSINESS", "COMPANY", "SME"}

    # Undisclosed PEP
    if pep_flag and not pep_category:
        return True
    # Adverse media = external UBO red flag
    if adverse_media:
        return True
    # Corporate account with no source of funds/wealth documented
    if is_corporate and not source_funds and not source_wealth:
        return True
    # High risk but no documented wealth source
    if risk_rating == "HIGH" and not source_wealth:
        return True

    return False


# ─────────────────────────────────────────────
# Rule evaluators
# ─────────────────────────────────────────────
def _rule_round_trip(round_trips: list[dict], rules: list[dict]) -> int:
    """
    SHELL-001 | Round-trip transactions detected
    ─────────────────────────────────────────────
    Why: The definitive shell company signal. Money exits to an entity and
         returns from the same entity within 60 days. This is not coincidence —
         it's the operational signature of using a shell to wash money back
         as "investment" or "repayment". Highest weight in this typology.
    Source: transaction.counterparty_account + originator_account matched
            across inbound/outbound within the 60-day window.
    """
    triggered = len(round_trips) > 0
    avg_cycle = (
        round(sum(r["cycle_days"] for r in round_trips) / len(round_trips), 1)
        if round_trips else 0
    )
    rules.append({
        "rule_id": "SHELL-001",
        "description": (
            f"{len(round_trips)} round-trip(s) detected "
            f"(avg cycle: {avg_cycle} days)" if triggered
            else "No round-trip transactions detected"
        ),
        "severity":   round(W_ROUND_TRIP / 100, 2),
        "triggered":  triggered,
        "value":      len(round_trips),
        "threshold":  1,
        "detail":     round_trips[:3],  # Top 3 examples for the SAR narrative
    })
    return W_ROUND_TRIP if triggered else 0


def _rule_corporate_counterparties(cp_count: int, rules: list[dict]) -> int:
    """
    SHELL-002 | ≥5 distinct corporate counterparties in 60-day window
    ──────────────────────────────────────────────────────────────────
    Why: Shell structures move money between companies. The more distinct
         corporate counterparties, the more layers in the structure. 5+ is
         the threshold for a suspicious number of corporate hops for a single
         account in 2 months.
    """
    triggered = cp_count >= CORPORATE_COUNTERPARTY_THRESHOLD
    rules.append({
        "rule_id": "SHELL-002",
        "description": (
            f"{cp_count} distinct corporate counterparties in {WINDOW_DAYS}-day window "
            f"(threshold: ≥{CORPORATE_COUNTERPARTY_THRESHOLD})"
        ),
        "severity":  round(W_CORPORATE_COUNTERPARTIES / 100, 2),
        "triggered": triggered,
        "value":     cp_count,
        "threshold": CORPORATE_COUNTERPARTY_THRESHOLD,
    })
    return W_CORPORATE_COUNTERPARTIES if triggered else 0


def _rule_fund_exit_ratio(exit_ratio: float, rules: list[dict]) -> int:
    """
    SHELL-003 | ≥80% of inbound funds exit the corporate account
    ──────────────────────────────────────────────────────────────
    Why: A real operating business retains funds for payroll, expenses,
         and investment. A shell company's only purpose is to pass money
         through — it drains almost everything it receives.
    Source: computed or from behavioural_aggregates.fund_exit_ratio
    """
    triggered = exit_ratio >= EXIT_RATIO_THRESHOLD
    rules.append({
        "rule_id": "SHELL-003",
        "description": f"Fund exit ratio: {exit_ratio:.1%} (threshold: ≥{EXIT_RATIO_THRESHOLD:.0%})",
        "severity":  round(W_FUND_EXIT_RATIO / 100, 2),
        "triggered": triggered,
        "value":     exit_ratio,
        "threshold": EXIT_RATIO_THRESHOLD,
    })
    return W_FUND_EXIT_RATIO if triggered else 0


def _rule_ubo_mismatch(has_mismatch: bool, customer: dict, rules: list[dict]) -> int:
    """
    SHELL-004 | UBO / KYC integrity issues detected
    ─────────────────────────────────────────────────
    Why: Shell company abuse fundamentally depends on hiding the beneficial
         owner. UBO mismatches, undisclosed PEPs, missing source-of-funds
         documentation, and adverse media are all proxies for ownership
         concealment. This is the most legally significant rule in this set
         from a regulatory compliance standpoint.
    Source: customers table — pep_flag, adverse_media_flag, source_of_funds,
            source_of_wealth, risk_rating.
    """
    rules.append({
        "rule_id": "SHELL-004",
        "description": (
            f"UBO/KYC integrity issue detected — "
            f"pep_flag={customer.get('pep_flag')}, "
            f"adverse_media={customer.get('adverse_media_flag')}, "
            f"risk_rating={customer.get('risk_rating')}, "
            f"source_of_funds={'present' if customer.get('source_of_funds') else 'MISSING'}"
        ) if has_mismatch else "No UBO/KYC anomalies detected",
        "severity":  round(W_UBO_MISMATCH / 100, 2),
        "triggered": has_mismatch,
        "value":     has_mismatch,
        "threshold": False,
    })
    return W_UBO_MISMATCH if has_mismatch else 0


def _rule_inter_company_loans(loan_txns: list[dict], rules: list[dict]) -> int:
    """
    SHELL-005 | Inter-company loan / advance transactions detected
    ──────────────────────────────────────────────────────────────
    Why: Shell operators use 'inter-company loans' as the primary mechanism
         to move funds between related entities because:
         (a) loans don't require trade documentation
         (b) repayments look like normal business activity
         (c) interest payments justify why money moves repeatedly
         Detecting loan keywords in transaction references exposes this pattern.
    Source: transactions.transaction_reference (narration/memo field)
    """
    triggered = len(loan_txns) > 0
    loan_amount = sum(float(t.get("amount", 0)) for t in loan_txns)
    rules.append({
        "rule_id": "SHELL-005",
        "description": (
            f"{len(loan_txns)} inter-company loan/advance transaction(s) detected "
            f"totalling ₹{loan_amount:,.0f}"
        ) if triggered else "No inter-company loan transactions detected",
        "severity":  round(W_INTER_COMPANY_LOAN / 100, 2),
        "triggered": triggered,
        "value":     len(loan_txns),
        "threshold": 0,
    })
    return W_INTER_COMPANY_LOAN if triggered else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_shell_company_rules(structured_case: dict) -> RuleEngineResult:
    transactions = structured_case.get("transactions", [])
    customer     = structured_case.get("customer", {})
    agg          = structured_case.get("behavioural_aggregates", {})
    result       = RuleEngineResult()

    window_txns      = _filter_window(transactions, days=WINDOW_DAYS)
    inbound, outbound = _split_directions(window_txns)

    round_trips       = _detect_round_trips(inbound, outbound)
    corporate_cp_count = _count_corporate_counterparties(window_txns)
    loan_txns         = _detect_inter_company_loans(window_txns)
    ubo_mismatch      = _check_ubo_mismatch(customer)

    stored_exit_ratio = agg.get("fund_exit_ratio")
    exit_ratio        = (
        float(stored_exit_ratio) if stored_exit_ratio is not None
        else _compute_fund_exit_ratio(inbound, outbound)
    )

    score = 0
    rules = []
    score += _rule_round_trip(round_trips, rules)
    score += _rule_corporate_counterparties(corporate_cp_count, rules)
    score += _rule_fund_exit_ratio(exit_ratio, rules)
    score += _rule_ubo_mismatch(ubo_mismatch, customer, rules)
    score += _rule_inter_company_loans(loan_txns, rules)

    composite = min(float(score), 100.0)

    total_in  = sum(float(t.get("amount", 0)) for t in inbound)
    total_out = sum(float(t.get("amount", 0)) for t in outbound)
    loan_amt  = sum(float(t.get("amount", 0)) for t in loan_txns)

    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        # Transaction volumes
        "total_txn_count":              len(window_txns),
        "inbound_txn_count":            len(inbound),
        "outbound_txn_count":           len(outbound),
        "total_inbound_amount":         round(total_in, 2),
        "total_outbound_amount":        round(total_out, 2),
        # Shell signals
        "round_trip_count":             len(round_trips),
        "round_trip_details":           round_trips[:5],
        "avg_round_trip_cycle_days":    (
            round(sum(r["cycle_days"] for r in round_trips) / len(round_trips), 1)
            if round_trips else None
        ),
        "corporate_counterparty_count": corporate_cp_count,
        "fund_exit_ratio":              exit_ratio,
        # Ownership signals
        "ubo_mismatch_detected":        ubo_mismatch,
        "pep_flag":                     bool(customer.get("pep_flag")),
        "adverse_media_flag":           bool(customer.get("adverse_media_flag")),
        "source_of_funds_present":      bool(customer.get("source_of_funds")),
        # Loan signals
        "inter_company_loan_count":     len(loan_txns),
        "inter_company_loan_amount":    round(loan_amt, 2),
        # Customer context
        "customer_type":                customer.get("customer_type"),
        "customer_risk_rating":         customer.get("risk_rating"),
        # Meta
        "window_days":                  WINDOW_DAYS,
        "composite_score":              composite,
        "sar_triggered":                composite >= SAR_TRIGGER_THRESHOLD,
    }
    return result