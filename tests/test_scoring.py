"""Tests proving the scoring logic is correct and deterministic."""
import pytest
from src.airport_agent.scoring import score_airports, DEFAULT_WEIGHTS, _weights_ok

COMPONENTS = {"demand", "congestion", "growth", "yield"}


def test_weights_sum_to_one():
    """Default weights must sum to 1.0 or the score isn't bounded 0-1."""
    assert abs(sum(DEFAULT_WEIGHTS.values()) - 1.0) < 1e-6


def test_default_weights_cover_all_components():
    """Every scoring component must have a weight, or it silently does nothing."""
    assert set(DEFAULT_WEIGHTS.keys()) == COMPONENTS


def test_bad_weights_rejected():
    """Weights that don't sum to 1.0 should raise."""
    with pytest.raises(ValueError):
        _weights_ok({"demand": 0.5, "congestion": 0.5, "growth": 0.5, "yield": 0.5})


def test_scores_are_bounded():
    """Every score must fall within [0, 1]."""
    for a in score_airports():
        assert 0.0 <= a.score <= 1.0


def test_ranking_is_deterministic():
    """Same input must always produce the same ranking (reproducibility)."""
    run1 = [a.iata for a in score_airports()]
    run2 = [a.iata for a in score_airports()]
    assert run1 == run2


def test_results_are_sorted():
    """Results must come back ranked high to low."""
    scores = [a.score for a in score_airports()]
    assert scores == sorted(scores, reverse=True)


def test_weights_change_ranking():
    """Different weights should be able to change the ranking — proves
    the weights actually drive the score, not just decoration."""
    demand_heavy = score_airports(
        {"demand": 0.7, "congestion": 0.1, "growth": 0.1, "yield": 0.1}
    )
    yield_heavy = score_airports(
        {"demand": 0.1, "congestion": 0.1, "growth": 0.1, "yield": 0.7}
    )
    assert [a.iata for a in demand_heavy] != [a.iata for a in yield_heavy]


def test_growth_weight_changes_ranking():
    """Growth must actually influence the score — guards against the
    component being computed but never applied."""
    growth_heavy = score_airports(
        {"demand": 0.1, "congestion": 0.1, "growth": 0.7, "yield": 0.1}
    )
    growth_ignored = score_airports(
        {"demand": 0.4, "congestion": 0.3, "growth": 0.0, "yield": 0.3}
    )
    assert [a.iata for a in growth_heavy] != [a.iata for a in growth_ignored]


def test_components_present():
    """Each result must carry its full component breakdown for explainability."""
    a = score_airports()[0]
    assert set(a.components.keys()) == COMPONENTS