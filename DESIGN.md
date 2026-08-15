# Airport Investment Intelligence Agent — Design Notes

An AI agent that helps analysts identify US airports where modernization
investment is most likely to pay off, based on capacity pressure and demand.

**TL;DR**
- **Thesis:** renovation upside is highest where an airport is full, strained,
  growing, and carries a high-value passenger mix (see §1).
- **Scoring:** four weighted, peer-normalized signals combine into one
  score per airport — computed in SQL/Python, not by the model (see §2).
- **AI's role:** the LLM interprets questions, picks tools, and narrates
  results; it never computes a number itself (see §3).
- **Data:** BTS T-100 (2024–2025) + OurAirports, frozen into one local table
  at build time — no live API calls at query time (see §4).
- **Biggest caveat:** US-carrier data only, so international/gateway airports
  are understated (see §5).

---

## 1. Investment thesis

The brief asks which airports are best positioned for renovation "based on
increased flight and passenger capacity." I translated that into a testable
claim:

> Renovation upside is highest where an airport shows **latent demand it
> cannot currently serve**, **physical strain on existing infrastructure**,
> **durable demand growth**, and a **high-value passenger mix** that justifies
> premium terminal investment.

Each of those became a scoring component.

---

## 2. Scoring methodology

### Components and weights

- **Demand pressure — 30%.** `load_factor` (passengers ÷ seats). Full planes
  signal demand exceeding easy supply.
- **Congestion — 25%.** `ops_per_runway` (departures ÷ runways). A proxy for
  how hard existing infrastructure is working.
- **Growth — 25%.** Year-over-year passenger change, 2024 → 2025. Demand
  that's rising, not plateaued.
- **Yield potential — 20%.** `intl_pct` (international share of passengers).
  Higher spend-per-passenger justifies a premium build.

Weights sum to 1.0 (enforced by `_weights_ok`, covered by tests), so the
composite score is bounded [0, 1] and interpretable.

### Peer-group percentile ranking

**This is the most important design decision.** Each metric is converted to a
percentile rank *within the airport's own size class* (`large_airport` vs
`medium_airport`) using `PERCENT_RANK() OVER (PARTITION BY airport_type ...)`.

Two reasons:

1. **Comparability.** Load factor is 0–1, ops-per-runway is in the tens of
   thousands, international share is a percentage. Raw values can't be
   averaged — ops-per-runway would swamp everything by magnitude alone.
   Percentiles put all components on the same 0–1 scale.
2. **Surfacing hidden opportunities.** A raw ranking always puts Atlanta on
   top; the firm doesn't need a tool to learn that ATL is busy. Peer
   normalization reveals the *medium* airport running at the 97th percentile
   of its class — where an under-priced opportunity actually hides. In
   practice this surfaced airports like McAllen (MFE) into the top ranks
   alongside mega-hubs.

### Effect of the growth component

Adding growth materially reshuffled the ranking, which is evidence it carries
independent signal rather than duplicating the other components:

- **SFO rose to #1** — 6.2% YoY growth alongside high demand and yield.
- **EWR fell from #1 to #7** — near-perfect demand (1.0) and yield (0.978),
  but growth of only 0.247. The model correctly distinguishes "maxed out and
  static" from "maxed out and still climbing."
- **IAD entered the top 3** on growth alone (0.968), a secondary-hub story
  invisible without the second year of data.

Capacity pressure says an airport is full *today*; growth says it will be
fuller *tomorrow* — which is what justifies capital expenditure.

### Tunable weights

`score_airports(weights)` accepts custom weights, and the agent exposes them
as tool parameters. A user can ask "rank Texas airports weighting congestion
most heavily" and get a re-ranked answer. This is deliberate: the weights are
a *judgment*, not a fact, and the tool should make that judgment adjustable
rather than hiding it.

---

## 3. Architecture

**The load-bearing rule: the LLM routes and narrates; Python computes.**

Every figure in every answer originates from a SQL query or a scoring
function. The model's job is to (a) interpret the question and select a tool,
(b) fill in arguments, and (c) phrase the returned data. It performs no
arithmetic and holds no facts about the dataset — it *cannot*, having never
seen it.

This satisfies the "deterministic scoring, not only LLM output" requirement
structurally rather than by instruction: the same question yields the same
numbers every time, and every number is traceable to a query.

### Where AI is used

- Understanding natural language and resolving references — e.g. "Santa Ana"
  → SNA.
- Choosing which tool to call and filling in its arguments.
- Maintaining conversational context, so follow-ups resolve against prior
  turns.
- Explaining *why* an airport ranks where it does, by reading its real
  component scores.

### Where Python is used (everything else)

- Every metric, score, ranking, and comparison verdict returned to the user.

### Where the model is deliberately not trusted

The system prompt asks for plain symbols rather than LaTeX. Compliance was
inconsistent, so formatting is now enforced in code (`_clean()`) rather than
left to instruction. General principle: **when an LLM instruction is only
usually followed, enforce it in code.**

---

## 4. Data

**Sources**
- BTS T-100 Domestic & International Segment (US carriers), 2024 and 2025.
- OurAirports `airports.csv` / `runways.csv` — geography, codes, runway
  counts.

**Pipeline.** Data is gathered programmatically, computed once, and frozen.
`build.py` reduces ~750k raw carrier-route-month rows into a single
`airport_year_metrics` table of ~495 rows — one per airport. All queries at
runtime read this table.

**Why frozen rather than live.** Aviation capacity data describes completed
historical periods; it does not change between two questions in a
conversation. Querying a live API per request would add latency and
non-determinism for no analytical benefit. Reproducibility is the priority:
the same question must always produce the same score.

Live flight-position APIs (e.g. OpenSky) were evaluated and deliberately
excluded — a real-time snapshot cannot express chronic unmet demand or
multi-year congestion trends, which is what all four target questions
actually ask about.

---

## 5. Key tradeoffs

- **US carriers only.** T-100 covers US-flagged carriers; foreign carriers
  file separately. International and long-haul shares therefore *understate*
  true demand at gateway airports (JFK, MIA, SFO). Reported as a caveat on
  every relevant answer rather than silently absorbed.
- **Single-year growth.** Two years of data gives one YoY comparison, which
  is sensitive to one-off route or carrier changes. A 3–5 year CAGR would be
  more robust and is the natural extension.
- **Airports without prior-year data** are treated as 0% growth
  (`COALESCE(pax_yoy_growth, 0)`) rather than excluded, so new-service
  airports still rank but aren't rewarded for absent history.
- **Peer groups from OurAirports `type`**, not FAA hub category. Good enough
  at this scale; FAA NPIAS hub classification would be the more standard
  refinement.
- **Departures only.** Metrics measure each airport as a flight *origin*.
  This is standard for throughput but means arrival-side congestion isn't
  captured.
- **Runway count as the capacity denominator, not gates.** No clean free
  source exists for gate inventory, so `ops_per_runway` proxies for
  infrastructure strain. Gate-level data would sharpen the terminal-expansion
  case specifically.
- **Model choice.** `gemini-flash-lite-latest` was chosen for its generous
  free-tier quota (1,500 requests/day vs 20/day on the flagship Flash model).
  A production deployment would use a paid tier and a stronger model.
- **Load everything, query narrowly.** All ~495 airports are stored, not just
  those in the example questions — the tools are general capabilities over
  the full dataset, so the agent handles arbitrary airports, states, and
  comparisons. At 1000× this data volume the design would change to
  pre-aggregation in batch or querying remote Parquet in place with hot-slice
  caching; the current scale doesn't justify that complexity.

---

## 6. Uncertainty and scoping

Assumptions are carried as **data**, not prose. Every tool returns an
`assumptions` list alongside its results, and the system prompt requires the
model to surface them. This makes the caveats structural rather than
dependent on the model remembering to mention them.

The agent also flags ambiguity rather than guessing silently — asked to
"compare LA and Santa Ana," it states that it interpreted LA as LAX and names
the alternatives (BUR, LGB, ONT, VNY).

**What this agent does not model:** construction cost, land constraints,
regulatory or environmental approval, airline lease structures, metro
demographic growth, or origin-destination fare data. It identifies *where
demand pressure suggests investigation is warranted* — it does not price a
deal.

---

## 7. Testing

`tests/test_scoring.py` (9 tests) verifies that scores are bounded [0, 1],
that ranking is reproducible across runs, that results are correctly sorted,
that weights sum to 1.0 and cover every component, that changing weights
changes the ranking (proving they aren't decorative), and that the growth
component specifically influences the outcome.

The determinism test is the important one — it is the evidence behind the
claim that scoring is not LLM output. (It caught a real bug: tied composite
scores need an explicit tiebreaker, or their relative order silently depends
on the database's row-return order.)

---

## 8. Voice interface (bonus)

The brief lists voice as a bonus on top of the chat interface. Implemented
both directions, entirely client-side in the React app — no backend changes,
no new server dependencies. A transcribed question is sent through the same
`/chat` endpoint as a typed one; the backend can't tell the difference.

**Voice input.** The browser's native `SpeechRecognition` API transcribes
speech to text. Chrome/Edge only — Firefox and Safari don't implement it, so
the mic button is feature-detected and simply doesn't render there, rather
than showing something that silently fails.

Getting this reliable took more than wiring up the API:
- Chrome's `continuous` mode is unreliable in practice — it silently ends a
  session after a few seconds even mid-speech, with no error at all. Fixed
  by detecting an unexpected end and seamlessly restarting a fresh session,
  accumulating the transcript across restarts (capped, so a genuine
  mic/permission problem fails loudly instead of looping forever).
- There's a real startup lag between calling `.start()` and the mic actually
  capturing audio. The UI only shows "listening" once the browser confirms
  it's live (`onstart`), not the instant the button is clicked — otherwise
  the first word or two got clipped before the mic was hot.
- A silence timer (~2.5s) auto-stops and sends once the user stops talking,
  while tolerating normal mid-sentence pauses — the browser's own built-in
  endpointing was too aggressive and cut sentences off mid-way.

**Voice output.** Assistant answers can be read aloud via the browser's
`speechSynthesis` API — broader support than `SpeechRecognition` (works in
Firefox/Safari too) and far simpler, with none of the reliability issues
above. Markdown is stripped to plain, speakable text first — reading
`**53,875**` or a raw table row aloud verbatim sounds bad.

---

## 9. If I had more time

1. Extend to 3–5 years for a robust growth trend rather than single-year YoY.
2. Add an **addressability factor** from BTS On-Time Performance delay-cause
   data: weight down airports whose congestion is weather- or airspace-driven
   (which terminal investment cannot fix) and up those with carrier/ramp-side
   delays. SFO is the motivating case — its parallel runways are 750ft apart,
   so low-visibility conditions roughly halve arrival capacity. That's a
   runway-geometry constraint, and no terminal renovation addresses it.
3. Incorporate FAA Terminal Area Forecast for forward-looking demand and
   NPIAS development-cost estimates for capital context.
4. **Cache computed results, not raw data, keyed by query.** The current
   pipeline loads all ~495 airports into DuckDB once at build time (see §4,
   §5) — the right call at this volume, but it doesn't generalize to a much
   larger dataset. Note this can only be a *results* cache, not lazy fetching
   of raw source data scoped to the question: percentile ranking (§2) needs
   every peer airport's distribution to rank even one airport, so "load only
   the entity the user asked about" would break the scoring methodology
   itself. What does generalize is caching the already-computed answer for a
   given `(question scope, weights)`, so a repeated or follow-up question
   doesn't re-run the same aggregation — with the raw pipeline evolving
   toward the pre-aggregation/remote-Parquet approach noted in §5 once the
   underlying data no longer fits in one local table.
