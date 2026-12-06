import pyodbc
import pandas as pd

conn = pyodbc.connect(
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=localhost;DATABASE=RideCast;"
    "Trusted_Connection=yes;TrustServerCertificate=yes;"
)

df = pd.read_sql("""
    SELECT COUNT(*) AS trips,
           MIN(started_at) AS first_trip,
           MAX(started_at) AS last_trip
    FROM dwh.FactTrip
""", conn)

print(df)
conn.close()