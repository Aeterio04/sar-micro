# Crypto Folder - Case Input Files

This folder is used for local development and testing of crypto-related SAR cases.

## Purpose

The pipeline checks this folder **first** before attempting S3 or other fallback methods. This allows you to quickly test cases without needing S3 credentials or network access.

## Required Files

Place the following 4 files in this folder for the pipeline to process:

1. **account_transactions.csv** - Transaction history for the account
2. **transaction_alerts.csv** - Alerts triggered by the monitoring system
3. **customer_kyc.json** - Customer KYC information
4. **case_management.json** - Case metadata and management info

## Usage

1. Upload your crypto case files to this folder
2. Run the pipeline - it will automatically detect and use these files
3. The pipeline will log: `Agent 1 [CASE-ID] — using crypto folder: /path/to/crypto`

## Priority Order

The pipeline resolves input files in this order:

1. **crypto/ folder** (this folder) - checked first
2. **S3 bucket** - production path
3. **transactions_csv** - legacy testing fallback

## File Format Examples

### account_transactions.csv
```csv
account_id,transaction_date,amount,currency,type,counterparty
ACC-001,2026-01-15,50000,USD,CREDIT,Crypto Exchange A
ACC-001,2026-01-16,48000,USD,DEBIT,Wallet XYZ123
```

### transaction_alerts.csv
```csv
alert_id,account_id,alert_type,severity,triggered_date
ALT-001,ACC-001,HIGH_VALUE,HIGH,2026-01-15
ALT-002,ACC-001,RAPID_MOVEMENT,MEDIUM,2026-01-16
```

### customer_kyc.json
```json
{
  "customer_id": "CUST-001",
  "riskRating": "HIGH",
  "customerType": "individual",
  "nationality": "US",
  "pepFlag": false,
  "previousSarCount": 0
}
```

### case_management.json
```json
{
  "case_id": "CASE-CRYPTO-001",
  "created_date": "2026-01-20",
  "assigned_analyst": "analyst@bank.com",
  "priority": "HIGH",
  "status": "PENDING_REVIEW"
}
```

## Notes

- All 4 files must be present for the pipeline to use this folder
- If any file is missing, the pipeline will fall back to S3 or transactions_csv
- Files are read directly from this folder (no copying or temp directories)
- This folder is gitignored to prevent committing sensitive case data
