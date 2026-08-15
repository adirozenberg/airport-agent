"""Tests for the tools the agent calls directly — these are what the LLM's
function-calling actually invokes, so their correctness matters independently
of scoring.py."""
from src.airport_agent.tools import get_airport_metrics, compare_airports, rank_airports


def test_get_airport_metrics_found():
    """A known airport returns real data, not a placeholder."""
    data = get_airport_metrics("SFO")
    assert data["found"] is True
    assert data["iata"] == "SFO"
    assert data["passengers"] > 0
    assert 0.0 <= data["load_factor"] <= 1.0


def test_get_airport_metrics_not_found():
    """An unknown code fails clearly instead of returning empty/zeroed data."""
    data = get_airport_metrics("ZZZ")
    assert data["found"] is False
    assert "ZZZ" in data["message"]


def test_get_airport_metrics_is_case_and_space_insensitive():
    assert get_airport_metrics(" sfo ")["found"] is True


def test_get_airport_metrics_carries_ambiguity_note_for_multi_airport_metro():
    """LAX shares the LA basin with several other airports — the note must
    be attached automatically rather than left to the model to remember."""
    data = get_airport_metrics("LAX")
    assert any("Los Angeles" in a for a in data["assumptions"])


def test_get_airport_metrics_no_ambiguity_note_for_single_airport_metro():
    """Anchorage isn't part of any multi-airport group; no note should appear."""
    data = get_airport_metrics("ANC")
    assert not any("multiple commercial airports" in a for a in data["assumptions"])


def test_compare_airports_picks_the_correct_winner():
    """LAX is unambiguously busier and more congested than SNA in the data —
    the comparison verdict must point at the airport with the higher value."""
    result = compare_airports("LAX", "SNA")
    assert result["found"] is True
    assert result["comparison"]["busier (passengers)"] == "LAX"
    assert result["comparison"]["more_congested (ops_per_runway)"] == "LAX"


def test_compare_airports_missing_airport():
    result = compare_airports("LAX", "ZZZ")
    assert result["found"] is False
    assert "ZZZ" in result["message"]


def test_compare_airports_combines_ambiguity_notes_once_per_metro():
    """Both airports are in the LA basin group — the note should appear
    once, not once per airport."""
    result = compare_airports("LAX", "SNA")
    la_notes = [a for a in result["assumptions"] if "Los Angeles" in a]
    assert len(la_notes) == 1


def test_compare_airports_no_note_when_whole_group_already_named():
    """Chicago's ambiguous-metro group has exactly two members (ORD, MDW).
    Comparing both leaves no "other candidate" left to disclose — this must
    not produce a note with an empty candidate list."""
    result = compare_airports("ORD", "MDW")
    chicago_notes = [a for a in result["assumptions"] if "Chicago" in a]
    assert chicago_notes == []


def test_rank_airports_region_matches_per_state_union():
    """Filtering by region='New England' must return exactly the airports
    that filtering by each member state individually would return — this is
    the property that makes the region shortcut safe to trust."""
    region_result = rank_airports(region="New England", top_n=100)
    region_iatas = {r["iata"] for r in region_result["results"]}

    state_iatas = set()
    for state in ["CT", "ME", "MA", "NH", "RI", "VT"]:
        state_iatas |= {r["iata"] for r in rank_airports(state=state, top_n=100)["results"]}

    assert region_iatas == state_iatas
    assert region_iatas  # sanity: the region isn't empty


def test_rank_airports_unknown_region_fails_clearly():
    result = rank_airports(region="Narnia")
    assert result["found"] is False
    assert "Narnia" in result["message"]


def test_rank_airports_respects_top_n():
    result = rank_airports(top_n=3)
    assert len(result["results"]) == 3
