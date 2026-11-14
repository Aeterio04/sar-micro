"""
testing/test_crypto_folder.py — Test Crypto Folder Integration
================================================================
Quick test to verify the pipeline can load cases from the crypto/ folder.

Usage:
    1. Place your 4 case files in the crypto/ folder:
       - account_transactions.csv
       - transaction_alerts.csv
       - customer_kyc.json
       - case_management.json
    
    2. Run this script:
       python testing/test_crypto_folder.py

The pipeline will automatically detect and use the crypto folder files.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from testing.pipeline import run_pipeline
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)

def test_crypto_folder():
    """
    Test the pipeline with crypto folder input.
    
    The pipeline will check crypto/ folder first, then fall back to S3 or
    transactions_csv if the folder doesn't have all required files.
    """
    
    # Check if crypto folder has files
    crypto_dir = _ROOT / "crypto"
    required_files = [
        "account_transactions.csv",
        "transaction_alerts.csv",
        "customer_kyc.json",
        "case_management.json",
    ]
    
    missing = [f for f in required_files if not (crypto_dir / f).exists()]
    
    if missing:
        print("\n" + "="*70)
        print("⚠️  CRYPTO FOLDER NOT READY")
        print("="*70)
        print(f"\nMissing files in crypto/ folder:")
        for f in missing:
            print(f"  ❌ {f}")
        print(f"\nPlease upload all 4 required files to: {crypto_dir}")
        print("\nSee crypto/README.md for file format examples.")
        print("="*70 + "\n")
        return
    
    print("\n" + "="*70)
    print("✅ CRYPTO FOLDER READY - All files found")
    print("="*70)
    for f in required_files:
        print(f"  ✓ {f}")
    print("="*70 + "\n")
    
    # Minimal state - no S3 or transactions_csv needed
    # The pipeline will automatically use crypto/ folder
    initial_state = {
        "case_id": "CASE-CRYPTO-TEST-001",
        "s3_bucket": "",  # Empty - will trigger crypto folder check
        "s3_prefix": "",
        "transactions_csv": "",
        # All other fields will be initialized by the pipeline
    }
    
    print("Starting pipeline with crypto folder input...\n")
    
    try:
        result = run_pipeline(initial_state)
        
        print("\n" + "="*70)
        print("PIPELINE RESULT")
        print("="*70)
        print(f"Case ID:          {result.get('case_id')}")
        print(f"SAR Worthy:       {result.get('sar_worthy')}")
        print(f"Confidence:       {result.get('confidence_score'):.4f}")
        print(f"Typology:         {result.get('typology')}")
        print(f"Risk Score:       {result.get('risk_score'):.4f}")
        print(f"Quality Score:    {result.get('quality_score', 0.0):.4f}")
        print(f"Compliance:       {result.get('compliance_passed')}")
        print(f"Revision Count:   {result.get('revision_count')}")
        
        errors = result.get('error_log', [])
        if errors:
            print(f"\nErrors ({len(errors)}):")
            for err in errors:
                print(f"  - {err}")
        
        print("="*70 + "\n")
        
        return result
        
    except Exception as e:
        print("\n" + "="*70)
        print("❌ PIPELINE FAILED")
        print("="*70)
        print(f"Error: {e}")
        print("="*70 + "\n")
        raise


if __name__ == "__main__":
    test_crypto_folder()
