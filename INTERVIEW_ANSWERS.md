e, slow).

**What LLMs Can't Do:**
- LLMs can't reliably compute statistical features like coefficient of variation (CV), z-scores, or velocity metrics from raw transaction lists
- LLMs hallucinate numbers when asked to aggregate 50+ transactions
- LLMs cost 100x more per inference

**Hybrid Approach**: XGBoost for classification, LLMs for narrative generation (where creativity is needed).

---

oost provides feature importance scores. We can show analysts "this case was flagged because of high velocity_score (0.85) and FATF exposure (0.70)". LLMs are black boxes.

5. **Regulatory Compliance**: Financial regulators (RBI, FATF) require explainable AI for compliance decisions. XGBoost's SHAP values satisfy this; LLM reasoning traces don't.

6. **Training on Historical Data**: We trained on 1000+ historical SAR cases with known outcomes. LLMs can't learn from proprietary case data without fine-tuning (expensivure LLM approach wouldn't?

**XGBoost Advantages:**

1. **Cost Gate**: Agent 1 filters 40% of non-SAR cases BEFORE any LLM calls. At ~$0.15/case with LLMs vs $0.001/case for ML inference, this saves ~$0.06 per filtered case.

2. **Deterministic**: XGBoost produces the same classification for the same input every time (temperature=0 equivalent). LLMs have inherent randomness even at low temperature.

3. **Speed**: ML inference takes 2-5 seconds vs 10-20 seconds for LLM-based classification.

4. **Explainability**: XGB`sar_worthy`, `typology`, `risk_score`
- Agent 2 reads those fields, writes: `plan`, `requires_enrichment`
- Agent 3 reads `typology` + `structured_case`, writes: `triggered_rules`, `quantified_indicators`
- Agent 5 reads ALL upstream outputs, writes: `sar_draft`
- Agent 6 reads `sar_draft`, writes: `compliance_passed`, `quality_score`

**No explicit handoff code** — LangGraph handles state propagation automatically.

---

## 33. Why XGBoost for pre-classification specifically? What did it let you do that a pt_evidence(case_id, typology, transactions, customer)
    
    # WRITE to state (only updated fields)
    return {
        'triggered_rules': result['triggered_rules'],
        'quantified_indicators': result['quantified_indicators'],
        'cognitive_event_flow': result['cognitive_event_flow'],
        'error_log': errors,  # Accumulates via operator.add
    }
```

**LangGraph merges** the returned dict into the shared state, then passes the updated state to the next agent.

**Actual Flow:**
- Agent 1 writes: what does that handoff actually look like?

**State Handoff Mechanism:**

Each agent is a Python function that receives the entire `SARAgentState` dict and returns a dict with ONLY the fields it wants to update.

**Example from Agent 3:**
```python
def run_agent3(state: dict) -> dict:
    # READ from state
    case_id = state.get('case_id')
    typology = state.get('typology')  # Written by Agent 1
    transactions = state.get('structured_case', {}).get('transactions', [])
    
    # PROCESS
    result = extrac. **State Accumulation**: Fields like `triggered_rules` and `error_log` use `operator.add` annotation to accumulate across agents rather than overwrite.

4. **Visualization & Debugging**: LangGraph provides built-in tools to visualize the agent graph and inspect state at each node.

**In our system**: We use `StateGraph` with 7 nodes (Agents 1-6 + routing logic) and conditional edges that create a revision loop between Agent 5 and Agent 6.

---

## 32. How do agents in your pipeline pass state to each other — te`) that persists across all agent nodes, allowing each agent to read from and write to shared state. Sequential chains pass outputs linearly without shared state.

2. **Conditional Routing**: LangGraph supports conditional edges that enable intelligent branching:
   - After Agent 1: If `sar_worthy = False` → END (no LLM calls)
   - After Agent 2: If `requires_enrichment = True` → Agent 4, else → Agent 3
   - After Agent 6: If `compliance_passed = False` AND `revision_count < 1` → Agent 5 (revision loop)

3angGraph uses a `TypedDict` (`SARAgentStaiffer from a simple sequential LLM chain?

**LangGraph** is a state management and orchestration framework built on top of LangChain that enables complex agent workflows with conditional routing and state accumulation.

**Key Differences from Sequential Chains:**

1. **State Management**: Lers

## 31. What is LangGraph and how does it drview Answ# SAR Generator - Technical Inte