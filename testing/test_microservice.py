"""
testing/test_microservice.py — End-to-end microservice test
============================================================
Tests the two-call workflow against the FastAPI microservice
using the real sample inputs from ml/hack-o-hire/sample-inputs/.

The test bypasses S3 (no real bucket needed) by pre-populating
the server-side state store directly, simulating what /ingest
would have stored after a real Agent 1 run.

Usage:
    # Start the server first:
    uvicorn main:app --port 8080

    # Then in a separate terminal:
    python testing/test_microservice.py

    # Or against a running server at a different URL:
    BASE_URL=http://localhost:8080 python testing/test_microservice.py
"""

import csv
import json
import os
import sys
from pathlib import Path
from io import StringIO

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8080")

_ROOT        = Path(__file__).resolve().parent.parent
_SAMPLE_DIR  = _ROOT / "ml" / "hack-o-hire" / "sample-inputs"


# ── Load sample inputs ────────────────────────────────────────────────────────

def load_customer_kyc() -> list[dict]:
    with open(_SAMPLE_DIR / "customer_kyc.json", encoding="utf-8") as f:
        return json.load(f)

def load_case_management() -> dict:
    with open(_SAMPLE_DIR / "case_management.json", encoding="utf-8") as f:
        return json.load(f)

def load_transactions() -> list[dict]:
    rows = []
    with open(_SAMPLE_DIR / "account_transactions.csv", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows

def load_alerts() -> list[dict]:
    rows = []
    with open(_SAMPLE_DIR / "transaction_alerts.csv", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


# ── Build structured_case payload from sample files ───────────────────────────

def build_structured_case(
    kyc_records:  list[dict],
    case_mgmt:    dict,
    transactions: list[dict],
) -> dict:
    """
    Converts the raw sample files into the structured_case payload
    expected by POST /analyse (camelCase, matching the Pydantic models).
    """
    # Primary account is the funnel account (ACC-F001)
    primary_account_id = case_mgmt["primary_account_id"]

    # Use the primary customer (CUS-F001 — Ravi Shankar Enterprises)
    primary_kyc = next(
        (k for k in kyc_records if k["account_id"] == primary_account_id),
        kyc_records[0]
    )

    customer = {
        "riskRating":       primary_kyc["risk_rating"].upper(),
        "customerType":     primary_kyc["customer_type"],
        "nationality":      "IN",
        "pepFlag":          bool(primary_kyc["pep_flag"]),
        "previousSarCount": int(primary_kyc["previous_sar_count"]),
    }

    # Build accounts list — one entry per unique account_id in transactions
    seen_accounts: set[str] = set()
    accounts = []
    for txn in transactions:
        acc_id = txn["account_id"]
        if acc_id in seen_accounts:
            continue
        seen_accounts.add(acc_id)

        # Determine account age from open_date
        from datetime import date
        try:
            open_date = date.fromisoformat(txn["open_date"])
            age_days  = (date.today() - open_date).days
        except Exception:
            age_days = 0

        accounts.append({
            "accountId":        acc_id,
            "accountType":      txn.get("account_type", "savings"),
            "accountAgeDays":   age_days,
            "internationalTxn": txn.get("counterparty_country", "India") not in ("India", "IN"),
        })

    # Build transactions list — map CSV fields to API schema
    _CHANNEL_MAP = {
        "online": "NEFT",
        "branch": "BRANCH",
        "wire":   "SWIFT",
        "cash":   "CASH",
        "ach":    "NEFT",
        "rtgs":   "RTGS",
        "imps":   "IMPS",
    }
    _TYPE_MAP = {
        ("debit",  "wire"):   "WIRE_OUT",
        ("credit", "wire"):   "WIRE_IN",
        ("debit",  "ach"):    "DEBIT",
        ("credit", "ach"):    "CREDIT",
        ("debit",  "cash"):   "DEBIT",
        ("credit", "cash"):   "CREDIT",
        ("debit",  "online"): "DEBIT",
        ("credit", "online"): "CREDIT",
        ("debit",  "branch"): "DEBIT",
        ("credit", "branch"): "CREDIT",
    }

    txn_list = []
    for txn in transactions:
        direction = txn.get("direction", "debit").lower()
        channel   = txn.get("channel", "online").lower()
        txn_type  = _TYPE_MAP.get((direction, channel), direction.upper())
        country   = txn.get("counterparty_country", "India")
        country   = "IN" if country in ("India", "IN") else \
                    "AE" if country in ("UAE", "AE") else country

        txn_list.append({
            "txnId":               txn["txn_id"],
            "txnDate":             txn.get("txn_datetime", ""),
            "txnType":             txn_type,
            "amount":              float(txn.get("amount", 0)),
            "currency":            txn.get("currency", "INR"),
            "channel":             _CHANNEL_MAP.get(channel, "NEFT"),
            "counterpartyName":    txn.get("counterparty_name", ""),
            "counterpartyAccount": txn.get("counterparty_account", ""),
            "counterpartyCountry": country,
            "isHighValue":         float(txn.get("amount", 0)) >= 1_000_000,
            "velocityScore":       0.0,
        })

    # Banks from unique bank_name values in transactions
    seen_banks: set[str] = set()
    banks = []
    for txn in transactions:
        bname = txn.get("bank_name", "")
        if bname and bname not in seen_banks:
            seen_banks.add(bname)
            banks.append({
                "bankName":  bname,
                "country":   "IN" if txn.get("bank_country", "India") in ("India", "IN") else txn.get("bank_country", "IN"),
                "swiftCode": "",
            })

    return {
        "customer":     customer,
        "accounts":     accounts,
        "transactions": txn_list,
        "banks":        banks,
    }


# ── Test runner ───────────────────────────────────────────────────────────────

def run_test():
    print("=" * 65)
    print("SAR MICROSERVICE — END-TO-END TEST")
    print(f"Target: {BASE_URL}")
    print("=" * 65)

    # ── 0. Health check ───────────────────────────────────────────────────────
    print("\n[0] Health check...")
    r = requests.get(f"{BASE_URL}/health", timeout=5)
    assert r.status_code == 200, f"Health check failed: {r.status_code}"
    print(f"    OK — {r.json()}")

    # ── Load sample data ──────────────────────────────────────────────────────
    kyc_records  = load_customer_kyc()
    case_mgmt    = load_case_management()
    transactions = load_transactions()
    alerts       = load_alerts()

    case_id = case_mgmt["case_id"]
    print(f"\n    Case ID      : {case_id}")
    print(f"    Typology hint: {case_mgmt['typology_guess']}")
    print(f"    Transactions : {len(transactions)}")
    print(f"    Alerts       : {len(alerts)}")
    print(f"    KYC records  : {len(kyc_records)}")

    # ── 1. Seed state directly — bypass Agent 1 and S3 entirely ─────────────
    print(f"\n[1] Seeding pre-classified state (bypassing S3/Agent 1)...")

    seed_payload = {
        "case_id":          case_id,
        "sar_worthy":       True,
        "confidence_score": 0.88,
        "typology":         "Funnel Account",
        "risk_score":       0.79,
    }
    r = requests.post(f"{BASE_URL}/test/seed", json=seed_payload, timeout=10)
    if r.status_code != 200:
        print(f"    FAIL: seed endpoint returned {r.status_code} — {r.text[:200]}")
        sys.exit(1)
    seed_result = r.json()
    print(f"    Seeded case    : {seed_result['seeded']}")
    print(f"    SAR Worthy     : {seed_result['sar_worthy']}")
    print(f"    Typology       : {seed_result['typology']}")

    # ── 2. Call 2 — POST /analyse with structured case ────────────────────────
    print(f"\n[2] POST /analyse with structured case from sample inputs...")

    structured_case = build_structured_case(kyc_records, case_mgmt, transactions)
    analyse_payload = {
        "case_id":         case_id,
        "structured_case": structured_case,
    }

    print(f"    Sending {len(structured_case['transactions'])} transactions, "
          f"{len(structured_case['accounts'])} accounts, "
          f"{len(structured_case['banks'])} banks")

    r = requests.post(f"{BASE_URL}/analyse", json=analyse_payload, timeout=120)

    if r.status_code != 200:
        print(f"    FAIL: {r.status_code} — {r.text[:500]}")
        sys.exit(1)

    result = r.json()

    # ── Print raw JSON response ───────────────────────────────────────────────
    print("\n" + "=" * 65)
    print("RAW JSON RESPONSE FROM /analyse")
    print("=" * 65)
    print(json.dumps(result, indent=2, default=str))
    print(f"  Compliance Passed : {result['compliance_passed']}")
    print(f"  Quality Score     : {result['quality_score']:.4f}")
    print(f"  Typology          : {result['typology']}")
    print(f"  Errors            : {len(result.get('errors', []))}")

    # SAR sections
    sar = result.get("sar_sections", {})
    if sar:
        print("\n  SAR SECTIONS:")
        for section_key, section_val in sar.items():
            print(f"\n  [{section_key}]")
            if isinstance(section_val, str):
                # Prose narrative — print with wrapping
                print("    " + section_val.replace("\n", "\n    "))
            elif isinstance(section_val, list):
                for item in section_val:
                    print(f"    {item}")
            elif isinstance(section_val, dict):
                for k, v in section_val.items():
                    print(f"    {k}: {v}")
    else:
        print("\n  SAR SECTIONS: (empty)")

    # Reasoning traces
    traces = result.get("reasoning_traces", [])
    a5_traces = [t for t in traces if "trace_id" in t]
    print(f"\n  REASONING TRACES ({len(a5_traces)} entries):")
    if a5_traces:
        for t in a5_traces:
            print(f"    [{t.get('trace_id')}] {t.get('narrative_claim','')[:80]}")
            print(f"           rule={t.get('rule_id')} | severity={t.get('severity')}")
            print(f"           data={t.get('source_data_field','')[:80]}")
    else:
        print("    (none)")

    # Cognitive event flow
    cef = result.get("cognitive_event_flow", {})
    if cef and cef.get("fund_flow_summary"):
        print(f"\n  COGNITIVE EVENT FLOW:")
        print(f"    Fund Flow : {cef.get('fund_flow_summary','')}")
        print(f"    Hypothesis: {cef.get('analyst_hypothesis','')[:200]}")
        events = cef.get("event_sequence", [])
        if events:
            print(f"    Events ({len(events)}):")
            for ev in events:
                print(f"      [{ev.get('date','?')}] {ev.get('description','')}")

    if result.get("errors"):
        print(f"\n  PIPELINE ERRORS:")
        for e in result["errors"]:
            print(f"    {e}")

    print("\n" + "=" * 65)
    print("TEST COMPLETE")
    print("=" * 65)


if __name__ == "__main__":
    run_test()
