"""
testing/pipeline.py — Full LangGraph Pipeline Assembly
=======================================================
Assembles and runs the complete SAR agentic pipeline for testing.

Flow:
  Call 1:  Agent 1 (ingestion + ML classification)
           → Masking Agent (PII mask on structured_case)
  Call 2:  Agent 2 (planner)
           → Agent 3 (evidence extractor + cognitive flow)
           → [if requires_enrichment] Agent 4 (enrichment via MCP)
           → Agent 5 (SAR narrative)
           → Agent 6 (compliance judge)
           → [if failed + revisions < 3] loop back to Agent 5
           → END

Run:
    python testing/pipeline.py

Requires:
    VECTOR_DB_URL, BEDROCK_API_KEY (or GROQ_API_KEY for legacy mode) in agentic.env
    S3 creds if using s3_bucket input; otherwise set transactions_csv fallback
"""

import sys
import time
import logging
from pathlib import Path

# ── path setup ────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from langgraph.graph import StateGraph, END

from state import SARAgentState
from testing.nodes import (
    node_agent1,
    node_masking,
    node_agent2,
    node_agent3,
    node_agent4,
    node_agent5,
    node_agent6,
    route_after_agent1,
    route_after_agent2,
    route_after_agent6,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [pipeline] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("pipeline")


# ── Build graph ───────────────────────────────────────────────────────────────

def _node_with_delay(fn, delay: float = 1.5):
    """Wrap a node function with a post-execution delay to avoid Groq rate limits."""
    def wrapper(state):
        result = fn(state)
        time.sleep(delay)
        return result
    return wrapper


def _print_state_snapshot(label: str, state: dict):
    """Print a concise snapshot of the state after a node completes."""
    print(f"\n{'─'*60}")
    print(f"  STATE AFTER: {label}")
    print(f"{'─'*60}")
    # Always show these
    print(f"  case_id          : {state.get('case_id')}")
    print(f"  sar_worthy       : {state.get('sar_worthy')}")
    print(f"  typology         : {state.get('typology')}")
    print(f"  confidence_score : {state.get('confidence_score')}")
    print(f"  risk_score       : {state.get('risk_score')}")
    print(f"  requires_enrich  : {state.get('requires_enrichment')}")
    print(f"  revision_count   : {state.get('revision_count')}")
    print(f"  compliance_passed: {state.get('compliance_passed')}")
    print(f"  quality_score    : {state.get('quality_score')}")

    # Agent-specific fields
    plan = state.get("plan", {})
    if plan:
        print(f"  plan.priority    : {plan.get('priority')}")
        print(f"  plan.modules     : {plan.get('active_modules')}")

    rules = state.get("triggered_rules", [])
    if rules:
        print(f"  triggered_rules  : {len(rules)} rules fired")
        for r in rules[:3]:
            print(f"    [{r.get('rule_id')}] {r.get('severity')} — {r.get('description','')[:60]}")
        if len(rules) > 3:
            print(f"    ... +{len(rules)-3} more")

    qi = state.get("quantified_indicators", {})
    if qi:
        print(f"  quantified_indicators:")
        for k in ["transaction_count", "total_amount", "case_cv", "avg_velocity_score",
                  "flagged_txn_count", "has_fatf_exposure"]:
            if k in qi:
                print(f"    {k}: {qi[k]}")

    cef = state.get("cognitive_event_flow", {})
    if cef.get("fund_flow_summary"):
        print(f"  cognitive_flow.fund_flow: {cef['fund_flow_summary'][:100]}")

    enrichment = state.get("enrichment_data", {})
    if enrichment:
        print(f"  enrichment_data  : {list(enrichment.keys())}")

    draft = state.get("sar_draft", "")
    if draft:
        print(f"  sar_draft        : {len(draft)} chars")

    traces = state.get("reasoning_traces", [])
    if traces:
        a5 = [t for t in traces if "trace_id" in t]
        a6 = [t for t in traces if "agent" in t]
        print(f"  reasoning_traces : {len(a5)} agent5 + {len(a6)} agent6 entries")

    issues = state.get("compliance_issues", [])
    if issues:
        print(f"  compliance_issues: {len(issues)}")
        for i in issues[:2]:
            print(f"    {i[:80]}")

    errors = state.get("error_log", [])
    if errors:
        print(f"  error_log        : {len(errors)} entries")


def _node_with_delay_and_snapshot(fn, label: str, delay: float = 1.5):
    """Wrap a node with delay + state snapshot after execution."""
    def wrapper(state):
        result = fn(state)
        _print_state_snapshot(label, result)
        time.sleep(delay)
        return result
    return wrapper


def build_graph() -> StateGraph:
    graph = StateGraph(SARAgentState)

    graph.add_node("agent1",  _node_with_delay(node_agent1))
    graph.add_node("masking", _node_with_delay(node_masking))
    graph.add_node("agent2",  _node_with_delay(node_agent2))
    graph.add_node("agent3",  _node_with_delay(node_agent3))
    graph.add_node("agent4",  _node_with_delay(node_agent4))
    graph.add_node("agent5",  _node_with_delay(node_agent5))
    graph.add_node("agent6",  _node_with_delay(node_agent6))

    # Entry point
    graph.set_entry_point("agent1")

    # Agent 1 → masking (always) or END (non-SAR)
    graph.add_conditional_edges(
        "agent1",
        route_after_agent1,
        {"masking": "masking", "end": END},
    )

    # Masking → Agent 2 (always)
    graph.add_edge("masking", "agent2")

    # Agent 2 → Agent 4 (enrichment needed) or Agent 3 (skip enrichment)
    graph.add_conditional_edges(
        "agent2",
        route_after_agent2,
        {"enrichment": "agent4", "typology": "agent3"},
    )

    # Agent 4 → Agent 3 (always, enrichment feeds into evidence extraction)
    graph.add_edge("agent4", "agent3")

    # Agent 3 → Agent 5 (always)
    graph.add_edge("agent3", "agent5")

    # Agent 5 → Agent 6 (always)
    graph.add_edge("agent5", "agent6")

    # Agent 6 → Agent 5 (revision) or END (pass / max revisions)
    graph.add_conditional_edges(
        "agent6",
        route_after_agent6,
        {"revision": "agent5", "end": END},
    )

    return graph.compile()


# ── Run ───────────────────────────────────────────────────────────────────────

def run_pipeline(initial_state: dict) -> dict:
    """
    Run the full pipeline from an initial state dict.

    Minimum required fields for Call 1:
        case_id    : str
        s3_bucket  : str  (or leave '' and set transactions_csv for local dev)
        s3_prefix  : str

    Additional fields for Call 2 (backend populates before second invoke):
        structured_case : dict  with customer, accounts, transactions keys

    Returns the final state dict after all agents complete.
    """
    graph = build_graph()
    logger.info(f"Pipeline starting for case: {initial_state.get('case_id', 'UNKNOWN')}")
    final_state = graph.invoke(initial_state)
    logger.info(
        f"Pipeline complete | "
        f"SAR worthy: {final_state.get('sar_worthy')} | "
        f"Compliance passed: {final_state.get('compliance_passed')} | "
        f"Quality score: {final_state.get('quality_score', 0.0):.4f}"
    )
    return final_state


if __name__ == "__main__":
    import json as _json
    from testing.sample_state import SAMPLE_STATE
    result = run_pipeline(SAMPLE_STATE)

    SEP = "=" * 70

    print(f"\n{SEP}")
    print("RAW LLM OUTPUT (sar_draft)")
    print(SEP)
    sar_draft = result.get("sar_draft", "")
    if sar_draft:
        try:
            print(_json.dumps(_json.loads(sar_draft), indent=2, ensure_ascii=False))
        except Exception:
            print(sar_draft)
    else:
        print("(empty)")

    print(f"\n{SEP}")
    print("COGNITIVE EVENT FLOW")
    print(SEP)
    cef = result.get("cognitive_event_flow", {})
    print(_json.dumps(cef, indent=2, default=str, ensure_ascii=False) if cef else "(empty)")

    print(f"\n{SEP}")
    print("AGENT 3 — TRIGGERED RULES & QUANTIFIED INDICATORS")
    print(SEP)
    rules = result.get("triggered_rules", [])
    if rules:
        print(f"  Rules fired: {len(rules)}")
        for r in rules:
            print(f"  [{r.get('rule_id','?')}] {r.get('severity','?')} — {r.get('description','')}")
    else:
        print("  No rules triggered")

    qi = result.get("quantified_indicators", {})
    if qi:
        print(f"\n  Quantified indicators:")
        for k, v in qi.items():
            print(f"    {k:<40} {v}")
    else:
        print("\n  No quantified indicators")
