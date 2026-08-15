import httpx
from ..config import DATA_RAW

OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data"

def _fetch(url: str, filename: str) -> None:
    """GET a public data file and save it to data/raw."""
    print(f"Fetching {filename} ...")
    r = httpx.get(url, timeout=30)
    r.raise_for_status()
    (DATA_RAW / filename).write_bytes(r.content)
    print(f"  saved {filename} ({len(r.content):,} bytes)")

def fetch_airports() -> None:
    _fetch(f"{OURAIRPORTS}/airports.csv", "airports.csv")

def fetch_runways() -> None:
    _fetch(f"{OURAIRPORTS}/runways.csv", "runways.csv")

if __name__ == "__main__":
    fetch_airports()
    fetch_runways()
    print("Done.")