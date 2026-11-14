# SAR Generator - Agentic System Workflow Documentation

## System Overview
This is a 7-agent pipeline for automated Suspicious Activity Report (SAR) generation for Anti-Money Laundering (AML) compliance. The system processes financial transaction data, identifies suspicious patterns, and generates regulatory-compliant SAR narratives.

---

## Pipeline Architecture

```
Input (S3/Local) → Agent 1 → Agent 2 → Agent 3 → Agent 4 → Agent 5 → Agent 6 → Agent 7 (Human Review)
                                              ↓                    ↑
                                         (Enrichment)         (Revision Loop)
                                              ↓                    ↑
                                         Masking Agent    ←────────┘
```

---

## Agent Breakdown

### **Agent 1: Case Intake & Structuring (Ingestion Agent)**

**Primary Function:** ML-based case classification and SAR worthiness determination

**Input Sources:**
- S3 bucket (production) or local directory (dev/testing)
- 4 required files:
  - `account_transactions.csv`
  - `transaction_alerts.csv`
  - `customer_kyc.json`
  - `case_management.json`

**Processing:**
1. Downloads files from S3 or reads from local directory
2. Calls existing ML pipeline (`pipeline.run_pipeline()`)
3. Performs feature extraction and classification
4. Determines SAR worthiness using trained XGBoost model

**Output to State:**
- `sar_worthy` (boolean) - If False, pipeline exits immediately
- `confidence_score` (float 0-1)
- `typology` (string) - e.g., "Structuring", "Rapid Movement of Funds", "TBML"
- `risk_score` (float 0-1)
- `error_log` (list of error messages)

**Key Decision:** 
- If `sar_worthy = False` → Pipeline ends (no LLM calls made)
- If `sar_worthy = True` → Continue to Agent 2

**Technology:** Pure Python + ML (XGBoost), no LLM

---


### **Agent 2: Planning & Orchestration (Planner Agent)**

**Primary Function:** Intelligent routing and analysis module selection based on case characteristics

**Input from State:**
- `case_id`, `typology`, `confidence_score`, `risk_score`
- `structured_case` (customer KYC + account details + transaction summary)

**Processing:**
1. Builds compact case summary (avoids token bloat)
2. Constructs LLM prompt with case context
3. Calls LLM (Groq in dev, Bedrock in prod) with temperature=0.0 for deterministic routing
4. Parses JSON response into routing plan
5. Falls back to rule-based plan if LLM fails

**Output to State:**
- `plan` (dict):
  - `active_modules` - List of analysis modules for Agent 3 (e.g., ["structuring_analysis", "velocity_analysis"])
  - `priority` - "HIGH" / "MEDIUM" / "LOW"
  - `requires_enrichment` - Boolean flag for Agent 4
  - `rationale` - One-sentence explanation for audit trail

**Valid Analysis Modules:**
- `structuring_analysis`
- `velocity_analysis`
- `network_analysis`
- `international_analysis`
- `kyc_escalation`
- `account_behaviour_analysis` (always included as baseline)

**Routing Decision:**
- If `requires_enrichment = True` → Route to Agent 4 first
- If `requires_enrichment = False` → Route directly to Agent 3

**Fallback Logic:** If LLM fails, uses deterministic rules based on:
- Typology-to-module mapping
- Risk score thresholds
- PEP flags, international transactions, previous SARs

**Technology:** LangChain + LLM (Groq/Bedrock)

---

### **Agent 3: Typology-Level Evidence Analyzer**

**Primary Function:** Rule-based evidence extraction + LLM cognitive event flow generation

**Input from State:**
- `case_id`, `typology`
- `structured_case.transactions` (list of transaction dicts)
- `structured_case.customer` (KYC data)

**Processing - Stage 1 (Rule-Based):**
1. Computes case-level aggregate statistics (mean, std, CV, velocity)
2. Builds transaction context for each transaction (33 features)
3. Runs rule checks against 8 predefined rules:
   - **R-STR-01:** THRESHOLD_STRUCTURING (900K-1M band)
   - **R-STR-02:** CONSISTENT_SUB_THRESHOLD (CV < 0.15)
   - **R-HVT-01:** HIGH_VELOCITY_WIRE (velocity > 0.75)
   - **R-HVT-02:** RAPID_OUTBOUND_EXIT (tight time gap)
   - **R-LYR-01:** MULTI_HOP_TRANSFER (internal/RTGS)
   - **R-IWT-01:** INTL_WIRE_TRANSFER (cross-border)
   - **R-TBM-01:** ROUND_AMOUNT_INTL (100K round amounts)
   - **R-IWT-02:** FATF_JURISDICTION_WIRE (FATF risk > 0.50)
4. Checks 7 threshold breaches (CTR, FATF blacklist, etc.)
5. Generates per-transaction anomaly indicators

**Processing - Stage 2 (LLM Cognitive Flow):**
1. Builds compact summary of triggered rules + quantified indicators
2. Calls LLM to generate cognitive event flow
3. Parses structured JSON response

**Output to State:**
- `triggered_rules` (list of dicts) - Each with rule_id, severity, description
- `quantified_indicators` (dict) - Flat stats like transaction_count, avg_amount, case_cv, etc.
- `cognitive_event_flow` (dict):
  - `event_sequence` - Chronological narrative of suspicious events
  - `fund_flow_summary` - Money movement description
  - `key_anomalies` - List of red flags
  - `analyst_hypothesis` - Why this is suspicious
  - `risk_summary` - Primary concern + supporting evidence

**Reference Data:**
- FATF blacklist/greylist (October 2024)
- FATF risk scores by country
- PMLA Rule 3 thresholds
- RBI KYC guidelines

**Technology:** Pure Python (rule engine) + LangChain + LLM (cognitive flow)

---


### **Agent 4: Enrichment Agent + Case Strength Scorer**

**Primary Function:** External intelligence gathering via MCP Gateway + ML-based case strength scoring

**Two Main Jobs:**

#### **Job 1: ML Case Strength Scoring**
- Takes 33 engineered features from case data
- Runs through XGBoost classifier (WEAK/MEDIUM/STRONG)
- Runs through Random Forest for 0-1 priority score
- Falls back to weighted rule-based scoring if model unavailable

**Outputs:**
- `strength_label` - "WEAK" / "MEDIUM" / "STRONG"
- `strength_probabilities` - Confidence distribution
- `priority_score` - 0-1 float
- `recommended_priority` - Filing recommendation
- `score_breakdown` - What drove the score

#### **Job 2: External Enrichment (via MCP Gateway)**

**MCP (Model Context Protocol):**
- Secure gateway for all external API calls
- Validates hosts against allowlist
- Rate-limits requests
- Writes tamper-evident audit log (JSONL)
- All calls logged with: timestamp, source, entity, url_hash, status, latency_ms

**Four Intelligence Sources:**

1. **Sanctions Screening**
   - OpenSanctions API (OFAC, EU, UN, HMT)
   - FATF blacklist/greylist
   - RBI caution list
   - Returns: sanctions_hits with match details

2. **Negative News**
   - GNews API (production with API key)
   - Simulated realistic articles (dev mode)
   - Entity-specific news with different angles per entity
   - Returns: adverse_news with articles, sources, risk keywords

3. **Regulatory Advisories**
   - FATF advisories (October 2024)
   - FIU-IND typology reports
   - FinCEN alerts
   - RBI/MCA compliance notices
   - Matched by typology AND/OR country
   - Returns: regulatory_flags with severity, action_required

4. **Country Risk Assessment**
   - FATF October 2024 blacklist + greylist
   - Country risk scoring
   - Returns: country_risk_summary

**Output to State:**
- `enrichment_data` (dict):
  - `sanctions_hits` (list)
  - `adverse_news` (list)
  - `regulatory_flags` (list)
  - `country_risk_summary` (dict)
  - `mode` - "DEV_SIMULATED" or "PRODUCTION"
  - `total_sanctions_hits` (int)
  - `highest_advisory_severity` (string)

**Dev Mode vs Production:**
- **DEV_MODE = True:** Simulated data, no API keys needed, all marked [DEV-SIMULATED]
- **DEV_MODE = False:** Real API calls (requires GNEWS_API_KEY env var)

**MCP Audit Log:** `agent4/mcp_audit_log.jsonl` - Every external call logged

**Technology:** Python + XGBoost/RandomForest + MCP Gateway + External APIs

---

### **Masking Agent: PII Privacy Guard Layer**

**Primary Function:** Mask PII before LLM processing, unmask in final SAR narrative

**Pipeline Position:**
- Runs BETWEEN backend calls (after Agent 1, before Agent 2-6)
- Ensures LLMs never see real PII

**What Gets Masked:**

1. **Customer Fields:**
   - `full_name` → `<NAME_XXXXXXXX>`
   - `dob_or_incorp_date` → `<DOB_XXXXXXXX>`

2. **Account Fields:**
   - `account_number` → `<ACCOUNT_XXXXXXXX>`

3. **Transaction Fields:**
   - `counterparty_name` → `<NAME_XXXXXXXX>`
   - `counterparty_account` → `<ACCOUNT_XXXXXXXX>`

**What's NOT Masked (Intentionally):**
- `declared_income` - Needed for Agent 3 deviation ratio
- `nationality` - ISO-2 code, not PII alone
- `occupation` - Category label
- `risk_rating` - Derived label
- `avg_monthly_balance` - Needed for aggregation
- `counterparty_country` - ISO-2 code for FATF logic
- All IDs (customer_id, account_id, txn_id) - Surrogate keys

**Token Model:**
- Same (case_id, real_value) → Same token (deterministic)
- "Rajesh Kumar" as customer AND counterparty gets SAME token
- Tokens stored in RDS table: `pii_mask_map`

**Database Schema:**
```sql
CREATE TABLE pii_mask_map (
    id          SERIAL PRIMARY KEY,
    case_id     TEXT NOT NULL,
    token       TEXT NOT NULL UNIQUE,
    entity_type TEXT NOT NULL,
    real_value  TEXT NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT  uq_case_value UNIQUE (case_id, real_value)
);
```

**Unmask Validation:**
- After replacement, scans for remaining tokens using regex
- Raises `UnmaskIncompleteError` if ANY token remains
- Prevents corrupted narratives from reaching analysts

**Key Functions:**
- `mask_structured_case()` - Masks before LLM pipeline
- `unmask_sar_narrative()` - Restores real values after Agent 6
- `delete_mask_map()` - Purges tokens after SAR approval

**Technology:** Python + PostgreSQL (RDS)

---


### **Agent 5: SAR Narrative Generator**

**Primary Function:** Generate regulatory-compliant SAR narrative using RAG + LLM

**Three-Stage Architecture:**

#### **Stage 1: Case Context Fetch**
Pure read from LangGraph state - zero transformation

**Fetches:**
- Case identifiers (case_id, typology, confidence, risk_score)
- Customer KYC + account summary
- Triggered rules from Agent 3
- Quantified indicators from Agent 3
- Cognitive event flow from Agent 3 LLM
- Enrichment data from Agent 4
- Revision context from Agent 6 (if revision loop)
- Analyst instructions (optional from API)

**Note:** Transactions NOT pulled here - Agent 3 already distilled them into rules + indicators

#### **Stage 2: RAG Retrieval (Three-Layer)**

**Layer A - Typology Reference:**
- Query: typology label + key anomalies from cognitive flow
- Folder: `rag/docs/typology/`
- Anchored to known PDFs for the typology (e.g., structuring.pdf, tbml.pdf)
- Returns: 2 most relevant chunks

**Typology File Mapping:**
- "Structuring" → structuring.pdf, structuring2.pdf
- "Rapid Movement of Funds" → funnel+rapid.pdf
- "TBML" → tbml.pdf, Trade-based-ML-062006.pdf
- "Shell Company" → shellcompanies.pdf, layering.pdf
- "Round Tripping" → roundtrip.pdf

**Layer B - Guidelines (Two Sub-Queries):**

B1 - Standard (always fetched):
- PMLA_2005.pdf
- PMLA_Rules.pdf
- narrative.pdf
- fincenguide.pdf

B2 - Case-Specific (conditional):
- HIGH risk OR corporate → KYC docs (kyc.pdf, rbi kyc.pdf)
- PEP flag → pep.pdf
- International/FATF exposure → correspondent banking guidance
- Folder: `rag/docs/guideline how to/`
- Returns: 2 standard + 2 case-specific chunks

**Layer C - SAR Examples:**
- Query: typology + customer_type + pep_flag + enrichment signals
- Folder: `rag/docs/sar case examples/`
- Gives LLM tone and structural guardrails
- Returns: 2 example chunks

#### **Stage 3: Compile and Generate**

**Context Tree (10 Sections):**
1. Case identifiers and scores
2. Customer KYC and account summary
3. Triggered rules (grouped by severity: HIGH, MEDIUM)
4. Quantified indicators
5. Cognitive event flow (Agent 3 LLM output)
6. Enrichment data (Agent 4)
7. RAG: Typology reference
8. RAG: Legal guidelines (standard + case-specific)
9. RAG: SAR examples
10. Revision instructions (only on revision loops)
11. Analyst instructions (optional)

**LLM Call:**
- Temperature: 0.3 (balanced creativity + consistency)
- System prompt: Loaded from `prompts/agent5_narrative.txt`
- User message: JSON-serialized context tree

**Response Parsing:**
- Expects JSON: `{ sar_sections: {...}, reasoning_traces: [...] }`
- `sar_sections` stored as JSON string in `sar_draft`
- Supports both new schema (sar_sections) and old (sar_narrative)
- Validates reasoning traces (claim, rule_id, source_data, severity)

**Output to State:**
- `sar_draft` (string) - JSON of SAR sections
- `sar_context_tree` (dict) - Full context used for generation
- `reasoning_traces` (list) - Audit trail linking narrative claims to source data

**Revision Loop Support:**
- On revision (revision_count > 0), includes compliance_issues from Agent 6
- LLM instructed to address ONLY flagged issues, not rewrite entire narrative

**Technology:** LangChain + RAG (ChromaDB/FAISS) + LLM (Groq/Bedrock)

---


### **Agent 6: Compliance Validation Agent (Agent-as-a-Judge)**

**Primary Function:** Evaluate SAR narrative for regulatory compliance and quality

**Two-Stage Evaluation Architecture:**

#### **Stage 1: Rule-Based Structural Gatekeeper**
Deterministic, fast, no LLM - catches obvious failures cheaply

**Five Evaluation Dimensions:**

1. **Structural Completeness (25% weight):**
   - Checks for 5W+How elements (WHO, WHAT, WHEN, WHERE, HOW, WHY)
   - Uses keyword + regex matching
   - Reference: PMLA Rule 12 / FIU-IND Filing Guidelines §3.1

2. **Transaction Accuracy (25% weight):**
   - Verifies quantified indicators appear in narrative
   - Checks amounts, dates match case data (±10% tolerance)
   - Reference: FIU-IND Filing Guidelines §4.1

3. **Typology Alignment (20% weight):**
   - Checks for typology-specific required elements
   - Example: "structuring" needs "deposit", "threshold", "consistent", "INR 10"
   - Reference: FATF Money Laundering Typologies 2004-2005

4. **Language Compliance (20% weight):**
   - Scans for 16 prohibited patterns (speculative/opinion language)
   - Examples: "may have", "possibly", "we believe", "it appears"
   - Reference: FIU-IND Filing Guidelines §4.3

5. **Semantic Coherence (10% weight):**
   - Checks: word count ≥80, ≥3 sentences, no contradictions
   - Flags: "no suspicious activity" in a SAR draft

**Stage 1 Blocking Threshold:**
- If Stage 1 score < 0.40 → Skip LLM (too broken to fix)
- If Stage 1 score ≥ 0.40 → Proceed to Stage 2

#### **Stage 2: LLM-as-Judge**
Called only when Stage 1 passes or has minor issues

**LLM Judge Prompt Includes:**
- SAR narrative prose (extracted from JSON)
- Case context (customer, accounts, transactions summary)
- Source context tree (ground truth from Agent 5)
- Typology memory (required elements, approved templates)
- Stage 1 issues (already detected)
- Regulatory standards (PMLA, RBI KYC, FATF, FinCEN)

**LLM Returns JSON:**
```json
{
  "dimension_scores": {
    "structural_completeness": 0.0-1.0,
    "transaction_accuracy": 0.0-1.0,
    "typology_alignment": 0.0-1.0,
    "language_compliance": 0.0-1.0,
    "semantic_coherence": 0.0-1.0
  },
  "issues": ["specific issue strings"],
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

**Score Merging:**
- Final dimension score = 0.40 × Stage1 + 0.60 × Stage2
- LLM carries more weight (has full context)
- If Stage 2 unavailable, use Stage 1 only

**Quality Score Calculation:**
```
quality_score = 
  0.25 × structural_completeness +
  0.25 × transaction_accuracy +
  0.20 × typology_alignment +
  0.20 × language_compliance +
  0.10 × semantic_coherence
```

**Pass Threshold:** 0.60 (configurable)

**Compliance Decision Tree:**
```
IF quality_score >= 0.60:
    compliance_passed = True → Route to Agent 7 (Human Review)

ELSE IF revision_count < MAX_REVISIONS (1):
    compliance_passed = False → Route to Agent 5 (Revision)

ELSE (revision_count >= 1):
    compliance_passed = False → Route to Agent 7 (Flagged for Human)
```

**Output to State:**
- `compliance_passed` (boolean)
- `compliance_issues` (list of strings)
- `quality_score` (float 0-1)
- `reasoning_traces` (list) - Audit trail with dimension scores, issues, elapsed time
- `revision_instructions` (dict) - Specific guidance for Agent 5

**Regulatory Memory:**
- SAR mandatory elements (5W+How)
- Prohibited language patterns (16 patterns)
- Per-typology required narrative elements
- Approved narrative templates (historical examples)

**Technology:** Python (rule engine) + LangChain + LLM (Groq/Bedrock)

---


### **Agent 7: Human Review (Not Implemented in Code)**

**Primary Function:** Final human analyst review and approval

**Receives:**
- Complete SAR narrative (unmasked, real PII restored)
- All reasoning traces from Agents 1-6
- Quality score and compliance status
- Enrichment data (sanctions, news, advisories)
- Full audit trail

**Analyst Actions:**
- Review narrative for accuracy and completeness
- Verify against source documents
- Approve for filing OR send back for revision
- Add analyst notes/comments
- Final sign-off

**Not in Codebase:** This is a UI/frontend component, not part of the agent pipeline

---

## Complete Pipeline Flow

### **Call 1: Initial Classification**

```
Backend → Agent 1 (Ingestion)
  ↓
  Reads: S3 files or local directory
  Processes: ML pipeline (feature extraction + XGBoost classification)
  Writes: sar_worthy, confidence_score, typology, risk_score
  ↓
  Decision: sar_worthy?
    False → END (no LLM called, cost-optimized)
    True  → Return to backend
```

### **Between Calls: PII Masking**

```
Backend:
  1. Fetches structured_case from RDS
  2. Calls Masking Agent: mask_structured_case()
  3. Populates state with MASKED data
  4. Prepares for Call 2
```

### **Call 2: Full Pipeline (Agents 2-6)**

```
Backend → Agent 2 (Planner)
  ↓
  Reads: case_id, typology, confidence, risk, structured_case (MASKED)
  Processes: LLM routing decision
  Writes: plan (active_modules, priority, requires_enrichment)
  ↓
  Decision: requires_enrichment?
    True  → Agent 4 (Enrichment)
    False → Agent 3 (Typology)

Agent 4 (if enrichment needed):
  ↓
  Reads: case_id, typology, structured_case (MASKED)
  Processes: MCP Gateway calls (sanctions, news, advisories, country risk)
  Writes: enrichment_data
  ↓
  → Agent 3

Agent 3 (Typology Evidence):
  ↓
  Reads: case_id, typology, structured_case.transactions (MASKED)
  Processes: Rule-based evidence extraction + LLM cognitive flow
  Writes: triggered_rules, quantified_indicators, cognitive_event_flow
  ↓
  → Agent 5

Agent 5 (Narrative Generator):
  ↓
  Reads: All upstream outputs (MASKED data)
  Processes: 
    Stage 1 - Fetch case context
    Stage 2 - RAG retrieval (3 layers)
    Stage 3 - LLM narrative generation
  Writes: sar_draft (JSON with MASKED tokens), sar_context_tree, reasoning_traces
  ↓
  → Agent 6

Agent 6 (Compliance Judge):
  ↓
  Reads: sar_draft (MASKED), structured_case (MASKED), all evidence
  Processes:
    Stage 1 - Rule-based structural check
    Stage 2 - LLM-as-judge evaluation
  Writes: compliance_passed, compliance_issues, quality_score, revision_instructions
  ↓
  Decision: compliance_passed?
    True  → Return to backend
    False AND revision_count < 1 → Agent 5 (Revision Loop)
    False AND revision_count >= 1 → Return to backend (flagged)
```

### **Revision Loop (if needed)**

```
Agent 6 → Agent 5 (with revision_instructions)
  ↓
  Agent 5 reads: compliance_issues, revision_instructions
  Agent 5 generates: Revised sar_draft
  ↓
  Agent 6 evaluates again (revision_count incremented)
  ↓
  Max 1 revision allowed, then forced to human review
```

### **After Call 2: PII Unmasking**

```
Backend:
  1. Receives sar_draft (contains MASKED tokens)
  2. Calls Masking Agent: unmask_sar_narrative()
  3. Validates: No tokens remain (raises UnmaskIncompleteError if any found)
  4. Returns: SAR with real PII restored
  5. Routes to Agent 7 (Human Review UI)
```

### **After Approval: Cleanup**

```
Backend:
  1. Analyst approves SAR
  2. SAR archived to permanent storage
  3. Calls Masking Agent: delete_mask_map(case_id)
  4. Purges all PII tokens from RDS
```

---

## Data Flow Summary

### **State Fields by Agent**

| Field | Set By | Used By | Type |
|-------|--------|---------|------|
| `case_id` | Backend | All | string |
| `sar_worthy` | Agent 1 | Routing | boolean |
| `confidence_score` | Agent 1 | Agent 2, 5, 6 | float |
| `typology` | Agent 1 | Agent 2, 3, 5, 6 | string |
| `risk_score` | Agent 1 | Agent 2, 5 | float |
| `structured_case` | Backend (masked) | Agent 2, 3, 5, 6 | dict |
| `plan` | Agent 2 | Agent 3, 5 | dict |
| `requires_enrichment` | Agent 2 | Routing | boolean |
| `triggered_rules` | Agent 3 | Agent 5, 6 | list |
| `quantified_indicators` | Agent 3 | Agent 5, 6 | dict |
| `cognitive_event_flow` | Agent 3 | Agent 5 | dict |
| `enrichment_data` | Agent 4 | Agent 5, 6 | dict |
| `sar_draft` | Agent 5 | Agent 6 | string (JSON) |
| `sar_context_tree` | Agent 5 | Agent 6 | dict |
| `reasoning_traces` | All | Audit | list (accumulates) |
| `compliance_passed` | Agent 6 | Routing | boolean |
| `compliance_issues` | Agent 6 | Agent 5 (revision) | list |
| `quality_score` | Agent 6 | Backend | float |
| `revision_instructions` | Agent 6 | Agent 5 (revision) | dict |
| `revision_count` | Backend | Agent 5, 6 | int |
| `error_log` | All | Backend | list (accumulates) |

---


## Technology Stack

### **Core Framework**
- **LangGraph:** State management and agent orchestration
- **LangChain:** LLM abstraction layer

### **LLMs**
- **Development:** Groq (llama-3.3-70b-versatile)
- **Production:** AWS Bedrock (Claude Sonnet 4.5)
- **Configuration:** Swappable via `config.get_llm()`

### **Machine Learning**
- **XGBoost:** Case classification (Agent 1), strength scoring (Agent 4)
- **Random Forest:** Priority scoring (Agent 4)
- **Scikit-learn:** Feature engineering, preprocessing

### **Vector Store (RAG)**
- **ChromaDB / FAISS:** Document embeddings and retrieval
- **Folders:**
  - `rag/docs/typology/` - Typology reference PDFs
  - `rag/docs/guideline how to/` - Regulatory guidelines
  - `rag/docs/sar case examples/` - Historical SAR examples

### **Database**
- **PostgreSQL (RDS):** PII masking token storage
- **Table:** `pii_mask_map` (case_id, token, entity_type, real_value)

### **External APIs (via MCP Gateway)**
- **OpenSanctions API:** Sanctions screening
- **GNews API:** Negative news search
- **FATF Data:** Blacklist/greylist (static, updated quarterly)
- **RBI/FIU-IND:** Regulatory advisories (static database)

### **Storage**
- **AWS S3:** Input file storage (production)
- **Local filesystem:** Development/testing

### **Audit & Logging**
- **MCP Audit Log:** `agent4/mcp_audit_log.jsonl`
- **Python logging:** All agents log to stdout/stderr

---

## Key Design Patterns

### **1. Fail-Safe Fallbacks**
Every agent has deterministic fallback logic:
- Agent 2: Rule-based routing if LLM fails
- Agent 3: Empty cognitive flow skeleton if LLM fails
- Agent 4: Simulated enrichment in dev mode
- Agent 5: Graceful degradation if RAG fails
- Agent 6: Stage 1 only if LLM unavailable

### **2. Cost Optimization**
- Agent 1 filters non-SAR cases BEFORE any LLM calls
- Agent 6 Stage 1 blocks broken drafts from expensive LLM evaluation
- Masking prevents PII from entering LLM context (compliance + cost)

### **3. Audit Trail**
Every agent writes to `reasoning_traces`:
- Timestamp, agent name, case_id
- Inputs, outputs, decisions
- Elapsed time, error messages
- Tamper-evident JSONL logs for MCP calls

### **4. Revision Loop**
- Max 1 revision to prevent infinite loops
- Agent 6 provides specific revision_instructions
- Agent 5 addresses ONLY flagged issues (not full rewrite)

### **5. PII Protection**
- Masking happens BEFORE LLM pipeline
- Tokens are deterministic (same value → same token)
- Unmask validation prevents corrupted output
- Tokens purged after SAR approval

### **6. Regulatory Compliance**
- PMLA 2002 (amended 2023)
- RBI KYC Master Direction 2016 (updated 2023)
- FATF 40 Recommendations (updated 2023)
- FIU-IND SAR Filing Guidelines
- FinCEN SAR Electronic Filing Requirements

---

## Configuration & Environment

### **Environment Variables**
```bash
# LLM Configuration (Bedrock - Default)
LLM_MODE=bedrock
BEDROCK_API_KEY=<your_bedrock_api_key>
AWS_ACCESS_KEY_ID=<aws_key>
AWS_SECRET_ACCESS_KEY=<aws_secret>
AWS_REGION=us-east-1

# Legacy Groq Mode (Optional)
# LLM_MODE=groq
# GROQ_API_KEY=<your_groq_key>

# External APIs
GNEWS_API_KEY=<gnews_key>             # Agent 4 news search

# Database
DB_HOST=<rds_endpoint>
DB_PORT=5432
DB_NAME=sar_generator
DB_USER=<db_user>
DB_PASSWORD=<db_password>
DB_SSLMODE=require
DB_SSLROOTCERT=global-bundle.pem      # RDS SSL cert

# S3 Storage
S3_BUCKET=<bucket_name>
S3_PREFIX=<folder_path>
```

### **Mode Switches**
```python
# Agent 4 Enrichment
DEV_MODE = True   # Simulated enrichment, no API calls
DEV_MODE = False  # Real API calls (requires keys)

# Agent 6 Compliance
PASS_THRESHOLD = 0.60      # Quality score threshold
MAX_REVISIONS = 1          # Revision loop limit
STAGE1_BLOCK_SCORE = 0.40  # Skip LLM if Stage 1 < this
```

---

## File Structure

```
project/
├── agents/
│   ├── agent1_ingestion.py          # Agent 1
│   ├── agent2_planner.py            # Agent 2
│   ├── agent3_typology.py           # Agent 3
│   ├── agent_4/
│   │   ├── agent4_enrichment.py     # Agent 4
│   │   └── agent4_mcp.py            # MCP server wrapper
│   ├── agent5_narrative.py          # Agent 5
│   ├── agent6_evaluation.py         # Agent 6
│   └── masking_agent/
│       ├── masking_agent.py         # PII masking
│       └── test_masking_agent.py
├── ml/hack-o-hire/
│   ├── pipeline.py                  # Agent 1 ML pipeline
│   ├── feature_engineering.py
│   ├── train_model.py
│   └── model/
│       └── model.pkl                # Trained XGBoost
├── rag/
│   ├── indexer.py                   # RAG indexing
│   ├── retriever.py                 # RAG retrieval
│   └── docs/
│       ├── typology/                # Typology PDFs
│       ├── guideline how to/        # Regulatory docs
│       └── sar case examples/       # Historical SARs
├── prompts/
│   ├── planner.txt                  # Agent 2 prompt
│   ├── agent3_cognitive_flow.txt    # Agent 3 LLM prompt
│   └── agent5_narrative.txt         # Agent 5 prompt
├── agent4/
│   └── mcp_audit_log.jsonl          # MCP audit trail
├── config.py                        # LLM configuration
├── state.py                         # LangGraph state schema
├── main.py                          # Pipeline orchestration
└── setup_db.py                      # Database initialization
```

---

## Metrics & Performance

### **Pipeline Execution Time (Typical)**
- Agent 1: 2-5 seconds (ML inference)
- Agent 2: 3-5 seconds (LLM routing)
- Agent 3: 5-8 seconds (rules + LLM cognitive flow)
- Agent 4: 8-15 seconds (MCP calls + ML scoring)
- Agent 5: 10-20 seconds (RAG + LLM generation)
- Agent 6: 5-10 seconds (Stage 1 + LLM judge)
- **Total:** 33-63 seconds per case (without revision)

### **Token Usage (Approximate per Case)**
- Agent 2: 1,500-2,000 tokens
- Agent 3: 2,000-3,000 tokens
- Agent 5: 8,000-12,000 tokens (largest - includes RAG context)
- Agent 6: 4,000-6,000 tokens
- **Total:** ~15,000-23,000 tokens per case

### **Cost Optimization**
- ~40% of cases filtered by Agent 1 (sar_worthy=False) → 0 LLM cost
- Agent 6 Stage 1 blocks ~15% of drafts → saves LLM evaluation
- Masking reduces PII token count → lower costs + compliance

---

## Testing & Development

### **Sample Input Folders**
```
ml/hack-o-hire/sample-inputs-*/
├── account_transactions.csv
├── transaction_alerts.csv
├── customer_kyc.json
└── case_management.json
```

**Available Test Cases:**
- `sample-inputs/` - Baseline structuring case
- `sample-inputs-no-sar/` - Clean case (sar_worthy=False)
- `sample-inputs-rapid-movement/` - High-velocity wire
- `sample-inputs-rapid-movement-2/` - Funnel account variant
- `sample-inputs-structuring/` - Classic CTR avoidance
- `sample-inputs-tbml/` - Trade-based money laundering
- `sample-inputs-tbml-2/` - TBML variant

### **Running Individual Agents**
```bash
# Agent 1
python agents/agent1_ingestion.py

# Agent 3 (standalone demo)
python agents/agent3_typology.py

# Agent 6 (standalone demo with 3 test cases)
python agents/agent6_evaluation.py

# Masking Agent (unit tests)
python agents/masking_agent/test_masking_agent.py
```

### **Full Pipeline**
```bash
python main.py
```

---

## Regulatory References

### **Primary Legislation**
- **PMLA 2002:** Prevention of Money Laundering Act (amended 2023)
- **PMLA Rule 3:** Cash Transaction Report (CTR) threshold INR 10,00,000
- **PMLA Rule 12:** SAR mandatory elements (5W+How)

### **Regulatory Guidelines**
- **RBI KYC Master Direction 2016** (updated 2023) - Section 38: SAR filing obligations
- **FIU-IND SAR Filing Guidelines** - Section 4.1: Transaction accuracy, Section 4.3: Prohibited language
- **FATF 40 Recommendations** (updated 2023) - Rec. 16: Wire transfers, Rec. 19: High-risk countries, Rec. 20: STR filing
- **FinCEN SAR Electronic Filing Requirements 2022**

### **Typology References**
- **FATF Money Laundering Typologies 2004-2005**
- **FATF Trade-Based Money Laundering 2006**
- **FIU-IND Typology Report 2024:** Mule accounts and digital payment fraud

### **Sanctions & Risk Data**
- **FATF High-Risk Jurisdictions** (October 2024): Iran, North Korea, Myanmar
- **FATF Grey List** (October 2024): 23 jurisdictions under increased monitoring
- **OpenSanctions:** OFAC, EU, UN, HMT consolidated lists
- **RBI Caution List:** Domestic entities flagged for fraud/ML

---

## Future Enhancements

### **Planned Features**
1. **Agent 7 UI:** Web-based analyst review interface
2. **Real-time Monitoring:** Dashboard for pipeline status
3. **Batch Processing:** Handle multiple cases in parallel
4. **Advanced RAG:** Semantic chunking, hybrid search
5. **Multi-language Support:** Hindi, regional languages
6. **Explainable AI:** SHAP values for ML decisions

### **Scalability**
- **Horizontal:** Deploy agents as separate microservices
- **Vertical:** GPU acceleration for ML inference
- **Caching:** Redis for repeated RAG queries
- **Queue:** SQS for asynchronous processing

---

## Contact & Support

**Team:** BAYMAX  
**Event:** Barclays Hack-O-Hire  
**Domain:** Anti-Money Laundering (AML) Compliance  

For questions about specific agents or implementation details, refer to the docstrings in each agent file.

---

**Document Version:** 1.0  
**Last Updated:** 2026-03-28  
**Status:** Production-Ready

