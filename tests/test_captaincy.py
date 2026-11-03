"""Tests for brief.captaincy: rival captain odds from habit plus this GW's projections."""
import math

from brief.captaincy import HABIT_WEIGHT, captain_probabilities
from brief.model import Projection


def _proj(pid: int, basis: float) -> Projection:
    """GW 10 projection with captain basis `basis`."""
    return Projection(pid, {10: basis}, {10: basis}, {10: 90.0})


def test_probabilities_sum_to_one_and_follow_projection_without_history() -> None:
    """No history: a pure softmax over the XI, so the higher basis gets e^1 times the odds."""
    projs = {1: _proj(1, 6.0), 2: _proj(2, 5.0)}
    probs = captain_probabilities([1, 2], [], projs, 10)
    assert math.isclose(sum(probs.values()), 1.0)
    assert math.isclose(probs[1] / probs[2], math.e)


def test_habit_keeps_last_captain_favourite_despite_worse_fixture() -> None:
    """A rival who captained P2 four weeks running still most likely captains him at -1 basis."""
    projs = {1: _proj(1, 6.1), 2: _proj(2, 5.1), 3: _proj(3, 3.0)}
    history = [(9, 2), (8, 2), (7, 2), (6, 2)]
    probs = captain_probabilities([1, 2, 3], history, projs, 10)
    assert max(probs, key=probs.get) == 2
    assert probs[2] > HABIT_WEIGHT  # all the habit mass plus a share of the model term
    assert math.isclose(sum(probs.values()), 1.0)


def test_recent_captaincy_counts_more_and_sold_captains_drop_out() -> None:
    """Last GW's captain outweighs an older one; a captain no longer in the XI gets nothing."""
    projs = {p: _proj(p, 5.0) for p in (1, 2, 3)}
    probs = captain_probabilities([1, 2], [(9, 1), (8, 2), (7, 3)], projs, 10)
    assert probs[1] > probs[2] and 3 not in probs
    assert math.isclose(sum(probs.values()), 1.0)


def test_empty_xi() -> None:
    """No XI, no odds."""
    assert captain_probabilities([], [(9, 1)], {}, 10) == {}
