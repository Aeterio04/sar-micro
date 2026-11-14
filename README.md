# SAR Generator — 7-Agent Autonomous AML Compliance Pipeline

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![LangChain / LangGraph](https://img.shields.io/badge/LangGraph-0.2.28-green.svg)](https://python.langchain.com/)
[![AWS Bedrock](https://img.shields.io/badge/LLM-AWS%20Bedrock%20%7C%20Claude%203.5-orange.svg)](https://aws.amazon.com/bedrock/)
[![Groq Dev Mode](https://img.shields.io/badge/Fallback-Groq%20Llama%203.3-purple.svg)](https://groq.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An enterprise-grade, automated Anti-Money Laundering (AML) compliance and **Suspicious Activity Report (SAR)** generation system. It combines hybrid Machine Learning (XGBoost) pre-filtering with a deterministic 7-agent LLM orchestration pipeline, strict PII tokenization/masking, and multi-source regulatory retrieval (RAG).

---

## Table of Contents

1. [Architecture & Workflow](#-architecture--workflow)
2. [Key Capabilities](#-key-capabilities)
3. [Prerequisites](#-prerequisites)
4. [Step-by-Step Restoration & Setup Guide](#-step-by-step-restoration--setup-guide)
   - [Step 1: Clone Repository](#step-1-clone-repository)
   - [Step 2: Virtual Environment Setup](#step-2-virtual-environment-setup)
   - [Step 3: Install Dependencies](#step-3-install-dependencies)
   - [Step 4: Configure API Keys & Environment](#step-4-configure-api-keys--environment)
   - [Step 5: Database Setup](#step-5-database-setup)
5. [Running the Application](#-running-the-application)
   - [Method 1: Local Case Testing (Crypto Folder)](#method-1-local-case-testing-crypto-folder)
   - [Method 2: Sample Datasets Testing](#method-2-sample-datasets-testing)
   - [Method 3: FastAPI REST Service](#method-3-fastapi-rest-service)
   - [Method 4: Running Agent Unit & Evaluation Tests](#method-4-running-agent-unit--evaluation-tests)
6. [Environment Variables Reference](#-environment-variables-reference)
7. [Repository Structure](#-repository-structure)
8. [Troubleshooting](#-troubleshooting)

---

## 🏗 Architecture & Workflow

The system utilizes a sequential multi-agent pipeline orchestrated with **LangGraph**:

```
                       [ RAW INPUT DATA ]
            (crypto/ folder  OR  AWS S3  OR  Local CSV)
                                |
                                v
               +----------------------------------+
               |  Agent 1: Ingestion & ML Filter  |
               |       (XGBoost Classifier)       |
               +----------------------------------+
                                |
                     Is SAR Worthy? (Threshold >= 0.60)
                     /                           \
               [ NO ]                             [ YES ]
                 |                                   |
         Discard / Archive                           v
                                     +-------------------------------+
                                     |   Masking Agent (PII Guard)   |
                                     | (Deterministic RDS Salt/Token)|
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     |    Agent 2: Dynamic Planner   |
                                     |  (Determines routing & depth) |
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     |  Agent 3: Typology Rules & Ev |
                                     | (Structuring, TBML, Funneling)|
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     |  Agent 4: MCP External Intel  |
                                     |   (Sanctions, GNews, PEP API) |
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     |  Agent 5: Narrative Generator |
                                     |    (3-Layer RAG + LLM Draft)  |
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     | Agent 6: Compliance Evaluator |<---+
                                     |  (Factual & Regulatory Check) |    |
                                     +-------------------------------+    |
                                             |              |             |
                                      Score >= 0.60    Score < 0.60       |
                                             |              +-------------+
                                             v             (Max 1 Revision)
                                     +-------------------------------+
                                     | Agent 7: Final SAR Submission |
                                     | (Unmasked for Compliance Team)|
                                     +-------------------------------+
```

### Agent Roles

| Agent | Module | Core Functionality | Technology |
|---|---|---|---|
| **Agent 1** | `agents/agent1_ingestion.py` | Ingests data files, extracts 50+ features, and predicts SAR worthiness | XGBoost (`model.pkl`), Pandas |
| **Masking** | `agents/masking_agent/` | Replaces names, accounts, tax IDs, and sensitive data with reversible tokens | PostgreSQL salt table, SHA-256 |
| **Agent 2** | `agents/agent2_planner.py` | Analyzes typologies and formulates investigation strategy | AWS Bedrock (Claude 3.5 Sonnet) / Groq |
| **Agent 3** | `agents/agent3_typology.py` | Extracts factual transaction indicators against FATF & FIU typologies | Deterministic Python rules + LLM |
| **Agent 4** | `agents/agent_4/` | External enrichment (OFAC/Sanctions, GNews, PEP registries) | FastMCP, GNews API, OpenSanctions |
| **Agent 5** | `agents/agent5_narrative.py` | Generates 5-part FinCEN/FIU compliant narrative | Chroma / SentenceTransformers RAG + LLM |
| **Agent 6** | `agents/agent6_evaluation.py` | 2-stage quality validation (Stage 1 rules + Stage 2 LLM judge) | Pydantic evaluation schema + LLM |
| **Agent 7** | External / Human-in-loop | Analyst review UI and submission | REST API / Web Portal |

---

## 🎯 Key Capabilities

- **Hybrid ML Pre-filter:** Filters out non-suspicious transactions with XGBoost before invoking expensive LLMs, cutting inference costs by ~40-85%.
- **Zero PII Leakage:** Customer identifying information is tokenized before leaving the VPC/local environment.
- **Dual LLM Provider Support:** Production-configured for AWS Bedrock (Anthropic Claude 3.5 Sonnet) with seamless fallback to Groq (`llama-3.3-70b-versatile`) for free/local development.
- **Local Development Friendly:** Automatically detects and loads case data placed in `crypto/` without requiring AWS S3 or cloud credentials.

---

## 💻 Prerequisites

Before running the project, ensure you have:

1. **Python 3.9 - 3.12** installed (`python --version`).
2. **Git** installed.
3. **PostgreSQL** (version 14+) running locally or on AWS RDS (required for PII token mapping and vector store).
4. **LLM Credentials**:
   - **Bedrock (Recommended for production):** AWS credentials with `bedrock:InvokeModel` access.
   - **Groq (Recommended for rapid development):** Free Groq API Key from [console.groq.com](https://console.groq.com).

---

## 🚀 Step-by-Step Restoration & Setup Guide

### Step 1: Clone Repository

```bash
git clone https://github.com/Aeterio04/sar-micro.git
cd sar-micro
```

### Step 2: Virtual Environment Setup

Create and activate a clean Python virtual environment:

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### Step 3: Install Dependencies

Install all core agent orchestration, machine learning, and database requirements:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### Step 4: Configure API Keys & Environment

Copy `.env.example` to create your active `.env` file:

```bash
cp .env.example .env
```

Open `.env` and configure your keys:

#### Option A: Running with AWS Bedrock (Default)
```ini
LLM_MODE=bedrock
BEDROCK_API_KEY=your_bedrock_api_key
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=your_aws_access_key_id
AWS_SECRET_ACCESS_KEY=your_aws_secret_access_key
BEDROCK_MODEL_ID=anthropic.claude-3-5-sonnet-20241022-v2:0
```

#### Option B: Running with Groq (Fast & Free Development Mode)
```ini
LLM_MODE=groq
GROQ_API_KEY=gsk_your_groq_api_key_here
```

#### Database Configuration
Ensure `DATABASE_URL` and `VECTOR_DB_URL` point to your PostgreSQL instance:
```ini
DATABASE_URL=postgresql://postgres:yourpassword@localhost:5432/sar_generator
VECTOR_DB_URL=postgresql://postgres:yourpassword@localhost:5432/sar_generator
```

*(Note: The system also automatically checks for `agentic.env` in the parent workspace for backwards compatibility).*

### Step 5: Database Setup

Run the initialization script to create the necessary database schema and PII mapping tables:

```bash
python setup_db.py
```

To test the database connectivity:
```bash
python test_db.py
```

---

## 🏃 Running the Application

### Method 1: Local Case Testing (Crypto Folder)

The fastest way to test a case without S3:

1. Verify that your 4 case files are placed in the `crypto/` directory:
   - `crypto/account_transactions.csv`
   - `crypto/transaction_alerts.csv`
   - `crypto/customer_kyc.json`
   - `crypto/case_management.json`

2. Run the dedicated crypto folder test:
   ```bash
   python testing/test_crypto_folder.py
   ```
   Agent 1 will detect the files in `crypto/`, run XGBoost classification, mask sensitive data, formulate the routing plan, and output a full evaluation report.

### Method 2: Sample Datasets Testing

Run against pre-packaged test cases:

```bash
# Structuring test case:
python main.py --input ml/hack-o-hire/sample-inputs-structuring/

# Rapid movement test case:
python main.py --input ml/hack-o-hire/sample-inputs-rapid-movement/

# Non-SAR clean case:
python main.py --input ml/hack-o-hire/sample-inputs-no-sar/
```

### Method 3: FastAPI REST Service

Launch the microservice API:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive API documentation will be available at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

**Trigger a SAR run via API:**
```bash
curl -X POST "http://localhost:8000/api/v1/sar/generate" \
     -H "Content-Type: application/json" \
     -d '{
       "case_id": "CASE-2026-001",
       "s3_bucket": "my-aml-bucket",
       "s3_prefix": "cases/CASE-2026-001/"
     }'
```

### Method 4: Running Agent Unit & Evaluation Tests

You can test individual agents and the full test suite independently:

```bash
# Test Agent 6 compliance evaluation with mock cases
python agents/agent6_evaluation.py

# Test Masking Agent PII tokenization and unmasking
python agents/masking_agent/test_masking_agent.py

# Test entire pipeline with pytest
pytest testing/
```

---

## 🔑 Environment Variables Reference

| Variable | Required | Default | Description |
|---|---|---|---|
| `LLM_MODE` | No | `bedrock` | LLM engine to use (`bedrock` or `groq`) |
| `BEDROCK_API_KEY` | If Bedrock | — | API key / Bearer token for Bedrock endpoints |
| `AWS_ACCESS_KEY_ID` | If Bedrock/S3 | — | AWS IAM Access Key ID |
| `AWS_SECRET_ACCESS_KEY` | If Bedrock/S3 | — | AWS IAM Secret Access Key |
| `AWS_REGION` | No | `us-east-1` | AWS region hosting Bedrock models and S3 buckets |
| `BEDROCK_MODEL_ID` | No | `anthropic.claude-3-5-sonnet-20241022-v2:0` | Model ID on Bedrock |
| `GROQ_API_KEY` | If Groq | — | Groq API Key (starts with `gsk_`) |
| `DATABASE_URL` | Yes | — | PostgreSQL connection string (`postgresql://user:pass@host:5432/db`) |
| `VECTOR_DB_URL` | Yes | — | PostgreSQL pgvector connection string |
| `S3_BUCKET_NAME` | If S3 | — | AWS S3 bucket name for case files |
| `GNEWS_API_KEY` | No | — | GNews API token for Agent 4 adverse media enrichment |
| `QUALITY_THRESHOLD`| No | `0.60` | Compliance quality score cutoff (triggers revision loop if below) |
| `MAX_REVISION_COUNT`| No | `1` | Maximum auto-revision cycles between Agent 5 and Agent 6 |

---

## 📁 Repository Structure

```
sar-micro/
├── agents/                       # Specialized Pipeline Agents
│   ├── agent1_ingestion.py       # Case intake, feature engineering & XGBoost
│   ├── agent2_planner.py         # Typology-driven routing & investigation plan
│   ├── agent3_typology.py        # Objective evidence rule extraction
│   ├── agent_4/                  # External adverse media & sanctions enrichment
│   │   ├── agent4_enrichment.py
│   │   └── agent4_mcp.py
│   ├── agent5_narrative.py       # 3-Stage RAG Narrative authoring
│   ├── agent6_evaluation.py      # Dual-stage compliance & quality judge
│   └── masking_agent/            # Reversible PII tokenization
│       ├── masking_agent.py
│       └── test_masking_agent.py
├── crypto/                       # Local drop-in folder for case testing
│   ├── .gitkeep
│   └── README.md
├── ml/hack-o-hire/               # ML Training, Models & Sample Data
│   ├── model/model.pkl           # Pre-trained XGBoost model binary
│   ├── pipeline.py               # Feature transformation logic
│   └── sample-inputs/            # Sample case datasets
├── prompts/                      # Specialized LLM prompt instructions
│   ├── planner.txt
│   ├── agent3_cognitive_flow.txt
│   └── agent5_narrative.txt
├── rag/                          # Regulatory Knowledge Base & Vector Index
│   ├── embeddings.py
│   ├── indexer.py
│   ├── retriever.py
│   └── docs/                     # Regulatory guidance (FATF, RBI, PMLA, FinCEN)
├── rules/                        # Hardened rule engines for AML typologies
├── testing/                      # Test cases, state mocks, and pipeline drivers
│   ├── test_crypto_folder.py
│   └── pipeline.py
├── .env.example                  # Environment configuration template
├── config.py                     # Centralized LLM client & configuration factory
├── state.py                      # Strongly-typed LangGraph pipeline state schema
├── main.py                       # FastAPI server & CLI pipeline entry point
├── setup_db.py                   # Database schema migration script
├── requirements.txt              # Production Python package dependencies
├── TECHNICAL_BREAKDOWN.md        # Comprehensive 25+ page architectural specification
└── README.md                     # Main documentation
```

---

## 🛠 Troubleshooting

### 1. `ValueError: BEDROCK_API_KEY not found in environment`
- **Solution:** Add `BEDROCK_API_KEY` to your `.env` file, or switch to Groq by setting `LLM_MODE=groq` and providing `GROQ_API_KEY`.

### 2. Missing files when running `test_crypto_folder.py`
- **Solution:** Ensure all 4 files are present in the `crypto/` folder:
  `account_transactions.csv`, `transaction_alerts.csv`, `customer_kyc.json`, `case_management.json`.
  Refer to [crypto/README.md](crypto/README.md) for expected schema.

### 3. PostgreSQL Connection Refused
- **Solution:** Verify your PostgreSQL server is running on port 5432 and that `DATABASE_URL` matches your local credentials. Run `python test_db.py` to diagnose.

### 4. Agent 4 MCP / External APIs Timeout
- **Solution:** In development mode, Agent 4 runs in simulated dev mode if `DEV_MODE=True` or if `GNEWS_API_KEY` is omitted, returning deterministic mock signals without blocking the pipeline.

---

## 👥 Credits & License

- Developed by **Team BAYMAX** (Barclays Hack-O-Hire 2024).
- Licensed under the [MIT License](LICENSE).
