# SAR Generator - 7-Agent Pipeline

**Automated Anti-Money Laundering Compliance System**

A production-ready, AI-powered Suspicious Activity Report (SAR) generation system using a 7-agent architecture with hybrid ML+LLM processing, enterprise-grade PII protection, and regulatory compliance validation.

[![Python](https://img.shields.io/badge/Python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![LangChain](https://img.shields.io/badge/LangChain-Latest-green.svg)](https://python.langchain.com/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## 🎯 Key Features

### **1. Hybrid ML + LLM Architecture**
- XGBoost pre-filters 40% of non-SAR cases before LLM invocation
- 7 specialized agents deliver regulator-ready SARs in 33-63 seconds
- 85% cost reduction vs manual analysis (~$0.15/case vs industry $2-5/case)

### **2. Enterprise-Grade PII Protection**
- Deterministic masking tokenizes all PII before LLM processing
- Unmask validation prevents corrupted narratives from reaching analysts
- GDPR/DPDPA compliant by architectural design

### **3. Three-Layer RAG with Regulatory Knowledge**
- Retrieves from typology references (FATF patterns)
- Legal guidelines (PMLA/RBI/FinCEN)
- Historical SAR examples for proven filing patterns

---

## 🏗️ Architecture

```
Input (S3/Local) → Agent 1 → Agent 2 → Agent 3 → Agent 4 → Agent 5 → Agent 6 → Agent 7
                        ↓                    ↓                    ↑
                   (ML Filter)          (Enrichment)        (Revision Loop)
                        ↓                    ↓                    ↑
                   Masking Agent    ←────────────────────────────┘
```

### **Agent Breakdown:**

| Agent | Function | Technology | Output |
|-------|----------|------------|--------|
| **Agent 1** | Case Intake & ML Classification | XGBoost | SAR worthiness, typology, risk score |
| **Masking** | PII Protection | Deterministic Tokenization | Masked data for LLMs |
| **Agent 2** | Intelligent Router | LLM (Groq/Bedrock) | Routing plan, priority |
| **Agent 3** | Typology Evidence | Rules + LLM | Triggered rules, indicators |
| **Agent 4** | External Intelligence | MCP Gateway + ML | Sanctions, news, advisories |
| **Agent 5** | Narrative Generator | RAG + LLM | SAR draft with reasoning |
| **Agent 6** | Compliance Judge | 2-Stage (Rules + LLM) | Quality score, validation |
| **Agent 7** | Human Review | UI (Not in repo) | Final approval |

---

## 📊 Performance Metrics

- **Processing Time:** 33-63 seconds per case
- **Cost Optimization:** 40% of cases filtered pre-LLM
- **Token Usage:** ~15,000-23,000 tokens per case
- **Quality Threshold:** 60% minimum (auto-revision below)
- **Uptime:** 100% (deterministic fallbacks)

---

## 🚀 Quick Start

### **Prerequisites**
```bash
Python 3.9+
PostgreSQL (for PII masking)
AWS S3 (production) or local filesystem (dev)
```

### **Installation**
```bash
# Clone repository
git clone https://github.com/Aeterio04/sar-micro.git
cd sar-micro

# Install dependencies
pip install -r requirements.txt

# Set up database
python setup_db.py

# Configure environment
cp .env.example .env
# Edit .env with your API keys
```

### **Environment Variables**
```bash
# LLM Configuration
GROQ_API_KEY=<your_groq_key>          # Development
AWS_ACCESS_KEY_ID=<aws_key>           # Production (Bedrock)
AWS_SECRET_ACCESS_KEY=<aws_secret>
AWS_REGION=us-east-1

# External APIs
GNEWS_API_KEY=<gnews_key>             # Agent 4 news search

# Database
DB_HOST=<rds_endpoint>
DB_PORT=5432
DB_NAME=sar_generator
DB_USER=<db_user>
DB_PASSWORD=<db_password>
```

### **Run Pipeline**
```bash
# Full pipeline
python main.py

# Individual agents (testing)
python agents/agent1_ingestion.py
python agents/agent6_evaluation.py
```

---

## 📁 Project Structure

```
sar-micro/
├── agents/                          # 7-agent implementation
│   ├── agent1_ingestion.py         # ML classification
│   ├── agent2_planner.py           # LLM routing
│   ├── agent3_typology.py          # Evidence extraction
│   ├── agent_4/
│   │   ├── agent4_enrichment.py    # External intelligence
│   │   └── agent4_mcp.py           # MCP server wrapper
│   ├── agent5_narrative.py         # RAG + narrative generation
│   ├── agent6_evaluation.py        # Compliance validation
│   └── masking_agent/
│       └── masking_agent.py        # PII protection
├── ml/hack-o-hire/                 # ML pipeline
│   ├── pipeline.py                 # Agent 1 ML pipeline
│   ├── train_model.py              # Model training
│   └── model/model.pkl             # Trained XGBoost
├── rag/                            # RAG system
│   ├── indexer.py                  # Document indexing
│   ├── retriever.py                # Retrieval logic
│   └── docs/                       # Knowledge base
│       ├── typology/               # FATF patterns
│       ├── guideline how to/       # Regulatory docs
│       └── sar case examples/      # Historical SARs
├── prompts/                        # LLM prompts
│   ├── planner.txt                 # Agent 2
│   ├── agent3_cognitive_flow.txt   # Agent 3
│   └── agent5_narrative.txt        # Agent 5
├── config.py                       # LLM configuration
├── state.py                        # LangGraph state schema
├── main.py                         # Pipeline orchestration
└── AGENT_WORKFLOW_DOCUMENTATION.md # Complete documentation

```

---

## 📖 Documentation

- **[Complete Workflow Documentation](AGENT_WORKFLOW_DOCUMENTATION.md)** - Detailed agent breakdown
- **[Architecture Diagram](SAR_Workflow_Clean.drawio)** - Visual workflow (open in draw.io)
- **Agent-specific docs** - See docstrings in each agent file

---

## 🔒 Security & Compliance

### **PII Protection**
- All PII masked before LLM processing
- Deterministic tokenization (same value → same token)
- Unmask validation prevents data leaks
- RDS-backed token storage with audit trail

### **Regulatory Compliance**
- PMLA 2002 (amended 2023)
- RBI KYC Master Direction 2016
- FATF 40 Recommendations (updated 2023)
- FIU-IND SAR Filing Guidelines
- FinCEN SAR Electronic Filing Requirements

### **MCP Security (Agent 4)**
- Host allowlisting for external APIs
- Rate limiting per entity+source
- Tamper-evident audit logs (JSONL)
- All calls logged with timestamp, status, latency

---

## 🧪 Testing

```bash
# Run individual agent tests
python agents/agent6_evaluation.py  # Includes 3 demo cases

# Test masking agent
python agents/masking_agent/test_masking_agent.py

# Test with sample inputs
python main.py --input ml/hack-o-hire/sample-inputs-structuring/
```

### **Sample Test Cases**
- `sample-inputs/` - Baseline structuring case
- `sample-inputs-no-sar/` - Clean case (sar_worthy=False)
- `sample-inputs-rapid-movement/` - High-velocity wire
- `sample-inputs-tbml/` - Trade-based money laundering

---

## 🎨 Workflow Diagrams

### **Visual Representations**
1. **Draw.io Diagram:** `SAR_Workflow_Clean.drawio`
   - Open in https://app.diagrams.net
   - Export as PNG (2x scale, transparent background)

2. **Excalidraw Diagram:** `SAR_Workflow_Modern.excalidraw`
   - Open in https://excalidraw.com
   - Modern n8n-styled design

---

## 🔧 Configuration

### **Mode Switches**
```python
# Agent 4 Enrichment (agent4_enrichment.py)
DEV_MODE = True   # Simulated data, no API calls
DEV_MODE = False  # Real API calls (requires keys)

# Agent 6 Compliance (agent6_evaluation.py)
PASS_THRESHOLD = 0.60      # Quality score threshold
MAX_REVISIONS = 1          # Revision loop limit
STAGE1_BLOCK_SCORE = 0.40  # Skip LLM if Stage 1 < this
```

---

## 📈 Roadmap

- [ ] Agent 7 UI (web-based analyst review)
- [ ] Real-time monitoring dashboard
- [ ] Batch processing for multiple cases
- [ ] Multi-language support (Hindi, regional)
- [ ] SHAP explainability for ML decisions
- [ ] Horizontal scaling (microservices)

---

## 🤝 Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 👥 Team

**Team BAYMAX** - Barclays Hack-O-Hire 2024

---

## 📞 Support

For questions or issues:
- Open an issue on GitHub
- Check [AGENT_WORKFLOW_DOCUMENTATION.md](AGENT_WORKFLOW_DOCUMENTATION.md)
- Review agent docstrings for implementation details

---

## 🙏 Acknowledgments

- **FATF** - Money laundering typology references
- **RBI/FIU-IND** - Regulatory guidelines
- **LangChain** - Agent orchestration framework
- **Anthropic/Groq** - LLM providers

---

**Built with ❤️ for AML Compliance**
