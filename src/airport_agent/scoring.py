"""Deterministic investment scoring for airports.

Each airport is scored on four components, percentile-ranked WITHIN its
peer group (airport_type), then combined via a weighted sum. Weights are
explicit and tunable so the scoring is a transparent judgment, not a black box.
"""
from dataclasses import dataclass, field
from .db import get_connection

# Default component weights. Must sum to 1.0.
# Rationale (see DESIGN.md):
#   demand    - full planes signal latent demand a renovation could serve
#   congestion- strained runways signal capacity pressure
#   growth    - rising YoY passengers signals demand that's durable, not one-off
#   yield     - international/long-haul share signals high-value passengers
DEFAULT_WEIGHTS = {
    "demand": 0.30,
    "congestion": 0.25,
    "growth": 0.25,
    "yield": 0.20,
}

# Minimum passengers to be scored (drops noisy tiny airports).
MIN_PASSENGERS = 100_000


@dataclass
class AirportScore:
    iata: str
    city: str
    state: str
    airport_type: str
    score: float
    components: dict = field(default_factory=dict)


def _weights_ok(weights: dict) -> None:
    total = sum(weights.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"Weights must sum to 1.0, got {total}")


def score_airports(weights: dict | None = None) -> list[AirportScore]:
    """Return all scored airports, ranked high to low.

    Percentiles are computed within airport_type (peer group), so a medium
    airport is compared to mediums, a large to larges.
    """
    weights = weights or DEFAULT_WEIGHTS
    _weights_ok(weights)

    con = get_connection(read_only=True)
    rows = con.execute(f"""
        WITH pct AS (
            SELECT
                iata, city, state, airport_type,
                PERCENT_RANK() OVER (PARTITION BY airport_type ORDER BY load_factor)    AS demand,
                PERCENT_RANK() OVER (PARTITION BY airport_type ORDER BY ops_per_runway) AS congestion,
                PERCENT_RANK() OVER (PARTITION BY airport_type ORDER BY COALESCE(pax_yoy_growth, 0)) AS growth,
                PERCENT_RANK() OVER (PARTITION BY airport_type ORDER BY intl_pct)       AS yield_
            FROM airport_year_metrics
            WHERE passengers >= {MIN_PASSENGERS}
        )
        SELECT iata, city, state, airport_type, demand, congestion, growth, yield_
        FROM pct
    """).fetchall()
    con.close()

    scored: list[AirportScore] = []
    for iata, city, state, atype, demand, congestion, growth, yield_ in rows:
        components = {
            "demand": round(demand, 3),
            "congestion": round(congestion, 3),
            "growth": round(growth, 3),
            "yield": round(yield_, 3),
        }
        total = (
            weights["demand"] * demand
            + weights["congestion"] * congestion
            + weights["growth"] * growth
            + weights["yield"] * yield_
        )
        scored.append(AirportScore(
            iata=iata, city=city, state=state, airport_type=atype,
            score=round(total, 3), components=components,
        ))

    # Secondary sort key (iata) breaks ties deterministically — DuckDB gives no
    # ordering guarantee for rows with an equal score, and Python's sort is
    # stable, so without this the order of tied airports varies across runs.
    scored.sort(key=lambda a: (-a.score, a.iata))
    return scored


if __name__ == "__main__":
    top = score_airports()[:10]
    print(f"Top {len(top)} airports by investment score:\n")
    for a in top:
        print(f"  {a.iata}  {a.city:20s} {a.airport_type:14s} "
              f"score={a.score:.3f}  {a.components}")