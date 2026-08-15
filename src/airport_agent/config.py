from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_RAW = ROOT / "data" / "raw"
DATA_WAREHOUSE = ROOT / "data" / "warehouse"
DUCKDB_PATH = DATA_WAREHOUSE / "airports.duckdb"

# Analysis assumptions — surfaced in answers so they're never hidden
LONG_HAUL_MILES = 3000
CURRENT_YEAR = 2025

DATA_RAW.mkdir(parents=True, exist_ok=True)
DATA_WAREHOUSE.mkdir(parents=True, exist_ok=True)