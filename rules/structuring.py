"""
Rule Engine — Typology 1: Structuring (Smurfing)
=================================================
Detects deliberate fragmentation of large sums into smaller transactions
to evade the ₹10,00,000 (₹10L) reporting threshold.

Input  : structured_case dict  (customer + accounts + transactions + behavioural_aggregates)
Output : RuleEngineResult dataclass
           ├── triggered_rules        list[dict]   → written to state.triggered_rules
           ├── quantified_indicators  dict         → written to state.quantified_indicators
           └── composite_score        float        → used by agent 3 for priority routing
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import mean, stdev
from typing import Any
import math


# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────
REPORTING_THRESHOLD   = 1_000_000   # ₹10,00,000  (PMLA cash reporting limit)
LOWER_BAND_PCT        = 0.80        # 80% of threshold  → ₹8,00,000
UPPER_BAND_PCT        = 0.99        # 99% of threshold  → ₹9,90,000
LOWER_BAND            = REPORTING_THRESHOLD * LOWER_BAND_PCT   # ₹8,00,000
UPPER_BAND            = REPORTING_THRESHOLD * UPPER_BAND_PCT   # ₹9,90,000

WINDOW_DAYS           = 7           # Primary lookback window for structuring
SAR_TRIGGER_THRESHOLD = 65          # Minimum composite score to flag

# Rule weights  (must sum to 100)
W_TXN_COUNT           = 25
W_NEAR_THRESHOLD      = 30
W_LOW_VARIANCE        = 20
W_BURST_SCORE         = 15
W_CASH_RATIO          = 10


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict]  = field(default_factory=list)
    quantified_indicators: dict        = field(default_factory=dict)
    composite_score:       float       = 0.0
    typology:              str         = "Structuring"


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def _parse_txn_datetime(txn: dict) -> datetime:
    """
    Combine txn_date (DATE) and txn_time (TIME) from the transactions table
    into a single datetime object for time-window comparisons.
    Both fields come in as strings from the DB layer.
    """
    date_part = txn.get("txn_date", "")
    time_part = txn.get("txn_time", "00:00:00")

    if isinstance(date_part, datetime):
        return date_part
    if isinstance(date_part, str):
        try:
            return datetime.strptime(f"{date_part} {time_part}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return datetime.strptime(date_part, "%Y-%m-%d")
    return datetime.min


def _filter_window(transactions: list[dict], days: int) -> list[dict]:
    """Return transactions falling within the last `days` days."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    return [t for t in transactions if _parse_txn_datetime(t) >= cutoff]


def _inbound_cash_deposits(transactions: list[dict]) -> list[dict]:
    """
    Filter for cash deposits only.
    Uses `direction` = 'IN'  (transactions.direction — always populated per schema)
    Uses `is_cash`   = True  (transactions.is_cash   — boolean flag in schema)
    """
    return [
        t for t in transactions
        if str(t.get("direction", "")).upper() == "IN"
        and t.get("is_cash") is True
    ]


def _compute_burst_score(deposits: list[dict]) -> float:
    """
    Burst score measures temporal clustering of transactions.

    Method:
        1. Sort deposits by datetime.
        2. Compute inter-transaction gap (hours) between consecutive deposits.
        3. Burst score = 1 - (std of gaps / mean of gaps)
           → Score near 1.0 means gaps are very uniform / tightly clustered (bursty).
           → Score near 0.0 means gaps are random / spread out (organic).

    Returns 0.0 if fewer than 2 deposits exist.
    """
    if len(deposits) < 2:
        return 0.0

    sorted_deposits = sorted(deposits, key=_parse_txn_datetime)
    datetimes       = [_parse_txn_datetime(t) for t in sorted_deposits]
    gaps_hours      = [
        (datetimes[i+1] - datetimes[i]).total_seconds() / 3600
        for i in range(len(datetimes) - 1)
    ]

    if not gaps_hours:
        return 0.0

    mean_gap = mean(gaps_hours)
    if mean_gap == 0:
        return 1.0     # All transactions at the same instant — maximally bursty

    std_gap  = stdev(gaps_hours) if len(gaps_hours) > 1 else 0.0
    return round(max(0.0, min(1.0, 1 - (std_gap / mean_gap))), 4)


def _near_threshold_ratio(deposits: list[dict]) -> float:
    """
    Fraction of deposits whose amount falls in the [₹8L, ₹9.9L] band.
    A high ratio (> 0.60) indicates deliberate threshold-avoidance.
    """
    if not deposits:
        return 0.0
    near = [d for d in deposits if LOWER_BAND <= float(d.get("amount", 0)) <= UPPER_BAND]
    return round(len(near) / len(deposits), 4)


def _unique_deposit_days(deposits: list[dict]) -> int:
    """
    Count how many distinct calendar days had a deposit.
    Used to distinguish genuine frequent depositors from structurers
    who cluster many deposits into a few days.
    """
    days = set()
    for d in deposits:
        dt = _parse_txn_datetime(d)
        if dt != datetime.min:
            days.add(dt.date())
    return len(days)


# ─────────────────────────────────────────────
# Rule evaluators  (one function per rule)
# ─────────────────────────────────────────────
def _rule_txn_count(deposits: list[dict], rules: list[dict]) -> int:
    """
    STRUCT-001 | High deposit frequency in 7-day window
    ────────────────────────────────────────────────────
    Why: A normal individual rarely makes 5+ cash deposits in a week.
         High frequency is the first indicator of deliberate fragmentation.
    Threshold: ≥ 5 cash deposits in 7 days.
    """
    count = len(deposits)
    triggered = count >= 5
    rules.append({
        "rule_id":     "STRUCT-001",
        "description": f"{count} cash deposits in 7-day window (threshold: ≥5)",
        "severity":    round(W_TXN_COUNT / 100, 2),
        "triggered":   triggered,
        "value":       count,
        "threshold":   5,
    })
    return W_TXN_COUNT if triggered else 0


def _rule_near_threshold(deposits: list[dict], avg_amount: float, rules: list[dict]) -> int:
    """
    STRUCT-002 | Average deposit amount in 80–99% band of ₹10L threshold
    ──────────────────────────────────────────────────────────────────────
    Why: The ₹8L–₹9.9L band is the structurer's "safe zone" — large enough
         to move value efficiently, small enough to dodge the report trigger.
         Avg amount in this zone is the primary smoking-gun indicator.
    """
    triggered = LOWER_BAND <= avg_amount <= UPPER_BAND
    pct_of_threshold = round((avg_amount / REPORTING_THRESHOLD) * 100, 1)
    rules.append({
        "rule_id":     "STRUCT-002",
        "description": (
            f"Avg deposit ₹{avg_amount:,.0f} = {pct_of_threshold}% of ₹10L threshold "
            f"(band: ₹{LOWER_BAND:,.0f} – ₹{UPPER_BAND:,.0f})"
        ),
        "severity":    round(W_NEAR_THRESHOLD / 100, 2),
        "triggered":   triggered,
        "value":       avg_amount,
        "threshold":   f"{LOWER_BAND}–{UPPER_BAND}",
    })
    return W_NEAR_THRESHOLD if triggered else 0


def _rule_low_variance(
    deposits: list[dict],
    avg_amount: float,
    std_amount: float,
    rules: list[dict]
) -> int:
    """
    STRUCT-003 | Suspiciously low variance in deposit amounts
    ──────────────────────────────────────────────────────────
    Why: Organic cash deposits vary naturally — different days, different
         amounts. A structurer engineering amounts to stay under ₹10L will
         produce unnaturally uniform amounts (e.g., ₹9.1L, ₹9.2L, ₹9.3L).
         Coefficient of Variation (CV) < 10% signals engineered uniformity.
    """
    cv        = (std_amount / avg_amount) if avg_amount > 0 else 1.0
    triggered = cv < 0.10 and len(deposits) >= 3  # Need min 3 to measure variance

    rules.append({
        "rule_id":     "STRUCT-003",
        "description": (
            f"Low variance — std ₹{std_amount:,.0f}, CV={cv:.1%} "
            f"(threshold: CV < 10%)"
        ),
        "severity":    round(W_LOW_VARIANCE / 100, 2),
        "triggered":   triggered,
        "value":       round(cv, 4),
        "threshold":   0.10,
    })
    return W_LOW_VARIANCE if triggered else 0


def _rule_burst_score(burst: float, rules: list[dict]) -> int:
    """
    STRUCT-004 | Temporal clustering — deposits arrive in bursts
    ─────────────────────────────────────────────────────────────
    Why: Structurers don't deposit evenly across a month — they batch
         transactions to quickly move illicit funds. Burst score > 0.6
         indicates unnatural temporal clustering.
    Source field: customer_behavioural_aggregates.burst_score (pre-computed)
                  OR computed fresh from raw transactions if aggregate unavailable.
    """
    triggered = burst > 0.6
    rules.append({
        "rule_id":     "STRUCT-004",
        "description": f"Burst score {burst:.3f} (threshold: > 0.60)",
        "severity":    round(W_BURST_SCORE / 100, 2),
        "triggered":   triggered,
        "value":       burst,
        "threshold":   0.60,
    })
    return W_BURST_SCORE if triggered else 0


def _rule_cash_ratio(cash_txn_ratio: float, rules: list[dict]) -> int:
    """
    STRUCT-005 | High cash transaction ratio
    ─────────────────────────────────────────
    Why: Structuring is almost exclusively a cash phenomenon — electronic
         transfers leave audit trails structurers deliberately avoid.
         A cash ratio > 0.80 on a personal account adds confirmation weight.
    Source field: customer_behavioural_aggregates.cash_txn_ratio (pre-computed).
    """
    triggered = cash_txn_ratio > 0.80
    rules.append({
        "rule_id":     "STRUCT-005",
        "description": f"Cash transaction ratio {cash_txn_ratio:.1%} (threshold: > 80%)",
        "severity":    round(W_CASH_RATIO / 100, 2),
        "triggered":   triggered,
        "value":       cash_txn_ratio,
        "threshold":   0.80,
    })
    return W_CASH_RATIO if triggered else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_structuring_rules(structured_case: dict) -> RuleEngineResult:
    """
    Entry point called by Agent 3.

    Parameters
    ----------
    structured_case : dict
        Keys: "customer"               → dict  (customers table row)
              "accounts"               → list  (accounts table rows)
              "transactions"           → list  (transactions table rows)
              "behavioural_aggregates" → dict  (customer_behavioural_aggregates row)

    Returns
    -------
    RuleEngineResult
        .triggered_rules        → list[dict]  (written to state.triggered_rules)
        .quantified_indicators  → dict        (written to state.quantified_indicators)
        .composite_score        → float       (0–100)
    """
    transactions  : list[dict] = structured_case.get("transactions", [])
    agg           : dict       = structured_case.get("behavioural_aggregates", {})
    result                     = RuleEngineResult()

    # ── 1. Filter to analysis window ──────────────────────────────
    window_txns   = _filter_window(transactions, days=WINDOW_DAYS)
    cash_deposits = _inbound_cash_deposits(window_txns)

    # ── 2. Compute raw statistics ──────────────────────────────────
    amounts       = [float(d.get("amount", 0)) for d in cash_deposits]
    avg_amount    = mean(amounts)            if amounts else 0.0
    std_amount    = stdev(amounts)           if len(amounts) > 1 else 0.0

    # Prefer pre-computed burst_score from behavioural_aggregates;
    # fall back to computing from raw transactions.
    burst_score   = (
        float(agg.get("burst_score", 0))
        if agg.get("burst_score") is not None
        else _compute_burst_score(cash_deposits)
    )

    # Prefer pre-computed cash_txn_ratio from behavioural_aggregates;
    # fall back to computing from window transactions.
    cash_ratio    = (
        float(agg.get("cash_txn_ratio", 0))
        if agg.get("cash_txn_ratio") is not None
        else (len(cash_deposits) / len(window_txns) if window_txns else 0.0)
    )

    near_thresh_ratio = _near_threshold_ratio(cash_deposits)
    unique_days       = _unique_deposit_days(cash_deposits)

    # ── 3. Evaluate rules ──────────────────────────────────────────
    score = 0
    rules = []

    score += _rule_txn_count(cash_deposits, rules)
    score += _rule_near_threshold(cash_deposits, avg_amount, rules)
    score += _rule_low_variance(cash_deposits, avg_amount, std_amount, rules)
    score += _rule_burst_score(burst_score, rules)
    score += _rule_cash_ratio(cash_ratio, rules)

    composite = min(float(score), 100.0)

    # ── 4. Build quantified_indicators ────────────────────────────
    # These flow directly into the LLM narrative prompt in Agent 3 Step 2
    # and into the SAR draft in Agent 5. Keep values precise and labelled.
    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        # Core counts
        "txn_count_window":          len(window_txns),
        "cash_deposit_count":         len(cash_deposits),
        "unique_deposit_days":        unique_days,
        # Amount statistics
        "avg_deposit_amount":         round(avg_amount, 2),
        "std_deposit_amount":         round(std_amount, 2),
        "max_deposit_amount":         round(max(amounts), 2) if amounts else 0,
        "min_deposit_amount":         round(min(amounts), 2) if amounts else 0,
        # Threshold proximity
        "near_threshold_ratio":       near_thresh_ratio,
        "avg_as_pct_of_threshold":    round((avg_amount / REPORTING_THRESHOLD) * 100, 1),
        # Behavioural scores
        "burst_score":                round(burst_score, 4),
        "cash_txn_ratio":             round(cash_ratio, 4),
        "coefficient_of_variation":   round((std_amount / avg_amount) if avg_amount else 0, 4),
        # Meta
        "window_days":                WINDOW_DAYS,
        "reporting_threshold":        REPORTING_THRESHOLD,
        "composite_score":            composite,
        "sar_triggered":              composite >= SAR_TRIGGER_THRESHOLD,
    }

    return result