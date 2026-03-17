"""
rule_engines/__init__.py
========================
Central dispatcher for all SAR typology rule engines.

Agent 3 imports ONLY from here — it never imports individual engine files
directly. This keeps the routing logic in one place and makes adding
new typologies a one-line change.

Usage in Agent 3:
─────────────────
    from rule_engines import run_rule_engine

    result = run_rule_engine(
        typology       = state["typology"],
        structured_case = state["structured_case"]
    )

    # Write back to state
    return {
        "triggered_rules":        result.triggered_rules,
        "quantified_indicators":  result.quantified_indicators,
    }
"""

from rule_engines.typology_1_structuring    import run_structuring_rules,     RuleEngineResult
from rule_engines.typology_2_rapid_movement import run_rapid_movement_rules
from rule_engines.typology_3_funnel_account import run_funnel_account_rules
from rule_engines.typology_4_tbml           import run_tbml_rules
from rule_engines.typology_5_shell_company  import run_shell_company_rules
from rule_engines.typology_6_round_tripping import run_round_tripping_rules


# ─────────────────────────────────────────────
# Typology → engine function map
# Keys must match exactly what Agent 1 (classifier) puts in state["typology"]
# ─────────────────────────────────────────────
RULE_ENGINE_MAP = {
    "Structuring":    run_structuring_rules,
    "Rapid Movement": run_rapid_movement_rules,
    "Funnel Account": run_funnel_account_rules,
    "TBML":           run_tbml_rules,
    "Shell Company":  run_shell_company_rules,
    "Round Tripping": run_round_tripping_rules,
}


def run_rule_engine(typology: str, structured_case: dict) -> RuleEngineResult:
    """
    Dispatcher — selects and runs the correct rule engine for the given typology.

    Parameters
    ----------
    typology        : str   — must match a key in RULE_ENGINE_MAP
    structured_case : dict  — the full structured_case from state

    Returns
    -------
    RuleEngineResult
        .triggered_rules        list[dict]
        .quantified_indicators  dict
        .composite_score        float (0–100)
        .typology               str

    Raises
    ------
    ValueError  if typology has no registered engine
    """
    engine_fn = RULE_ENGINE_MAP.get(typology)

    if engine_fn is None:
        available = list(RULE_ENGINE_MAP.keys())
        raise ValueError(
            f"No rule engine registered for typology: '{typology}'. "
            f"Available: {available}"
        )

    return engine_fn(structured_case)


__all__ = ["run_rule_engine", "RuleEngineResult", "RULE_ENGINE_MAP"]