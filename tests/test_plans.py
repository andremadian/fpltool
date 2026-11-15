"""Tests for brief.plans: team-level gain and scenario planning."""
import pytest

from brief import plans
from brief.optimise import optimise
from brief.plans import best_xi_total, team_gain
from tests.conftest import SQUAD_IDS, make_solution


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


# ---- solve_plan: nesting, escape hatch, priority sells -------------------------------------

E = frozenset()


def _fake_guardrail(monkeypatch, table: dict) -> list:
    """Replace the guardrail solve with a lookup on (keep_in, keep_out); None means infeasible."""
    calls: list = []

    def fake(*args, keep_in=E, keep_out=E, **kwargs):
        """Return the canned plan for these keep sets."""
        key = (frozenset(keep_in), frozenset(keep_out))
        calls.append(key)
        sol = table[key]
        if sol is None:
            raise RuntimeError("infeasible")
        return sol, False

    monkeypatch.setattr(plans, "optimise_with_guardrail", fake)
    return calls


def _plan(players, projs, my_squad, window, ft=2, hits=0, base=None, sells=None):
    """solve_plan with neutral weights."""
    return plans.solve_plan(projs, players, my_squad, window, ft, hits, None, {}, base,
                            sells or {})


def test_nested_plan_keeps_base_moves(monkeypatch, players, projs, my_squad, window):
    """The 2-FT plan keeps the 1-FT move when the free plan is only slightly better."""
    base = make_solution([(21, 23)], 105.0)
    calls = _fake_guardrail(monkeypatch, {
        (frozenset({23}), frozenset({21})): make_solution([(21, 23), (22, 24)], 110.0),
        (E, E): make_solution([(21, 24), (22, 25)], 111.0),
    })
    res = _plan(players, projs, my_squad, window, base=base)
    assert sorted(res.solution.transfers_in) == [23, 24] and res.plan_note is None
    assert (frozenset({23}), frozenset({21})) in calls


def test_escape_hatch_when_free_plan_clearly_better(monkeypatch, players, projs, my_squad, window):
    """A free plan more than 2.0 better replaces the nested one and says so."""
    base = make_solution([(21, 23)], 105.0)
    _fake_guardrail(monkeypatch, {
        (frozenset({23}), frozenset({21})): make_solution([(21, 23), (22, 24)], 110.0),
        (E, E): make_solution([(21, 24), (22, 25)], 112.5),
    })
    res = _plan(players, projs, my_squad, window, base=base)
    assert sorted(res.solution.transfers_in) == [24, 25]
    assert res.plan_note == "Changes the smaller plan: P24 + P25 instead of P23, +2.5 over 5 GWs."


def test_escape_hatch_threshold_is_strict(monkeypatch, players, projs, my_squad, window):
    """Exactly 2.0 better is not enough: the nested plan stays."""
    base = make_solution([(21, 23)], 105.0)
    _fake_guardrail(monkeypatch, {
        (frozenset({23}), frozenset({21})): make_solution([(21, 23), (22, 24)], 110.0),
        (E, E): make_solution([(21, 24), (22, 25)], 112.0),
    })
    res = _plan(players, projs, my_squad, window, base=base)
    assert sorted(res.solution.transfers_in) == [23, 24] and res.plan_note is None


def test_empty_base_never_writes_plan_note(monkeypatch, players, projs, my_squad, window):
    """A base plan that held makes the next plan a plain free solve."""
    calls = _fake_guardrail(monkeypatch, {(E, E): make_solution([(21, 24)], 108.0)})
    res = _plan(players, projs, my_squad, window, base=make_solution([], 100.0))
    assert res.solution.transfers_in == [24] and res.plan_note is None
    assert calls == [(E, E)]


def test_priority_sell_taken_within_tie(monkeypatch, players, projs, my_squad, window):
    """Selling the injured player costs 1.5 (<= 2.0): sell him."""
    _fake_guardrail(monkeypatch, {
        (E, E): make_solution([(21, 23)], 110.0),
        (E, frozenset({22})): make_solution([(22, 23)], 108.5),
    })
    res = _plan(players, projs, my_squad, window, ft=1, sells={22: 2})
    assert 22 in res.solution.transfers_out and res.sell_costs == {}


def test_priority_sell_held_with_cost(monkeypatch, players, projs, my_squad, window):
    """Selling costs 3.4: keep the plan and record the cost."""
    _fake_guardrail(monkeypatch, {
        (E, E): make_solution([(21, 23)], 110.0),
        (E, frozenset({22})): make_solution([(22, 23)], 106.6),
    })
    res = _plan(players, projs, my_squad, window, ft=1, sells={22: 2})
    assert res.sell_costs == {22: pytest.approx(3.4)} and 22 in res.solution.squad


def test_priority_sells_tried_one_at_a_time(monkeypatch, players, projs, my_squad, window):
    """Two injured, one transfer: the longer-out one is sold, the other can't be."""
    _fake_guardrail(monkeypatch, {
        (E, E): make_solution([], 110.0),
        (E, frozenset({22})): make_solution([(22, 23)], 109.0),
        (E, frozenset({22, 21})): None,
    })
    res = _plan(players, projs, my_squad, window, ft=1, sells={21: 2, 22: 3})
    assert 22 in res.solution.transfers_out and res.sell_costs == {21: None}


def _fake_weighted(monkeypatch, steered: dict, raw: dict) -> None:
    """Guardrail fake that answers differently with rival weights ({}: raw) and without."""
    def fake(*args, keep_in=E, keep_out=E, **kwargs):
        """Raw table for neutral weights, steered table otherwise."""
        table = raw if not args[7] else steered
        return table[(frozenset(keep_in), frozenset(keep_out))], False
    monkeypatch.setattr(plans, "optimise_with_guardrail", fake)


def test_escape_ignores_rival_steering(monkeypatch, players, projs, my_squad, window):
    """Steering cost 1.9 on the nested plan; un-nesting is only worth 0.3 raw: stay nested."""
    nested = (frozenset({23}), frozenset({21}))
    free = make_solution([(21, 26), (22, 25)], 110.2)
    _fake_weighted(monkeypatch,
                   steered={nested: make_solution([(21, 23), (22, 24)], 108.0), (E, E): free},
                   raw={nested: make_solution([(21, 23), (22, 25)], 109.9), (E, E): free})
    res = plans.solve_plan(projs, players, my_squad, window, 2, 0, None, {99: 1.1},
                           make_solution([(21, 23)], 105.0), {})
    assert sorted(res.solution.transfers_in) == [23, 24] and res.plan_note is None


def test_no_escape_when_free_plan_keeps_base_moves(monkeypatch, players, projs, my_squad, window):
    """A 'free' plan that still contains the base move is not a change of plan: no note."""
    base = make_solution([(21, 23)], 105.0)
    _fake_guardrail(monkeypatch, {
        (frozenset({23}), frozenset({21})): make_solution([(21, 23), (22, 24)], 108.0),
        (E, E): make_solution([(21, 23), (22, 25)], 110.5),
    })
    res = _plan(players, projs, my_squad, window, base=base)
    assert sorted(res.solution.transfers_in) == [23, 24] and res.plan_note is None
