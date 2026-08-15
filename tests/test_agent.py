"""Tests for the code-level guarantees in agent.py — added because prompt-only
instructions proved unreliable, so these must be tested independently of any
live model call."""
from src.airport_agent.agent import _missing_ambiguity_disclosures


def _call(name, **args):
    return {"name": name, "args": args, "result": {}}


def test_appends_note_when_answer_is_silent_on_alternatives():
    calls = [_call("compare_airports", iata_a="LAX", iata_b="SNA")]
    notes = _missing_ambiguity_disclosures("LAX is busier than SNA.", calls)
    assert len(notes) == 1
    assert "Los Angeles" in notes[0]


def test_no_note_when_answer_already_names_an_alternative():
    calls = [_call("get_airport_metrics", iata="LAX")]
    answer = "LAX is the primary LA airport; BUR and ONT also serve the area."
    assert _missing_ambiguity_disclosures(answer, calls) == []


def test_no_note_for_unambiguous_airport():
    calls = [_call("get_airport_metrics", iata="ANC")]
    assert _missing_ambiguity_disclosures("ANC handles mostly domestic traffic.", calls) == []


def test_no_note_when_every_group_member_already_queried():
    """Chicago's group has exactly two members — querying both leaves
    nothing left to disclose. Regression case for the bug caught by
    comparing this function against tools.py's independent implementation:
    an empty 'others' list must not produce a malformed note."""
    calls = [_call("get_airport_metrics", iata="ORD"), _call("get_airport_metrics", iata="MDW")]
    assert _missing_ambiguity_disclosures("ORD and MDW both serve Chicago.", calls) == []


def test_ignores_rank_airports_calls_without_iata_args():
    """rank_airports results carry airports under result['results'], not an
    iata/iata_a/iata_b arg — this function only inspects args, so it should
    simply find nothing to disclose rather than erroring."""
    calls = [_call("rank_airports", region="New England", top_n=5)]
    assert _missing_ambiguity_disclosures("Boston (BOS) ranks highest.", calls) == []
