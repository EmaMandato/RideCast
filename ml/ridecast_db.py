"""RideCast - shared database connection."""
from sqlalchemy import create_engine

CONN_URL = (
    "mssql+pyodbc://@localhost/RideCast"
    "?driver=ODBC+Driver+18+for+SQL+Server"
    "&trusted_connection=yes&TrustServerCertificate=yes"
)


def get_engine():
    # fast_executemany speeds up bulk inserts (to_sql)
    return create_engine(CONN_URL, fast_executemany=True)