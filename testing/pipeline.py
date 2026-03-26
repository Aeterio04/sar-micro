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
    VECTOR_DB_URL, GROQ_API_KEY (or AWS creds for prod) in agentic.env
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
    from testing.sample_state import SAMPLE_STATE
    result = run_pipeline(SAMPLE_STATE)

    print("\n" + "=" * 60)
    print("PIPELINE RESULT")
    print("=" * 60)
    print(f"  SAR Worthy        : {result.get('sar_worthy')}")
    print(f"  Typology          : {result.get('typology')}")
    print(f"  Confidence        : {result.get('confidence_score')}")
    print(f"  Risk Score        : {result.get('risk_score')}")
    print(f"  Compliance Passed : {result.get('compliance_passed')}")
    print(f"  Quality Score     : {result.get('quality_score', 0.0):.4f}")
    print(f"  Revision Count    : {result.get('revision_count', 0)}")
    print(f"  Rules Triggered   : {len(result.get('triggered_rules', []))}")
    print(f"  Trace Entries     : {len(result.get('reasoning_traces', []))}")
    print(f"  Errors            : {len(result.get('error_log', []))}")

    if result.get("sar_draft"):
        print("\n  SAR DRAFT:")
        print("  " + result["sar_draft"].replace("\n", "\n  "))

    traces = result.get("reasoning_traces", [])
    # Agent 6 appends its own trace entry — filter to only Agent 5 trace dicts
    # (those have trace_id keys, Agent 6 entries have 'agent' key)
    a5_traces = [t for t in traces if "trace_id" in t]
    print(f"\n  REASONING TRACES ({len(a5_traces)} entries):")
    if a5_traces:
        for t in a5_traces:
            print(f"    [{t.get('trace_id')}] {t.get('narrative_claim','')[:80]}")
            print(f"           rule={t.get('rule_id')} | ref={t.get('regulatory_ref','N/A')[:50]}")
            print(f"           data={t.get('source_data_field','')[:80]}")
            print(f"           severity={t.get('severity')} | confidence={t.get('confidence')}")
    else:
        print("    (none — LLM did not return traces or parse failed)")

    cef = result.get("cognitive_event_flow", {})
    if cef:
        print("\n  COGNITIVE EVENT FLOW:")
        print(f"    Fund Flow Summary : {cef.get('fund_flow_summary', '')}")
        print(f"    Analyst Hypothesis: {cef.get('analyst_hypothesis', '')}")
        risk = cef.get("risk_summary", {})
        if risk:
            print(f"    Primary Concern   : {risk.get('primary_concern', '')}")
            print(f"    Confidence        : {risk.get('confidence', '')}")
            evidence = risk.get("supporting_evidence", [])
            if evidence:
                print("    Supporting Evidence:")
                for e in evidence:
                    print(f"      - {e}")
        events = cef.get("event_sequence", [])
        if events:
            print(f"    Event Sequence ({len(events)} steps):")
            for ev in events:
                print(f"      [{ev.get('date', '?')}] {ev.get('description', '')} — {ev.get('significance', '')}")
        anomalies = cef.get("key_anomalies", [])
        if anomalies:
            print("    Key Anomalies:")
            for a in anomalies:
                print(f"      - {a}")

    if result.get("error_log"):
        print("\n  ERRORS:")
        for err in result["error_log"]:
            print(f"    {err}")
