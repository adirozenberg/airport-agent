# Airport Investment Intelligence Agent

A conversational agent that helps analysts identify US airports where
modernization investment is most likely to pay off — ranked and compared
using a deterministic, peer-normalized scoring model, with an LLM as the
interface on top.

See [DESIGN.md](DESIGN.md) for the scoring methodology, architecture, and
key tradeoffs.

---

## Prerequisites

- Python 3.12 (see [.python-version](.python-version))
- [uv](https://docs.astral.sh/uv/) for Python dependency management
- Node.js 18+ and npm, for the web UI
- A [Gemini API key](https://aistudio.google.com/apikey) (free tier is enough)

## Setup

### 1. Install Python dependencies

```bash
uv sync
```

### 2. Add your API key

Get a free key from [Google AI Studio](https://aistudio.google.com/apikey):
sign in with a Google account, click **Create API key**, and copy it.

```bash
cp .env.example .env
# then edit .env and set GEMINI_API_KEY=...
```

### 3. Build the data warehouse

The agent reads from a local DuckDB file computed from public data. This
file is gitignored, so it must be built once before the agent can answer
anything:

```bash
uv run python -m airport_agent.etl.download   # fetch OurAirports airports.csv / runways.csv
uv run python -m airport_agent.etl.build       # compute airport_year_metrics from raw data
```

`download.py` only fetches airport/runway reference data. The BTS T-100
flight-segment CSVs it joins against (`data/raw/t100_*.csv`) are committed
directly in this repo rather than fetched by a script — BTS TranStats
doesn't expose a stable static URL the way OurAirports does, so these ship
pre-downloaded; see [DESIGN.md §4](DESIGN.md#4-data) for the source. `build.py`
prints a row count when done, e.g. `Done. 495 airports for 2025; 484 have
growth data.`

## Running it

**Backend** (from the repo root):

```bash
uv run uvicorn airport_agent.api:app --reload --port 8000
```

**Frontend** (in a separate terminal):

```bash
cd web-ui
npm install
npm run dev
```

Then open the URL Vite prints (typically http://localhost:5173).

## Try asking

- "Which airports in New England are strong candidates for terminal expansion?"
- "Compare LA and Santa Ana airport congestion levels."
- "What is the percentage of long haul flights out of Anchorage airport?"
- "What is the unmet flight demand in SFO airport and why?"

Follow-ups work too — e.g. after a comparison, ask "What about San Diego?"

## Running the agent without the UI

For a quick sanity check without starting the API/frontend:

```bash
uv run python -m airport_agent.agent
```

This runs a short scripted conversation directly against Gemini and prints
the answers plus which deterministic tool calls backed each one.

## Tests

```bash
uv run pytest
```

Covers the scoring logic (determinism, bounded scores, weight sensitivity)
and the tools the agent calls (airport lookup, comparison, ranking —
including the region filter and ambiguous-airport disclosure).

## Project layout

```
src/airport_agent/
  agent.py       # Gemini chat session + system prompt; wires the LLM to the tools
  api.py         # FastAPI backend (POST /chat)
  tools.py       # Functions the LLM can call — all real data, no LLM arithmetic
  scoring.py     # Deterministic investment scoring (peer-percentile ranking)
  db.py          # DuckDB connection helper
  etl/           # download.py (fetch raw data) + build.py (compute the warehouse table)
web-ui/          # React + Vite chat interface
tests/           # pytest suite for scoring.py and tools.py
data/raw/        # T-100 CSVs committed; airports.csv/runways.csv gitignored (fetched by download.py)
data/warehouse/  # built DuckDB file (gitignored; produced by build.py)
```
