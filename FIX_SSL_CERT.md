# Fix SSL Certificate Issue

The masking agent is failing because the PostgreSQL connection doesn't know where to find the SSL certificate.

## Solution

Update your `VECTOR_DB_URL` in `C:\projects\agentic\agentic.env` to include the `sslrootcert` parameter:

### Current format (probably):
```
VECTOR_DB_URL=postgresql://username:password@db-instance-sar.c4la6qw48uza.us-east-1.rds.amazonaws.com:5432/dbname?sslmode=require
```

### Fixed format:
```
VECTOR_DB_URL=postgresql://username:password@db-instance-sar.c4la6qw48uza.us-east-1.rds.amazonaws.com:5432/dbname?sslmode=require&sslrootcert=global-bundle.pem
```

The `_parse_db_url` function in `testing/nodes.py` will automatically resolve `global-bundle.pem` to the full path at the project root.

## Alternative: Skip SSL verification (NOT recommended for production)

If you just want to test locally without SSL:

```
VECTOR_DB_URL=postgresql://username:password@db-instance-sar.c4la6qw48uza.us-east-1.rds.amazonaws.com:5432/dbname?sslmode=disable
```

⚠️ Only use `sslmode=disable` for local testing, never in production!
