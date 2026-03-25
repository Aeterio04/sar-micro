"""
testing/sample_state.py — Sample Initial State for Pipeline Testing
====================================================================
Provides a realistic structuring case for end-to-end pipeline testing
without needing S3 or the ML pipeline to run.

Simulates the state after both Call 1 and Call 2 have completed:
  - Call 1 fields (sar_worthy, typology, etc.) are pre-populated
    as if Agent 1 already ran the ML pipeline.
  - structured_case is pre-populated as if the backend already
    fetched from RDS and sent it on Call 2.

To test with real S3 ingestion instead, set:
    SAMPLE_STATE["s3_bucket"] = "your-bucket"
    SAMPLE_STATE["s3_prefix"] = "cases/CASE-2026-TEST-001/inputs"
    SAMPLE_STATE["sar_worthy"] = None  (let Agent 1 decide)
"""

SAMPLE_STATE = {

    # ── Call 1 inputs ─────────────────────────────────────────────────────────
    "case_id":         "CASE-2026-TEST-001",
    "s3_bucket":       "",          # leave empty to skip S3 fetch
    "s3_prefix":       "",
    "transactions_csv": "",         # leave empty — structured_case pre-populated below

    # ── Call 1 outputs (pre-populated — skip Agent 1 ML run) ─────────────────
    # Set sar_worthy=None to let Agent 1 run the real ML pipeline instead.
    "sar_worthy":       True,
    "confidence_score": 0.91,
    "typology":         "Structuring",
    "risk_score":       0.78,

    # ── Call 2 input — structured_case from RDS ───────────────────────────────
    "structured_case": {
        "customer": {
            "risk_rating":        "HIGH",
            "customer_type":      "individual",
            "nationality":        "IN",
            "pep_flag":           False,
            "previous_sar_count": 1,
        },
        "accounts": [
            {
                "account_id":        "ACC-10029384",
                "account_type":      "savings",
                "account_age_days":  141,
                "international_txn": False,
            }
        ],
        "transactions": [
            {
                "txn_id":              "TXN-001",
                "txn_date":            "2026-01-15T20:51:00Z",
                "txn_type":            "CREDIT",
                "amount":              950000.0,
                "currency":            "INR",
                "channel":             "NEFT",
                "counterparty_name":   "Amit Sharma",
                "counterparty_account": "HDFC0001234",
                "counterparty_country": "IN",
                "is_high_value":       False,
                "velocity_score":      0.82,
            },
            {
                "txn_id":              "TXN-002",
                "txn_date":            "2026-01-17T23:51:00Z",
                "txn_type":            "CREDIT",
                "amount":              940000.0,
                "currency":            "INR",
                "channel":             "NEFT",
                "counterparty_name":   "Priya Mehta",
                "counterparty_account": "ICIC0005678",
                "counterparty_country": "IN",
                "is_high_value":       False,
                "velocity_score":      0.79,
            },
            {
                "txn_id":              "TXN-003",
                "txn_date":            "2026-01-20T22:51:00Z",
                "txn_type":            "CREDIT",
                "amount":              960000.0,
                "currency":            "INR",
                "channel":             "IMPS",
                "counterparty_name":   "Ravi Nair",
                "counterparty_account": "AXIS0009012",
                "counterparty_country": "IN",
                "is_high_value":       False,
                "velocity_score":      0.85,
            },
            {
                "txn_id":              "TXN-004",
                "txn_date":            "2026-02-20T00:51:00Z",
                "txn_type":            "CREDIT",
                "amount":              930000.0,
                "currency":            "INR",
                "channel":             "NEFT",
                "counterparty_name":   "Sunita Rao",
                "counterparty_account": "SBI00003456",
                "counterparty_country": "IN",
                "is_high_value":       False,
                "velocity_score":      0.77,
            },
            {
                "txn_id":              "TXN-005",
                "txn_date":            "2026-02-02T14:30:00Z",
                "txn_type":            "DEBIT",
                "amount":              4500000.0,
                "currency":            "INR",
                "channel":             "RTGS",
                "counterparty_name":   "Sunrise Trading Co",
                "counterparty_account": "KOTAK0007890",
                "counterparty_country": "IN",
                "is_high_value":       True,
                "velocity_score":      0.91,
            },
        ],
    },

    # ── Downstream fields — initialised to zero values ────────────────────────
    "plan":                  {},
    "requires_enrichment":   False,
    "triggered_rules":       [],
    "quantified_indicators": {},
    "cognitive_event_flow":  {},
    "enrichment_data":       {},
    "sar_draft":             "",
    "sar_context_tree":      {},
    "reasoning_traces":      [],
    "compliance_passed":     False,
    "compliance_issues":     [],
    "quality_score":         0.0,
    "revision_count":        0,
    "error_log":             [],
}
