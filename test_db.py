from config import VECTOR_DB_URL
import psycopg2

conn = psycopg2.connect(VECTOR_DB_URL)
cur = conn.cursor()

cur.execute("SELECT version();")
print("Connected:", cur.fetchone()[0])

cur.execute("SELECT COUNT(*) FROM sar_documents;")
print("Rows in sar_documents:", cur.fetchone()[0])

conn.close()
