"""
Rule Engine — Typology 2: Rapid Movement / Layering
====================================================
Detects funds that enter an account and exit almost immediately through
multiple counterparties, obscuring the origin of illicit money.

The criminal logic:  dirty money can't afford to sit still.
The statistical signature: near-zero dwell time + high counterparty spread + 
                           high exit ratio + deep transaction chains.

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
WINDOW_DAYS               = 30
SAR_TRIGGER_THRESHOLD     = 65

# Rule weights
W_TIME_TO_OUTBOUND        = 30    # Speed of exit — most powerful signal
W_FUND_EXIT_RATIO         = 25    # What fraction of inflows leave
W_BURST_SCORE             = 20    # Are outflows happening in bursts
W_DISTINCT_COUNTERPARTIES = 15    # How many recipients
W_FAN_OUT_RATIO           = 10    # 1 inbound → many outbounds

# Thresholds
EXIT_RATIO_THRESHOLD      = 0.80  # 80%+ of money leaving is suspicious
BURST_THRESHOLD           = 0.75
COUNTERPARTY_THRESHOLD    = 4     # ≥4 unique recipients in 30 days
FAN_OUT_THRESHOLD         = 3.0   # outbounds ÷ inbounds ≥ 3
RAPID_EXIT_HOURS          = 24    # money leaving in under 24 hours


# ─────────────────────────────────────────────
# Output contract
# ─────────────────────────────────────────────
@dataclass
class RuleEngineResult:
    triggered_rules:       list[dict] = field(default_factory=list)
    quantified_indicators: dict       = field(default_factory=dict)
    composite_score:       float      = 0.0
    typology:              str        = "Rapid Movement"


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
    """Split transactions into inbound (IN) and outbound (OUT) lists."""
    inbound  = [t for t in transactions if str(t.get("direction", "")).upper() == "IN"]
    outbound = [t for t in transactions if str(t.get("direction", "")).upper() == "OUT"]
    return inbound, outbound


def _compute_time_to_first_outbound(
    inbound: list[dict],
    outbound: list[dict]
) -> Optional[float]:
    """
    For each inbound transaction, find the nearest subsequent outbound transaction
    and measure the gap in hours.

    Returns the AVERAGE of these gaps across all inbound transactions,
    or None if there are no outbound transactions.

    Why average not minimum:
        Minimum would be gamed by a single fast transfer.
        Average tells us the systematic behaviour of the account.
    """
    if not inbound or not outbound:
        return None

    outbound_sorted = sorted(outbound, key=_parse_txn_datetime)
    outbound_times  = [_parse_txn_datetime(t) for t in outbound_sorted]

    gaps = []
    for txn_in in inbound:
        t_in = _parse_txn_datetime(txn_in)
        # Find the first outbound that happened AFTER this inbound
        subsequent = [ot for ot in outbound_times if ot > t_in]
        if subsequent:
            gap_hours = (min(subsequent) - t_in).total_seconds() / 3600
            gaps.append(gap_hours)

    return round(mean(gaps), 2) if gaps else None


def _compute_fund_exit_ratio(inbound: list[dict], outbound: list[dict]) -> float:
    """
    Total outbound volume ÷ Total inbound volume.

    Interpretation:
        0.00 = nothing leaving   (savings behaviour)
        0.50 = half leaving      (normal current account)
        0.80+ = almost all leaving (layering behaviour)
        >1.0 = more leaving than coming in (drawing on prior balance — still suspicious)
    """
    total_in  = sum(float(t.get("amount", 0)) for t in inbound)
    total_out = sum(float(t.get("amount", 0)) for t in outbound)
    if total_in == 0:
        return 0.0
    return round(total_out / total_in, 4)


def _compute_fan_out_ratio(inbound: list[dict], outbound: list[dict]) -> float:
    """
    Number of outbound transactions ÷ Number of inbound transactions.

    Classic layering signature: 1 large inbound → many small outbounds.
    Fan-out ratio ≥ 3 is a strong structural indicator.
    """
    if not inbound:
        return 0.0
    return round(len(outbound) / len(inbound), 4)


def _compute_burst_score(transactions: list[dict]) -> float:
    """
    Measures temporal clustering in OUTBOUND transactions specifically.
    Layerers move money in bursts — a rapid sequence of transfers — not evenly.
    See typology_1_structuring.py _compute_burst_score for algorithm.
    """
    outbound = [t for t in transactions if str(t.get("direction","")).upper() == "OUT"]
    if len(outbound) < 2:
        return 0.0

    sorted_out = sorted(outbound, key=_parse_txn_datetime)
    times      = [_parse_txn_datetime(t) for t in sorted_out]
    gaps       = [(times[i+1]-times[i]).total_seconds()/3600 for i in range(len(times)-1)]

    if not gaps:
        return 0.0
    avg_gap = mean(gaps)
    if avg_gap == 0:
        return 1.0

    from statistics import stdev as _stdev
    std_gap = _stdev(gaps) if len(gaps) > 1 else 0.0
    return round(max(0.0, min(1.0, 1 - (std_gap / avg_gap))), 4)


def _count_distinct_counterparties(outbound: list[dict]) -> int:
    """
    Count unique counterparty_account values in outbound transactions.

    Using counterparty_account (account number string) rather than
    counterparty_id (FK to counterparty_risk) because not all counterparties
    will have a corresponding counterparty_risk row yet.
    Falls back to counterparty_name if account is missing.
    """
    seen = set()
    for t in outbound:
        key = t.get("counterparty_account") or t.get("counterparty_name") or t.get("counterparty_id")
        if key:
            seen.add(str(key).strip().upper())
    return len(seen)


def _compute_avg_holding_period(inbound: list[dict], outbound: list[dict]) -> Optional[float]:
    """
    Average dwell time: for each inbound txn, find the next outbound
    and compute how long the money 'sat' before moving.

    A near-zero average holding period is the purest layering signal.
    Returns days (float) for readability in the SAR narrative.
    """
    gap_hours = _compute_time_to_first_outbound(inbound, outbound)
    if gap_hours is None:
        return None
    return round(gap_hours / 24, 2)


# ─────────────────────────────────────────────
# Rule evaluators
# ─────────────────────────────────────────────
def _rule_time_to_outbound(avg_exit_hours: Optional[float], rules: list[dict]) -> int:
    """
    RAPID-001 | Money exits within 24 hours of arriving
    ──────────────────────────────────────────────────────
    Why: Legitimate funds have a natural dwell time — salary stays until
         rent is due, business receipts fund payroll next week.
         Laundered money exits in hours because delay creates exposure.
    Source: computed from transactions, OR behavioural_aggregates.time_to_first_outbound
    """
    if avg_exit_hours is None:
        rules.append({
            "rule_id": "RAPID-001", "description": "Insufficient data for exit time calculation",
            "severity": 0.0, "triggered": False, "value": None, "threshold": RAPID_EXIT_HOURS
        })
        return 0

    triggered = avg_exit_hours < RAPID_EXIT_HOURS
    rules.append({
        "rule_id":     "RAPID-001",
        "description": (
            f"Avg time to first outbound: {avg_exit_hours:.1f} hrs "
            f"(threshold: < {RAPID_EXIT_HOURS} hrs)"
        ),
        "severity":    round(W_TIME_TO_OUTBOUND / 100, 2),
        "triggered":   triggered,
        "value":       avg_exit_hours,
        "threshold":   RAPID_EXIT_HOURS,
    })
    return W_TIME_TO_OUTBOUND if triggered else 0


def _rule_fund_exit_ratio(exit_ratio: float, rules: list[dict]) -> int:
    """
    RAPID-002 | ≥80% of inbound funds exit the account
    ─────────────────────────────────────────────────────
    Why: An account retaining only 20% or less of what it receives
         is not operating as a normal bank account — it's a pass-through.
    Source: computed here, or behavioural_aggregates.fund_exit_ratio
    """
    triggered = exit_ratio >= EXIT_RATIO_THRESHOLD
    rules.append({
        "rule_id":     "RAPID-002",
        "description": f"Fund exit ratio: {exit_ratio:.1%} (threshold: ≥ {EXIT_RATIO_THRESHOLD:.0%})",
        "severity":    round(W_FUND_EXIT_RATIO / 100, 2),
        "triggered":   triggered,
        "value":       exit_ratio,
        "threshold":   EXIT_RATIO_THRESHOLD,
    })
    return W_FUND_EXIT_RATIO if triggered else 0


def _rule_burst_score(burst: float, rules: list[dict]) -> int:
    """
    RAPID-003 | Outbound transactions are temporally clustered (bursty)
    ────────────────────────────────────────────────────────────────────
    Why: Layerers don't slowly trickle money out — they execute rapid
         sequences of transfers, then go quiet. This creates a distinct
         burst pattern in the outbound transaction timeline.
    Source: computed or from behavioural_aggregates.burst_score
    """
    triggered = burst > BURST_THRESHOLD
    rules.append({
        "rule_id":     "RAPID-003",
        "description": f"Outbound burst score: {burst:.3f} (threshold: > {BURST_THRESHOLD})",
        "severity":    round(W_BURST_SCORE / 100, 2),
        "triggered":   triggered,
        "value":       burst,
        "threshold":   BURST_THRESHOLD,
    })
    return W_BURST_SCORE if triggered else 0


def _rule_distinct_counterparties(cp_count: int, rules: list[dict]) -> int:
    """
    RAPID-004 | ≥4 unique recipients in 30-day window
    ───────────────────────────────────────────────────
    Why: Layering spreads funds across many recipients to break the audit
         trail. A single person legitimately pays the same small set of
         counterparties (landlord, utilities, family). Multiple new
         recipients is a layering tell.
    Source: computed or from behavioural_aggregates.unique_counterparties
    """
    triggered = cp_count >= COUNTERPARTY_THRESHOLD
    rules.append({
        "rule_id":     "RAPID-004",
        "description": (
            f"{cp_count} distinct outbound counterparties in {WINDOW_DAYS}-day window "
            f"(threshold: ≥ {COUNTERPARTY_THRESHOLD})"
        ),
        "severity":    round(W_DISTINCT_COUNTERPARTIES / 100, 2),
        "triggered":   triggered,
        "value":       cp_count,
        "threshold":   COUNTERPARTY_THRESHOLD,
    })
    return W_DISTINCT_COUNTERPARTIES if triggered else 0


def _rule_fan_out_ratio(fan_out: float, rules: list[dict]) -> int:
    """
    RAPID-005 | Many outbound txns per inbound txn (fan-out)
    ──────────────────────────────────────────────────────────
    Why: Classic layering pattern: one large deposit splits into many
         smaller transfers. A fan-out ratio ≥ 3 means for every 1 inbound
         transaction there are 3+ outbound ones — structural fragmentation.
    """
    triggered = fan_out >= FAN_OUT_THRESHOLD
    rules.append({
        "rule_id":     "RAPID-005",
        "description": (
            f"Fan-out ratio: {fan_out:.2f}x (outbounds ÷ inbounds) "
            f"(threshold: ≥ {FAN_OUT_THRESHOLD}x)"
        ),
        "severity":    round(W_FAN_OUT_RATIO / 100, 2),
        "triggered":   triggered,
        "value":       fan_out,
        "threshold":   FAN_OUT_THRESHOLD,
    })
    return W_FAN_OUT_RATIO if triggered else 0


# ─────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────
def run_rapid_movement_rules(structured_case: dict) -> RuleEngineResult:
    """
    Entry point called by Agent 3.

    Parameters
    ----------
    structured_case : dict
        Keys: "customer"               → dict  (customers table row)
              "accounts"               → list  (accounts table rows)
              "transactions"           → list  (transactions table rows)
              "behavioural_aggregates" → dict  (customer_behavioural_aggregates row)
    """
    transactions : list[dict] = structured_case.get("transactions", [])
    agg          : dict       = structured_case.get("behavioural_aggregates", {})
    result                    = RuleEngineResult()

    # ── 1. Filter to analysis window ──────────────────────────────
    window_txns      = _filter_window(transactions, days=WINDOW_DAYS)
    inbound, outbound = _split_directions(window_txns)

    # ── 2. Compute statistics ──────────────────────────────────────
    # Prefer pre-computed aggregates; fall back to raw computation
    # time_to_first_outbound is stored in hours in the aggregates table
    stored_exit_time = agg.get("time_to_first_outbound")
    avg_exit_hours   = (
        float(stored_exit_time) if stored_exit_time is not None
        else _compute_time_to_first_outbound(inbound, outbound)
    )

    stored_exit_ratio = agg.get("fund_exit_ratio")
    exit_ratio        = (
        float(stored_exit_ratio) if stored_exit_ratio is not None
        else _compute_fund_exit_ratio(inbound, outbound)
    )

    stored_burst  = agg.get("burst_score")
    burst_score   = (
        float(stored_burst) if stored_burst is not None
        else _compute_burst_score(window_txns)
    )

    stored_cp_count   = agg.get("unique_counterparties")
    counterparty_count = (
        int(stored_cp_count) if stored_cp_count is not None
        else _count_distinct_counterparties(outbound)
    )

    fan_out = _compute_fan_out_ratio(inbound, outbound)
    holding_period_days = _compute_avg_holding_period(inbound, outbound)

    # ── 3. Evaluate rules ──────────────────────────────────────────
    score = 0
    rules = []

    score += _rule_time_to_outbound(avg_exit_hours, rules)
    score += _rule_fund_exit_ratio(exit_ratio, rules)
    score += _rule_burst_score(burst_score, rules)
    score += _rule_distinct_counterparties(counterparty_count, rules)
    score += _rule_fan_out_ratio(fan_out, rules)

    composite = min(float(score), 100.0)

    # ── 4. Build quantified_indicators ────────────────────────────
    total_in  = sum(float(t.get("amount", 0)) for t in inbound)
    total_out = sum(float(t.get("amount", 0)) for t in outbound)

    result.triggered_rules = rules
    result.composite_score = composite
    result.quantified_indicators = {
        # Volume
        "total_txn_count":            len(window_txns),
        "inbound_txn_count":          len(inbound),
        "outbound_txn_count":         len(outbound),
        "total_inbound_amount":       round(total_in, 2),
        "total_outbound_amount":      round(total_out, 2),
        # Speed
        "avg_exit_hours":             avg_exit_hours,
        "avg_holding_period_days":    holding_period_days,
        # Ratios
        "fund_exit_ratio":            exit_ratio,
        "fan_out_ratio":              fan_out,
        # Counterparty spread
        "distinct_counterparties":    counterparty_count,
        "counterparty_diversity":     float(agg.get("counterparty_diversity", 0) or 0),
        # Temporal clustering
        "burst_score":                round(burst_score, 4),
        # Meta
        "window_days":                WINDOW_DAYS,
        "composite_score":            composite,
        "sar_triggered":              composite >= SAR_TRIGGER_THRESHOLD,
    }

    return result