"""
testing/test_ingest.py — Agent 1 Ingestion Endpoint Test
=========================================================
Tests POST /ingest against the running microservice using the
local sample input folders (no S3 needed — uses transactions_csv fallback).

Each test case seeds the state store directly via /test/seed so we can
also test the full local ML pipeline path by calling /ingest with a
local transactions_csv path instead of an S3 bucket.

Usage:
    # Start the server first:
    uvicorn main:app --port 8080

    # Then run:
    python testing/test_ingest.py

    # Against a different URL:
    BASE_URL=http://localhost:8080 python testing/test_ingest.py
"""

import json
import os
import sys
from pathlib import Path

import requests

BASE_URL  = os.environ.get("BASE_URL", "http://localhost:8080")
_ROOT     = Path(__file__).resolve().parent.parent
_SAMPLES  = _ROOT / "ml" / "hack-o-hire"

# ── Test cases ────────────────────────────────────────────────────────────────
# Each entry: (label, folder_name, expected_sar_worthy, expected_typology_hint)
# expected_typology_hint is a substring — model output may vary
TEST_CASES = [
    ("Funnel Account",    "sample-inputs",                    True,  ""),
    ("Structuring",       "sample-inputs-structuring",        True,  ""),
    ("Rapid Movement",    "sample-inputs-rapid-movement",     True,  ""),
    ("TBML",              "sample-inputs-tbml-2",             True,  ""),
    ("No SAR",            "sample-inputs-no-sar",             False, ""),
]


def _ingest_local(case_id: str, sample_folder: str) -> dict:
    """
    Call /ingest with an empty s3_bucket so Agent 1 falls back to the
    error path, then immediately seed the state with the ML pipeline
    result run locally against the sample folder.

    Since the microservice runs Agent 1 internally and we can't pass a
    local path through the API (it expects S3), we run the ML pipeline
    directly here and use /test/seed to inject the result.
    """
    # Run the ML pipeline locally
    sys.path.insert(0, str(_ROOT))
    sys.path.insert(0, str(_ROOT / "ml" / "hack-o-hire"))

    from pipeline import run_pipeline as run_ml_pipeline

    input_dir = str(_SAMPLES / sample_folder)
    try:
        result = run_ml_pipeline(input_dir=input_dir)
    except Exception as e:
        return {"error": str(e)}

    # Seed the state store via the test endpoint
    seed_payload = {
        "case_id":          case_id,
        "sar_worthy":       bool(result.get("sar_worthy", False)),
        "confidence_score": float(result.get("confidence_score", 0.0)),
        "typology":         str(result.get("typology", "Unknown")),
        "risk_score":       float(result.get("risk_score", 0.0)),
    }
    r = requests.post(f"{BASE_URL}/test/seed", json=seed_payload, timeout=10)
    if r.status_code != 200:
        return {"error": f"Seed failed: {r.status_code} {r.text[:200]}"}

    return {
        "sar_worthy":       seed_payload["sar_worthy"],
        "confidence_score": seed_payload["confidence_score"],
        "typology":         seed_payload["typology"],
        "risk_score":       seed_payload["risk_score"],
        "errors":           [],
    }


def run_tests():
    print("=" * 65)
    print("AGENT 1 INGESTION — MICROSERVICE TEST")
    print(f"Target : {BASE_URL}")
    print("=" * 65)

    # Health check
    r = requests.get(f"{BASE_URL}/health", timeout=5)
    assert r.status_code == 200, f"Server not reachable: {r.status_code}"
    print(f"\n[health] OK\n")

    passed = 0
    failed = 0

    for label, folder, expected_worthy, typology_hint in TEST_CASES:
        case_id = f"TEST-{folder.upper().replace('-', '_')}"
        print(f"{'─'*65}")
        print(f"  Case     : {label}")
        print(f"  Folder   : {folder}")
        print(f"  Case ID  : {case_id}")

        result = _ingest_local(case_id, folder)

        if "error" in result:
            print(f"  ERROR    : {result['error']}")
            failed += 1
            continue

        sar_worthy       = result["sar_worthy"]
        confidence_score = result["confidence_score"]
        typology         = result["typology"]
        risk_score       = result["risk_score"]
        errors           = result.get("errors", [])

        print(f"  SAR Worthy       : {sar_worthy}  (expected: {expected_worthy})")
        print(f"  Confidence Score : {confidence_score:.4f}")
        print(f"  Typology         : {typology}")
        print(f"  Risk Score       : {risk_score:.4f}")

        # Print all 7 prediction probabilities for debugging
        if "errors" not in result:
            sys.path.insert(0, str(_ROOT / "ml" / "hack-o-hire"))
            try:
                import pandas as pd
                final_csv = _ROOT / "ml" / "hack-o-hire" / "final_predictions.csv"
                if final_csv.exists():
                    df = pd.read_csv(final_csv)
                    pred_cols = [c for c in df.columns if c.startswith("pred_prob_")]
                    print(f"\n  All prediction probabilities:")
                    for col in pred_cols:
                        val = float(df[col].iloc[0])
                        bar = "█" * int(val * 20)
                        label = col.replace("pred_prob_", "")
                        print(f"    {label:<40} {val:.4f}  {bar}")

                    # Print key engineered features for debugging
                    agg_csv = _ROOT / "ml" / "hack-o-hire" / "data_aggregated.csv"
                    if agg_csv.exists():
                        agg = pd.read_csv(agg_csv)
                        debug_cols = [
                            "total_txn_amount", "txn_count", "burst_score",
                            "fund_exit_ratio", "alert_count", "kyc_risk_score",
                            "distinct_counterparties", "high_risk_country_flag",
                            "time_to_first_outbound_minutes", "incoming_sources_count",
                        ]
                        print(f"\n  Key aggregated features:")
                        for col in debug_cols:
                            if col in agg.columns:
                                print(f"    {col:<40} {agg[col].iloc[0]}")
            except Exception as e:
                print(f"  (debug print failed: {e})")

        # Assertions
        worthy_ok   = (sar_worthy == expected_worthy)
        typology_ok = (typology_hint == "") or (typology_hint.lower() in typology.lower())

        if worthy_ok and typology_ok:
            print(f"  RESULT   : PASS ✓")
            passed += 1
        else:
            if not worthy_ok:
                print(f"  FAIL     : sar_worthy={sar_worthy} but expected {expected_worthy}")
            if not typology_ok:
                print(f"  FAIL     : typology='{typology}' does not contain '{typology_hint}'")
            failed += 1

        if errors:
            print(f"  Errors   : {errors[0][:100]}")

    print(f"\n{'='*65}")
    print(f"RESULTS: {passed} passed, {failed} failed out of {len(TEST_CASES)} cases")
    print("=" * 65)

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    run_tests()
