"""Tools the agent can call. Each returns real data from the warehouse
plus its assumptions and caveats, so uncertainty is carried as data."""
from .db import get_connection
from .config import LONG_HAUL_MILES, CURRENT_YEAR
from .scoring import DEFAULT_WEIGHTS, score_airports

# Named multi-state regions, so a question like "New England" resolves to a
# single deterministic filter instead of the model calling rank_airports once
# per state and merging results itself.
REGIONS = {
    "new england": ["CT", "ME", "MA", "NH", "RI", "VT"],
    "mid-atlantic": ["NY", "NJ", "PA", "DE", "MD", "VA", "WV"],
    "southeast": ["KY", "NC", "SC", "TN", "GA", "FL", "AL", "MS", "AR", "LA"],
    "midwest": ["OH", "IN", "IL", "MI", "WI", "MN", "IA", "MO", "ND", "SD", "NE", "KS"],
    "southwest": ["AZ", "NM", "OK", "TX"],
    "pacific northwest": ["WA", "OR"],
    "west coast": ["WA", "OR", "CA"],
}

# Metro areas served by more than one commercial airport, so a request for
# an ambiguous IATA code carries its alternatives as structured data. The
# system prompt asks the model to flag ambiguity in prose, but that alone
# proved unreliable in testing — surfacing it here piggybacks on the "always
# relay tool assumptions" behavior, which held up reliably where the bare
# prompt instruction didn't.
AMBIGUOUS_METRO_GROUPS = {
    "Los Angeles": ["LAX", "BUR", "LGB", "ONT", "SNA", "VNY"],
    "New York City": ["JFK", "LGA", "EWR"],
    "Washington DC": ["IAD", "DCA", "BWI"],
    "Chicago": ["ORD", "MDW"],
    "San Francisco Bay Area": ["SFO", "OAK", "SJC"],
    "Houston": ["IAH", "HOU"],
    "Dallas-Fort Worth": ["DFW", "DAL"],
    "Miami": ["MIA", "FLL"],
}


def _ambiguity_matches(iatas: list[str]) -> list[tuple[str, list[str], list[str]]]:
    """For each metro group touched by iatas, return (metro, matched, others).
    Skips groups where every member is already in iatas — nothing left to
    disclose. This is the single source of truth for ambiguity matching,
    shared by _ambiguity_notes below and agent.py's disclosure backstop, so
    the two can't independently drift out of sync."""
    matches = []
    for metro, codes in AMBIGUOUS_METRO_GROUPS.items():
        matched = [i for i in iatas if i in codes]
        if not matched:
            continue
        others = [c for c in codes if c not in matched]
        if not others:
            continue
        matches.append((metro, matched, others))
    return matches


def _ambiguity_notes(iatas: list[str]) -> list[str]:
    """One note per matched metro area naming the other airports serving it,
    so the model can surface alternatives without having to remember to."""
    return [
        f"{'/'.join(matched)} serves the {metro} area, which has multiple "
        f"commercial airports; other candidates include {', '.join(others)}."
        for metro, matched, others in _ambiguity_matches(iatas)
    ]


BASE_ASSUMPTIONS = [
    f"Long-haul defined as flights >= {LONG_HAUL_MILES} statute miles.",
    "Scheduled passenger service only (T-100 class F).",
    f"Metrics reflect departing flights for calendar year {CURRENT_YEAR}.",
    "Growth is year-over-year passenger change (2024 to 2025); a single-year "
    "comparison is sensitive to one-off route or carrier changes.",
    "International share covers US-carrier operations only; foreign carriers "
    "are not in this dataset.",
]

_METRICS_COLUMNS = [
    "iata", "city", "state", "airport_type", "passengers", "seats",
    "departures", "load_factor", "long_haul_pct", "intl_pct",
    "pax_yoy_growth", "runway_count", "ops_per_runway",
]


def _fetch_metrics_row(con, iata: str) -> dict | None:
    """Query one airport's metrics row using an already-open connection."""
    row = con.execute(f"""
        SELECT {', '.join(_METRICS_COLUMNS)}
        FROM airport_year_metrics
        WHERE iata = ?
    """, [iata]).fetchone()
    return dict(zip(_METRICS_COLUMNS, row)) if row else None


def get_airport_metrics(iata: str) -> dict:
    """Return all computed metrics for a single airport.

    Args:
        iata: 3-letter airport code, e.g. 'SFO'.
    """
    iata = iata.strip().upper()
    con = get_connection(read_only=True)
    data = _fetch_metrics_row(con, iata)
    con.close()

    if data is None:
        return {
            "found": False,
            "iata": iata,
            "message": f"No data for '{iata}'. It may not be a US large/medium "
                       f"commercial airport with scheduled service in {CURRENT_YEAR}.",
        }

    data["found"] = True
    data["assumptions"] = BASE_ASSUMPTIONS + _ambiguity_notes([iata])
    return data


def compare_airports(iata_a: str, iata_b: str) -> dict:
    """Compare two airports side by side on all key metrics.

    Args:
        iata_a: First airport code, e.g. 'LAX'.
        iata_b: Second airport code, e.g. 'SNA'.
    """
    iata_a, iata_b = iata_a.strip().upper(), iata_b.strip().upper()
    con = get_connection(read_only=True)
    row_a = _fetch_metrics_row(con, iata_a)
    row_b = _fetch_metrics_row(con, iata_b)
    con.close()

    missing = [code for code, row in ((iata_a, row_a), (iata_b, row_b)) if row is None]
    if missing:
        return {"found": False,
                "message": f"No data for: {', '.join(missing)}."}

    a = {**row_a, "found": True, "assumptions": BASE_ASSUMPTIONS + _ambiguity_notes([iata_a])}
    b = {**row_b, "found": True, "assumptions": BASE_ASSUMPTIONS + _ambiguity_notes([iata_b])}

    def cmp(metric: str) -> str:
        """Deterministic verdict: which airport is higher on this metric."""
        va, vb = a.get(metric), b.get(metric)
        if va is None or vb is None:
            return "unknown"
        if va == vb:
            return "equal"
        return iata_a if va > vb else iata_b

    return {
        "found": True,
        "airport_a": a,
        "airport_b": b,
        "comparison": {
            "more_congested (ops_per_runway)": cmp("ops_per_runway"),
            "fuller_planes (load_factor)": cmp("load_factor"),
            "more_international (intl_pct)": cmp("intl_pct"),
            "faster_growing (pax_yoy_growth)": cmp("pax_yoy_growth"),
            "busier (passengers)": cmp("passengers"),
        },
        "assumptions": BASE_ASSUMPTIONS + _ambiguity_notes([iata_a, iata_b]),
    }


def rank_airports(state: str | None = None, region: str | None = None,
                  top_n: int = 5,
                  demand_weight: float = DEFAULT_WEIGHTS["demand"],
                  congestion_weight: float = DEFAULT_WEIGHTS["congestion"],
                  growth_weight: float = DEFAULT_WEIGHTS["growth"],
                  yield_weight: float = DEFAULT_WEIGHTS["yield"]) -> dict:
    """Rank airports by investment score, optionally filtered to a US state
    or a named multi-state region.

    Args:
        state: Optional 2-letter US state code to filter by, e.g. 'MA'. Use
            this for a single state.
        region: Optional named multi-state region, e.g. 'New England'. Use
            this instead of calling the tool once per state when the question
            names a region. Supported: New England, Mid-Atlantic, Southeast,
            Midwest, Southwest, Pacific Northwest, West Coast.
        top_n: How many top airports to return.
        demand_weight: Weight on demand pressure (load factor). Default 0.30.
        congestion_weight: Weight on runway congestion. Default 0.25.
        growth_weight: Weight on year-over-year passenger growth. Default 0.25.
        yield_weight: Weight on international/long-haul yield. Default 0.20.
    """
    weights = {
        "demand": demand_weight,
        "congestion": congestion_weight,
        "growth": growth_weight,
        "yield": yield_weight,
    }
    try:
        scored = score_airports(weights)
    except ValueError as e:
        return {"found": False, "message": str(e)}

    states = None
    if region:
        states = REGIONS.get(region.strip().lower())
        if states is None:
            supported = ", ".join(sorted(r.title() for r in REGIONS))
            return {"found": False,
                    "message": f"Unknown region '{region}'. Supported regions: {supported}."}
    elif state:
        states = [state.strip().upper()]

    if states:
        scored = [a for a in scored if a.state in states]

    top = scored[:top_n]
    return {
        "found": bool(top),
        "state_filter": state,
        "region_filter": region,
        "states_included": states,
        "weights": weights,
        "results": [
            {"iata": a.iata, "city": a.city, "state": a.state,
             "airport_type": a.airport_type, "score": a.score,
             "components": a.components}
            for a in top
        ],
        "assumptions": BASE_ASSUMPTIONS + [
            "Scores are percentile ranks WITHIN peer group (airport size class).",
            "Weights are tunable; defaults weight demand most heavily.",
            "Airports without prior-year data are treated as 0% growth.",
        ],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(get_airport_metrics("SFO"), indent=2, default=str))