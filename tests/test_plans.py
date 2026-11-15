"""Tests for brief.plans: team-level gain and scenario planning."""
import pytest

from brief.optimise import optimise
from brief.plans import best_xi_total, team_gain
from tests.conftest import SQUAD_IDS


def test_team_gain_zero_when_incoming_never_starts(players, projs, window, make_proj):
    """Injured bench mid (0 pts) -> 3-pt mid: in-vs-out says +15, team gain is 0."""
    projs[22] = make_proj(22, 0.0)
    projs[23] = make_proj(23, 3.0)
    squad = [23 if p == 22 else p for p in SQUAD_IDS]
    assert team_gain(squad, 22, 23, players, projs, window) == pytest.approx(0.0)


def test_team_gain_counts_xi_and_captain(players, projs, window, make_proj):
    """23 at 12/GW replaces starter 22 (5.05) and takes the armband from 33 (5.70)."""
    projs[23] = make_proj(23, 12.0)
    squad = [23 if p == 22 else p for p in SQUAD_IDS]
    assert team_gain(squad, 22, 23, players, projs, window) == pytest.approx(66.25)


def test_best_xi_total_matches_optimiser_hold(players, projs, my_squad, window):
    """With no transfers, the scorer agrees with the optimiser's raw_total."""
    hold = optimise(projs, players, my_squad, window, max_transfers=0, free_transfers=0)
    assert best_xi_total(list(SQUAD_IDS), players, projs, window) == pytest.approx(hold.raw_total)
