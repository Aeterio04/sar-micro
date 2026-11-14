# Agent 6 (Compliance Judge) - Interview Prep

## Quick Overview
**Two-stage evaluation architecture:**
1. **Stage 1:** Rule-based structural gatekeeper (fast, deterministic, NO LLM)
2. **Stage 2:** LLM-as-Judge (semantic evaluation with full context)

---

## STAGE 1: Rule-Based Checks (Lines 280-450)

### How It Works - NO NLP MODEL, Pure Regex + Keywords

**1. Structural Completeness (5W+How) - 25% weight**
- **Method:** Keyword matching + Regex patterns
- **Example for "WHO":**
  - Keywords: `["account", "customer", "subject", "holder", "client"]`
  - Regex: `r"\b(account\s*(no|number|#)?\.?\s*\w+|customer\s+id|name\s*:)"`
  - Checks if ANY keyword OR regex pattern matches in narrative
  - Score: 1.0 if found, 0.0 if missing

**2. Transaction Accuracy - 25% weight**
- **Method:** Numeric value matching (±10% tolerance)
- Extracts numbers from `quantified_indicators` dict
- Searches for those exact numbers in narrative text
- Example: If `avg_txn_amount=980000`, searches for "980000" in text
- Only checks meaningful numbers (≥1000)

**3. Typology Alignment - 20% weight**
- **Method:** Required keyword checklist per typology
- Example for "structuring": Must contain `["deposit", "threshold", "consistent", "INR 10"]`
- Score = (keywords_found / total_required_keywords)
- Uses simple `.lower()` and `in` string matching

**4. Language Compliance - 20% weight**
- **Method:** 16 prohibited regex patterns
- Scans for speculative language: `"may have"`, `"possibly"`, `"we believe"`, etc.
- Each violation = -0.12 penalty
- Score = max(0.0, 1.0 - violations × 0.12)

**5. Semantic Coherence - 10% weight**
- **Method:** Basic text statistics
- Checks: word_count ≥ 80, sentence_count ≥ 3
- Regex scan for contradictions: `"no suspicious"` in a SAR draft
- Penalties: too_short (-0.4), single_sentence (-0.2), contradiction (-0.5)

### Stage 1 Blocking Threshold
- If Stage 1 score < 0.40 → **Skip LLM entirely** (cost optimization)
- Draft is too broken for LLM to add value

---

## STAGE 2: LLM-as-Judge (Lines 452-750)

### What Gets Sent to LLM (Lines 452-600)

**System Prompt Includes:**
- Regulatory standards (PMLA Rule 12, FIU-IND guidelines, FATF Rec 20)
- Scoring rubric (5 dimensions with weights)
- JSON output schema

**User Prompt Includes:**
1. **Case Context:** typology, customer summary, quantified indicators, triggered rules
2. **Source Context Tree:** Ground truth from Agent 5 (what data was actually used)
3. **Typology Memory:** Required narrative elements + approved historical templates
4. **Stage 1 Issues:** Already detected problems
5. **SAR Narrative Prose:** The actual text to evaluate

### LLM Returns (Lines 700-750)
```json
{
  "dimension_scores": {
    "structural_completeness": 0.0-1.0,
    "transaction_accuracy": 0.0-1.0,
    "typology_alignment": 0.0-1.0,
    "language_compliance": 0.0-1.0,
    "semantic_coherence": 0.0-1.0
  },
  "issues": ["specific issue 1", "issue 2", ...],
  "revision_instructions": {
    "structural": "what to add/fix",
    "accuracy": "factual corrections",
    "typology": "typology-specific language",
    "language": "phrases to remove/replace",
    "coherence": "flow improvements"
  },
  "judge_reasoning": "2-3 sentence summary"
}
```

### Score Merging (Lines 752-780)
**Final score = 0.40 × Stage1 + 0.60 × Stage2**
- LLM carries more weight (has full context)
- If Stage 2 unavailable, uses Stage 1 only

---

## Validation: How We Know It's Correct

### 1. **Ground Truth Cross-Check**
- LLM receives `sar_context_tree` from Agent 5
- This contains the EXACT source data Agent 5 used
- LLM verifies narrative claims match source data
- Example: If narrative says "INR 980,000", LLM checks if that amount exists in context tree

### 2. **Regulatory Memory**
- Hardcoded mandatory elements from PMLA Rule 12, FIU-IND guidelines
- Approved narrative templates from historical SARs
- Per-typology required elements (e.g., "structuring" must mention "threshold", "deposit", "CTR")

### 3. **Two-Stage Validation**
- Stage 1 catches obvious structural failures (deterministic, no false positives)
- Stage 2 provides semantic validation with full context
- If they disagree, Stage 2 (LLM) carries 60% weight

### 4. **Reasoning Traces**
- Every check logged with: dimension, rule_ref, passed/failed
- Full audit trail: `reasoning_traces` accumulates across revisions
- Includes: element_scores, lang_violations, stage1_traces, judge_reasoning

### 5. **Revision Loop Feedback**
- If Agent 6 fails a draft, it provides specific `revision_instructions`
- Agent 5 addresses ONLY those issues
- Agent 6 re-evaluates → validates fixes worked
- Max 1 revision to prevent infinite loops

---

## What You DIDN'T Implement (Be Honest)

### ❌ Golden Agent Structure
**What you described:** Compare against a "golden case" to find differences/flaws

**What you actually have:** 
- Approved narrative templates (historical examples) in `APPROVED_NARRATIVE_PATTERNS`
- These are shown to LLM as style references, NOT used for diff comparison
- No automated diff/comparison logic

**Why it's still valid:**
- LLM sees approved templates in prompt → learns the style
- Regulatory memory provides the "golden standard" (PMLA rules, FIU-IND guidelines)
- This is implicit golden reference, not explicit diff

---

## Interview Talking Points

### "How does Stage 1 work?"
> "Stage 1 is pure deterministic logic—no NLP model. We use regex patterns and keyword matching to check the 5W+How elements. For example, to verify the WHO element, we search for keywords like 'account', 'customer', 'subject' and also run a regex pattern to catch account numbers. Each element gets a binary score: 1.0 if found, 0.0 if missing. We also scan for 16 prohibited language patterns using regex—things like 'may have', 'possibly', 'we believe'—which are banned under FIU-IND guidelines. This stage is fast and cheap, and if the score is below 0.40, we skip the LLM entirely to save costs."

### "How does the LLM judge work?"
> "Stage 2 sends the narrative plus full case context to the LLM. Critically, we include the source context tree from Agent 5—this is the ground truth data that was used to generate the narrative. The LLM cross-checks that narrative claims match the source data. For example, if the narrative says 'INR 980,000', the LLM verifies that amount exists in the quantified indicators. We also inject regulatory memory—PMLA Rule 12 requirements, approved narrative templates from historical SARs, and typology-specific required elements. The LLM returns structured JSON with per-dimension scores and specific revision instructions."

### "How do you validate correctness?"
> "Three layers: First, ground truth cross-check—the LLM receives the exact source data Agent 5 used, so it can verify factual accuracy. Second, regulatory memory—we hardcode mandatory elements from PMLA and FIU-IND guidelines, so the LLM knows what's legally required. Third, reasoning traces—every check is logged with rule references and pass/fail status, creating a full audit trail. If a draft fails, we provide specific revision instructions to Agent 5, then re-evaluate to confirm the fixes worked. The two-stage architecture also provides redundancy—if Stage 1 and Stage 2 disagree, we weight Stage 2 at 60% since it has full context."

### "What about the golden agent structure?"
> "We use approved narrative templates from historical SARs as style references—the LLM sees these in the prompt to learn the expected tone and structure. We also have regulatory memory that defines the 'golden standard'—PMLA rules, FIU-IND guidelines, per-typology required elements. So while we don't do an explicit diff comparison against a single golden case, we're implicitly comparing against regulatory standards and approved patterns. The LLM learns what good looks like from these references."

---

## Key Numbers to Remember
- **Pass threshold:** 0.60 (quality_score ≥ 0.60 → approved)
- **Stage 1 block threshold:** 0.40 (below this → skip LLM)
- **Max revisions:** 1 (prevents infinite loops)
- **Rubric weights:** Structural 25%, Accuracy 25%, Typology 20%, Language 20%, Coherence 10%
- **Score merge:** 40% Stage1 + 60% Stage2 (LLM carries more weight)

---

## If They Ask: "What Would You Improve?"

1. **Golden agent diff:** Implement explicit comparison against approved SARs using semantic similarity (embeddings)
2. **Adaptive thresholds:** Adjust pass threshold based on typology severity (higher for TBML, lower for structuring)
3. **Explainability:** Add SHAP/LIME to explain why specific dimension scores were assigned
4. **Feedback loop:** Track which issues Agent 5 successfully fixes vs. recurring failures → retrain Agent 5 prompt
5. **Regulatory updates:** Automate ingestion of new FIU-IND guidelines / FATF updates into memory
