import duckdb
from .config import DUCKDB_PATH

def get_connection(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """One place for all DB connections.
    ETL uses read-write; the agent's tools use read_only=True."""
    return duckdb.connect(str(DUCKDB_PATH), read_only=read_only)