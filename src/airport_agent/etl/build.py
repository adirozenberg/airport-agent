"""Build the airport_year_metrics table from raw T-100 + OurAirports data."""
from ..config import DATA_RAW, LONG_HAUL_MILES, CURRENT_YEAR
from ..db import get_connection

YEARS = [2024, 2025]
PRIOR_YEAR = 2024


def build_flights_view(con) -> None:
    """Stack domestic + international T-100 across all years into one view."""
    parts = []
    for year in YEARS:
        dom = (DATA_RAW / f"t100_{year}.csv").as_posix()
        intl = (DATA_RAW / f"t100_international_{year}.csv").as_posix()
        parts.append(f"""
            SELECT origin, dest, passengers, seats,
                   departures_performed AS departures, distance, class, year, month,
                   'US' AS origin_country, 'US' AS dest_country, 'domestic' AS scope
            FROM '{dom}' WHERE class = 'F' AND passengers > 0
        """)
        parts.append(f"""
            SELECT origin, dest, passengers, seats,
                   departures_performed AS departures, distance, class, year, month,
                   origin_country, dest_country, 'international'
            FROM '{intl}' WHERE class = 'F' AND passengers > 0
        """)
    con.execute("CREATE OR REPLACE VIEW flights AS " + " UNION ALL ".join(parts))


def build_metrics_table(con) -> None:
    """One row per airport for CURRENT_YEAR, with KPIs, growth, and geography."""
    airports = (DATA_RAW / "airports.csv").as_posix()
    runways = (DATA_RAW / "runways.csv").as_posix()
    con.execute(f"""
        CREATE OR REPLACE TABLE airport_year_metrics AS
        WITH flight_metrics AS (
            SELECT
                origin AS iata, year,
                SUM(passengers) AS passengers,
                SUM(seats) AS seats,
                SUM(departures) AS departures,
                ROUND(SUM(passengers)::DOUBLE / NULLIF(SUM(seats), 0), 3) AS load_factor,
                ROUND(100.0 * SUM(CASE WHEN distance >= {LONG_HAUL_MILES} THEN passengers ELSE 0 END)
                      / NULLIF(SUM(passengers), 0), 1) AS long_haul_pct,
                ROUND(100.0 * SUM(CASE WHEN scope = 'international' THEN passengers ELSE 0 END)
                      / NULLIF(SUM(passengers), 0), 1) AS intl_pct
            FROM flights
            GROUP BY origin, year
        ),
        growth AS (
            SELECT
                cur.iata,
                ROUND(100.0 * (cur.passengers - prior.passengers)
                      / NULLIF(prior.passengers, 0), 1) AS pax_yoy_growth
            FROM flight_metrics cur
            JOIN flight_metrics prior
              ON prior.iata = cur.iata AND prior.year = {PRIOR_YEAR}
            WHERE cur.year = {CURRENT_YEAR}
        ),
        geo AS (
            SELECT iata_code, ident AS icao, municipality AS city,
                   REPLACE(iso_region, 'US-', '') AS state,
                   type AS airport_type
            FROM '{airports}'
            WHERE iso_country = 'US'
              AND type IN ('large_airport', 'medium_airport')
        ),
        runway_counts AS (
            SELECT airport_ident, COUNT(*) AS runway_count
            FROM '{runways}'
            WHERE closed = 0 OR closed IS NULL
            GROUP BY airport_ident
        )
        SELECT
            f.iata, f.year, g.city, g.state, g.airport_type,
            f.passengers, f.seats, f.departures,
            f.load_factor, f.long_haul_pct, f.intl_pct,
            gr.pax_yoy_growth,
            r.runway_count,
            ROUND(f.departures::DOUBLE / NULLIF(r.runway_count, 0), 0) AS ops_per_runway
        FROM flight_metrics f
        INNER JOIN geo g ON f.iata = g.iata_code
        LEFT JOIN runway_counts r ON g.icao = r.airport_ident
        LEFT JOIN growth gr ON gr.iata = f.iata
        WHERE f.year = {CURRENT_YEAR}
    """)


def main() -> None:
    con = get_connection()
    print("Building flights view ...")
    build_flights_view(con)
    print("Building airport_year_metrics table ...")
    build_metrics_table(con)
    n = con.execute("SELECT COUNT(*) FROM airport_year_metrics").fetchone()[0]
    g = con.execute(
        "SELECT COUNT(*) FROM airport_year_metrics WHERE pax_yoy_growth IS NOT NULL"
    ).fetchone()[0]
    print(f"Done. {n} airports for {CURRENT_YEAR}; {g} have growth data.")
    con.close()


if __name__ == "__main__":
    main()