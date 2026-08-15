import duckdb, pandas as pd, os
from google import genai
from dotenv import load_dotenv
from src.airport_agent.db import get_connection

load_dotenv()

print("duckdb:", duckdb.__version__)
print("pandas:", pd.__version__)
print("gemini key loaded:", bool(os.getenv("GEMINI_API_KEY")))

# Create the DuckDB file and write a trivial table
con = get_connection()
con.execute("CREATE OR REPLACE TABLE ping AS SELECT 42 AS answer")
print(con.execute("SELECT * FROM ping").df())
con.close()
print("DuckDB file created ✅")