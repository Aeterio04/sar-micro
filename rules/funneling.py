"""
Rule Engine — Typology 3: Funnel Accounts
==========================================
Detects accounts acting as collection points for money mule networks —
many geographically dispersed senders pour funds IN, then a single entity
drains them OUT rapidly.

Criminal logic:  aggregate then disappear.
Statistical signature: many inbound sources + geographic spread + 
                       near-complete draining + withdrawal concentration.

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
WINDOW_DAYS                   = 15    # Shorter window — funnel activity is fast
SAR_TRIGGER_THRESHOLD         = 65

# Rule weights
W_DEPOSIT_SOURCES             = 35    # Many senders → strongest funnel signal
W_FUND_EXIT_RATIO             = 25    # Near-complete draining
W_TIME_TO_FIRST_OUTBOUND      = 20    # Rapid withdrawal after deposits
W_TXN_COUNT                   = 10    # Sheer volume
W_GEOGRAPHIC_DISPERSION       = 10    # Senders from many locations

# Thresholds
DEPOSIT_SOURCE_THRESHOLD      = 6     # ≥6 unique senders in 15 days
EXIT_RATIO_THRESHOLD          = 0.85  # 85%+ of inflows drain out
RAPID_OUTBOUND_HOURS          = 48    # first withdrawal within 48 hours
TXN_COUNT_THRESHOLD           = 10    # ≥10 total transactions
GEO_SPREAD_THRESHOLD          = 3     # Senders from ≥3 distinct states/cities


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict] = field(default_factory=list)
    quantified_indicators: dict       = field(default_factory=dict)
    composite_score:       float      = 0.0
    typology:              str        = "Funnel Account"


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
    cutoff = datetime.utcnow() - timedelta(days=days)
    return [t for t in transactions if _parse_txn_datetime(t) >= cutoff]


def _split_directions(transactions: list[dict]) -> tuple[list[dict], list[dict]]:
    inbound  = [t for t in transactions if str(t.get("direction","")).upper() == "IN"]
    outbound = [t for t in transactions if str(t.get("direction","")).upper() == "OUT"]
    return inbound, outbound


def _count_distinct_deposit_sources(inbound: list[dict]) -> int:
    """
    Count unique originators sending INTO this account.

    Priority order for source identification:
    1. originator_account  (most precise — actual account number)
    2. originator_name     (fallback if account missing)
    3. counterparty_account (for transactions where originator fields aren't populated)

    Why this matters for funnels:
        A salary account has 1 originator (employer).
        A funnel account has 15–20 strangers depositing — its defining trait.
    """
    sources = set()
    for t in inbound:
        key = (
            t.get("originator_account")
            or t.get("originator_name")
            or t.get("counterparty_account")
            or t.get("counterparty_id")
        )
        if key:
            sources.add(str(key).strip().upper())
    return len(sources)


def _compute_fund_exit_ratio(inbound: list[dict], outbound: list[dict]) -> float:
    total_in  = sum(float(t.get("amount", 0)) for t in inbound)
    total_out = sum(float(t.get("amount", 0)) for t in outbound)
    if total_in == 0:
        return 0.0
    return round(total_out / total_in, 4)


def _compute_time_to_first_outbound_hours(
    inbound: list[dict],
    outbound: list[dict]
) -> Optional[float]:
    """
    Time from the FIRST inbound deposit to the FIRST outbound withdrawal.

    Unlike Rapid Movement (which averages per-inbound gaps), here we measure
    the macro funnel behaviour: how quickly after the account starts receiving
    deposits does the money start moving out?

    This captures the 'fill and drain' behaviour more directly.
    """
    if not inbound or not outbound:
        return None

    first_inbound_time  = min(_parse_txn_datetime(t) for t in inbound)
    first_outbound_time = min(_parse_txn_datetime(t) for t in outbound)

    if first_outbound_time <= first_inbound_time:
        return 0.0  # Outbound happened before or at same time — extremely suspicious

    gap = (first_outbound_time - first_inbound_time).total_seconds() / 3600
    return round(gap, 2)


def _compute_geographic_dispersion(inbound: list[dict], accounts: list[dict]) -> int:
    """
    Count distinct states or cities among the inbound senders.

    Data sources (in priority order):
    1. originator_country field on transaction (coarse — country level)
    2. In a real implementation you'd join originator_account →
       accounts table → customer → country_of_residence.
       Here we use originator_country as a proxy.

    For domestic funnels (India-only), country won't help much.
    A full implementation would geocode originator_bank or use
    a bank branch lookup table. We flag if > THRESHOLD distinct
    originator_country OR originator_bank values appear.

    Note: This indicator gets its full power when enrichment data
    (Agent 4) is available — geographic data improves post-enrichment.
    """
    locations = set()
    for t in inbound:
        loc = t.get("originator_country") or t.get("originator_bank")
        if loc:
            locations.add(str(loc).strip().upper())
    return len(locations)


def _compute_withdrawal_concentration(outbound: list[dict]) -> float:
    """
    Fraction of total outbound amount going to a SINGLE recipient.

    Funnel accounts drain to one boss account or one beneficiary.
    High concentration (> 0.70) on the outbound side confirms this pattern.

    Returns 0.0 if no outbound transactions.
    Returns 1.0 if all outbound goes to one recipient (single-recipient drain).
    """
    if not outbound:
        return 0.0

    recipient_totals: dict[str, float] = {}
    for t in outbound:
        key = (
            t.get("counterparty_account")
            or t.get("counterparty_name")
            or t.get("counterparty_id")
            or "UNKNOWN"
        )
        key = str(key).strip().upper()
        recipient_totals[key] = recipient_totals.get(key, 0) + float(t.get("amount", 0))

    if not recipient_totals:
        return 0.0

    total_out = sum(recipient_totals.values())
    max_recipient = max(recipient_totals.values())
    return round(max_recipient / total_out, 4) if total_out > 0 else 0.0


def _compute_inbound_concentration_ratio(inbound: list[dict]) -> float:
    """
    Fraction of total inbound volume contributed by the TOP 3 senders.

    Inverted logic from what you'd expect:
    ─ Normal account: top 3 senders contribute ~80%+ (employer dominates)
    ─ Funnel account: top 3 senders contribute only ~15–30% (many small contributors)

    A LOW inbound concentration ratio is the funnel signal.
    We flag if top-3 concentration < 0.40 (many distributed senders).
    """
    if not inbound:
        return 1.0

    source_totals: dict[str, float] = {}
    for t in inbound:
        key = (
            t.get("originator_account")
            or t.get("originator_name")
            or t.get("counterparty_account")
            or "UNKNOWN"
        )
        key = str(key).strip().upper()
        source_totals[key] = source_totals.get(key, 0) + float(t.get("amount", 0))

    if not source_totals:
        return 1.0

    total_in   = sum(source_totals.values())
    top_3_sum  = sum(sorted(source_totals.values(), reverse=True)[:3])
    return round(top_3_sum / total_in, 4) if total_in > 0 else 1.0


def _compute_account_age_activity_ratio(
    accounts: list[dict],
    txn_count: int
) -> Optional[float]:
    """
    Transactions per day since account was opened.

    A 2-week-old account with 40 transactions = 2.9 txn/day → suspicious.
    A 3-year-old account with 40 transactions = 0.04 txn/day → normal.

    Uses accounts.open_date from the accounts table.
    Returns None if open_date is unavailable.
    """
    for acc in accounts:
        open_date_raw = acc.get("open_date")
        if not open_date_raw:
            continue
        if isinstance(open_date_raw, datetime):
            open_date = open_date_raw
        else:
            try:
                open_date = datetime.strptime(str(open_date_raw), "%Y-%m-%d")
            except ValueError:
                continue

        age_days = max((datetime.utcnow() - open_date).days, 1)
        return round(txn_count / age_days, 4)

    return None


# ─────────────────────────────────────────────
# Rule evaluators
# ─────────────────────────────────────────────
def _rule_deposit_sources(source_count: int, rules: list[dict]) -> int:
    """
    FUNNEL-001 | ≥6 distinct inbound senders in 15-day window
    ──────────────────────────────────────────────────────────
    Why: The definitive funnel signal. Mule accounts receive from many
         strangers. No normal personal account has 6+ different strangers
         sending money in a two-week period.
    Source: originator_account / originator_name fields on transactions table.
            Also maps to behavioural_aggregates.incoming_sources_count.
    """
    triggered = source_count >= DEPOSIT_SOURCE_THRESHOLD
    rules.append({
        "rule_id":     "FUNNEL-001",
        "description": (
            f"{source_count} distinct inbound senders in {WINDOW_DAYS}-day window "
            f"(threshold: ≥ {DEPOSIT_SOURCE_THRESHOLD})"
        ),
        "severity":    round(W_DEPOSIT_SOURCES / 100, 2),
        "triggered":   triggered,
        "value":       source_count,
        "threshold":   DEPOSIT_SOURCE_THRESHOLD,
    })
    return W_DEPOSIT_SOURCES if triggered else 0


def _rule_fund_exit_ratio(exit_ratio: float, rules: list[dict]) -> int:
    """
    FUNNEL-002 | ≥85% of collected funds exit the account
    ────────────────────────────────────────────────────────
    Why: A funnel account is not a savings vehicle — it exists purely to
         aggregate and forward. 85%+ draining confirms the account is
         operating as a pass-through collection point, not a real account.
    Source: computed or from behavioural_aggregates.fund_exit_ratio
    """
    triggered = exit_ratio >= EXIT_RATIO_THRESHOLD
    rules.append({
        "rule_id":     "FUNNEL-002",
        "description": f"Fund exit ratio: {exit_ratio:.1%} (threshold: ≥ {EXIT_RATIO_THRESHOLD:.0%})",
        "severity":    round(W_FUND_EXIT_RATIO / 100, 2),
        "triggered":   triggered,
        "value":       exit_ratio,
        "threshold":   EXIT_RATIO_THRESHOLD,
    })
    return W_FUND_EXIT_RATIO if triggered else 0


def _rule_time_to_first_outbound(gap_hours: Optional[float], rules: list[dict]) -> int:
    """
    FUNNEL-003 | First withdrawal within 48 hours of first deposit
    ───────────────────────────────────────────────────────────────
    Why: Funnel operators don't let money accumulate for long. They drain
         accounts quickly to minimise detection window. 48-hour gap between
         first inbound and first outbound = account is in 'collection mode',
         not genuine use.
    Source: computed from transactions.txn_date + txn_time
    """
    if gap_hours is None:
        rules.append({
            "rule_id": "FUNNEL-003",
            "description": "Cannot compute outbound gap — no outbound transactions found",
            "severity": 0.0, "triggered": False, "value": None,
            "threshold": RAPID_OUTBOUND_HOURS
        })
        return 0

    triggered = gap_hours < RAPID_OUTBOUND_HOURS
    rules.append({
        "rule_id":     "FUNNEL-003",
        "description": (
            f"First outbound {gap_hours:.1f} hrs after first deposit "
            f"(threshold: < {RAPID_OUTBOUND_HOURS} hrs)"
        ),
        "severity":    round(W_TIME_TO_FIRST_OUTBOUND / 100, 2),
        "triggered":   triggered,
        "value":       gap_hours,
        "threshold":   RAPID_OUTBOUND_HOURS,
    })
    return W_TIME_TO_FIRST_OUTBOUND if triggered else 0


def _rule_txn_count(txn_count: int, rules: list[dict]) -> int:
    """
    FUNNEL-004 | ≥10 total transactions in 15-day window
    ──────────────────────────────────────────────────────
    Why: Volume alone isn't enough to flag a funnel, but combined with
         the other indicators, high transaction count confirms an active
         mule account. Low-activity funnels still get flagged by other rules.
    Source: count of window transactions.
            Also maps to behavioural_aggregates.txn_count
    """
    triggered = txn_count >= TXN_COUNT_THRESHOLD
    rules.append({
        "rule_id":     "FUNNEL-004",
        "description": f"{txn_count} transactions in {WINDOW_DAYS}-day window (threshold: ≥ {TXN_COUNT_THRESHOLD})",
        "severity":    round(W_TXN_COUNT / 100, 2),
        "triggered":   triggered,
        "value":       txn_count,
        "threshold":   TXN_COUNT_THRESHOLD,
    })
    return W_TXN_COUNT if triggered else 0


def _rule_geographic_dispersion(geo_count: int, rules: list[dict]) -> int:
    """
    FUNNEL-005 | Senders from ≥3 distinct locations
    ──────────────────────────────────────────────────
    Why: Money mule networks are geographically distributed by design —
         dispersal makes it harder to trace the network. Funds arriving
         from 3+ different cities/countries into one account is the network
         topology signal.
    Source: originator_country / originator_bank on transactions table.
            Improved significantly when Agent 4 enrichment data is available.
    """
    triggered = geo_count >= GEO_SPREAD_THRESHOLD
    rules.append({
        "rule_id":     "FUNNEL-005",
        "description": (
            f"{geo_count} distinct originator locations detected "
            f"(threshold: ≥ {GEO_SPREAD_THRESHOLD})"
        ),
        "severity":    round(W_GEOGRAPHIC_DISPERSION / 100, 2),
        "triggered":   triggered,
        "value":       geo_count,
        "threshold":   GEO_SPREAD_THRESHOLD,
    })
    return W_GEOGRAPHIC_DISPERSION if triggered else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_funnel_account_rules(structured_case: dict) -> RuleEngineResult:
    """
    Entry point called by Agent 3.

    Parameters
    ----------
    structured_case : dict
        Keys: "customer"               → dict
              "accounts"               → list
              "transactions"           → list
              "behavioural_aggregates" → dict
    """
    transactions : list[dict] = structured_case.get("transactions", [])
    accounts     : list[dict] = structured_case.get("accounts", [])
    agg          : dict       = structured_case.get("behavioural_aggregates", {})
    result                    = RuleEngineResult()

    # ── 1. Filter to analysis window ──────────────────────────────
    window_txns      = _filter_window(transactions, days=WINDOW_DAYS)
    inbound, outbound = _split_directions(window_txns)

    # ── 2. Compute statistics ──────────────────────────────────────
    # incoming_sources_count in behavioural_aggregates maps directly to our signal
    stored_sources = agg.get("incoming_sources_count")
    deposit_sources = (
        int(stored_sources) if stored_sources is not None
        else _count_distinct_deposit_sources(inbound)
    )

    stored_exit_ratio = agg.get("fund_exit_ratio")
    exit_ratio = (
        float(stored_exit_ratio) if stored_exit_ratio is not None
        else _compute_fund_exit_ratio(inbound, outbound)
    )

    gap_hours           = _compute_time_to_first_outbound_hours(inbound, outbound)
    geo_dispersion      = _compute_geographic_dispersion(inbound, accounts)
    withdrawal_conc     = _compute_withdrawal_concentration(outbound)
    inbound_conc        = _compute_inbound_concentration_ratio(inbound)
    txn_count           = len(window_txns)
    activity_ratio      = _compute_account_age_activity_ratio(accounts, txn_count)

    total_in            = sum(float(t.get("amount", 0)) for t in inbound)
    total_out           = sum(float(t.get("amount", 0)) for t in outbound)

    # ── 3. Evaluate rules ──────────────────────────────────────────
    score = 0
    rules = []

    score += _rule_deposit_sources(deposit_sources, rules)
    score += _rule_fund_exit_ratio(exit_ratio, rules)
    score += _rule_time_to_first_outbound(gap_hours, rules)
    score += _rule_txn_count(txn_count, rules)
    score += _rule_geographic_dispersion(geo_dispersion, rules)

    composite = min(float(score), 100.0)

    # ── 4. Build quantified_indicators ────────────────────────────
    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        # Inbound profile
        "inbound_txn_count":          len(inbound),
        "distinct_deposit_sources":   deposit_sources,
        "total_inbound_amount":       round(total_in, 2),
        "inbound_concentration_top3": inbound_conc,   # LOW = more suspicious
        # Outbound profile
        "outbound_txn_count":         len(outbound),
        "total_outbound_amount":      round(total_out, 2),
        "fund_exit_ratio":            exit_ratio,
        "withdrawal_concentration":   withdrawal_conc,  # HIGH = one drainer
        # Timing
        "hours_to_first_outbound":    gap_hours,
        "days_to_first_outbound":     round(gap_hours / 24, 2) if gap_hours else None,
        # Geographic
        "geographic_dispersion":      geo_dispersion,
        # Activity anomaly
        "total_txn_count":            txn_count,
        "txn_per_day_since_opening":  activity_ratio,   # High for new mule accounts
        # Meta
        "window_days":                WINDOW_DAYS,
        "composite_score":            composite,
        "sar_triggered":              composite >= SAR_TRIGGER_THRESHOLD,
    }

    return result