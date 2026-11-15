"""Scenario planning helpers: team-level transfer gain and nested FT/hit plans.

`team_gain` answers "what does this one move add to my team?": the best XI (plus captain)
the final squad can field, minus the best XI it could field with that move undone. Raw
points, no decay, no rival weights — the same scale as `Solution.raw_total`.
"""
import logging
from dataclasses import dataclass

from brief.model import Projection
from brief.optimise import HIT_COST, XI_RANGE, XI_SIZE, Solution, _points
from brief.rivals import optimise_with_guardrail
from brief.squad import MySquad
from brief.types import Player

log = logging.getLogger(__name__)

# A bigger plan keeps the smaller plan's moves unless dropping them is worth more than this
# (raw points over the window). Same size as the rival guardrail's NEAR_TIE_PTS.
NEST_TIE_PTS = 2.0
# A priority sell is made if it costs at most this many raw points over the window.
PRIORITY_SELL_TIE_PTS = 2.0


@dataclass(frozen=True)
class PlannedSolve:
    """One scenario's chosen plan and the notes that explain it."""
    solution: Solution
    mode_changed: bool
    plan_note: str | None
    sell_costs: dict[int, float | None]  # unsold priority sell -> raw cost of selling now; None = infeasible


def _formations() -> list[dict[str, int]]:
    """Every legal outfield (DEF, MID, FWD) count with exactly one goalkeeper."""
    out = []
    (d_lo, d_hi), (m_lo, m_hi), (f_lo, f_hi) = XI_RANGE["DEF"], XI_RANGE["MID"], XI_RANGE["FWD"]
    for d in range(d_lo, d_hi + 1):
        for m in range(m_lo, m_hi + 1):
            f = XI_SIZE - 1 - d - m
            if f_lo <= f <= f_hi:
                out.append({"GKP": 1, "DEF": d, "MID": m, "FWD": f})
    return out


def _best_xi_gw(squad: list[int], players: dict[int, Player], projs: dict[int, Projection],
                gw: int) -> float:
    """Best XI points in one GW plus the top scorer counted again as captain."""
    ranked = {pos: sorted((_points(projs, p, gw) for p in squad if players[p].pos == pos), reverse=True)
              for pos in XI_RANGE}
    best = None
    for shape in _formations():
        if any(len(ranked[pos]) < n for pos, n in shape.items()):
            continue
        picked = [pts for pos, n in shape.items() for pts in ranked[pos][:n]]
        total = sum(picked) + max(picked)
        best = total if best is None else max(best, total)
    return best or 0.0


def best_xi_total(squad: list[int], players: dict[int, Player], projs: dict[int, Projection],
                  window: list[int]) -> float:
    """Raw window total of the best XI + captain a fixed 15 can field each GW."""
    return sum(_best_xi_gw(squad, players, projs, g) for g in window)


def team_gain(squad: list[int], out_id: int, in_id: int, players: dict[int, Player],
              projs: dict[int, Projection], window: list[int]) -> float:
    """What the move out_id -> in_id adds to `squad` (the squad after the move) over the window."""
    undone = [out_id if p == in_id else p for p in squad]
    return best_xi_total(squad, players, projs, window) - best_xi_total(undone, players, projs, window)


def _names(ids: set[int], players: dict[int, Player]) -> str:
    """Player names sorted by id, joined with ' + '."""
    return " + ".join(players[p].name for p in sorted(ids))


def _plan_note(base: Solution, free: Solution, gain: float, players: dict[int, Player],
               window: list[int]) -> str:
    """Why this plan drops a move from the smaller plan."""
    added = set(free.transfers_in) - set(base.transfers_in)
    dropped = set(base.transfers_in) - set(free.transfers_in)
    if not dropped:
        added = set(free.transfers_out) - set(base.transfers_out)
        dropped = set(base.transfers_out) - set(free.transfers_out)
    span = f"+{gain:.1f} over {len(window)} GWs."
    if not added:
        return f"Changes the smaller plan: keeps {_names(dropped, players)}, {span}"
    return (f"Changes the smaller plan: {_names(added, players)} instead of "
            f"{_names(dropped, players)}, {span}")


def solve_plan(
    projs: dict[int, Projection], players: dict[int, Player], squad: MySquad, window: list[int],
    ft: int, hits: int, buyable: set[int] | None, weights: dict[int, float],
    base: Solution | None, priority_sells: dict[int, int],
) -> PlannedSolve:
    """Solve one (ft, hits) scenario so it builds on `base` and sells priority sells when close."""
    moves = ft + hits // HIT_COST
    min_moves = moves if hits else 0

    def solve(keep_in: frozenset[int], keep_out: frozenset[int]) -> tuple[Solution, bool]:
        """One guardrail solve with forced ins/outs."""
        return optimise_with_guardrail(projs, players, squad, window, moves, ft, buyable, weights,
                                       min_transfers=min_moves, keep_in=keep_in, keep_out=keep_out)

    def solve_raw(keep_in: frozenset[int], keep_out: frozenset[int]) -> Solution:
        """The same solve without rival weights (pure raw points)."""
        return optimise_with_guardrail(projs, players, squad, window, moves, ft, buyable, {},
                                       min_transfers=min_moves, keep_in=keep_in, keep_out=keep_out)[0]

    def with_sells(keep_in: frozenset[int], keep_out: frozenset[int]
                   ) -> tuple[Solution, bool, dict[int, float | None]]:
        """Solve, then sell each priority sell (most GWs out first) if it costs <= the tie."""
        sol, changed = solve(keep_in, keep_out)
        costs: dict[int, float | None] = {}
        for pid in sorted(priority_sells, key=lambda p: (-priority_sells[p], p)):
            if pid not in sol.squad or moves < 1:
                continue
            try:
                forced, forced_changed = solve(keep_in, keep_out | {pid})
            except RuntimeError:
                costs[pid] = None
                continue
            cost = sol.raw_total - forced.raw_total
            if cost <= PRIORITY_SELL_TIE_PTS:
                sol, changed, keep_out = forced, forced_changed, keep_out | {pid}
            else:
                costs[pid] = cost
        return sol, changed, {p: c for p, c in costs.items() if p in sol.squad}

    keep_in = frozenset(base.transfers_in) if base else frozenset()
    keep_out = frozenset(base.transfers_out) if base else frozenset()
    sol, changed, costs = with_sells(keep_in, keep_out)
    note = None
    if base is not None and base.transfers_in:
        free, free_changed, free_costs = with_sells(frozenset(), frozenset())
        drops_base = (set(base.transfers_in) - set(free.transfers_in)
                      or set(base.transfers_out) - set(free.transfers_out))
        # Judge un-nesting on raw solves (neutral weights) so points the rival guardrail chose
        # to give up on either side never count as a gain from dropping the smaller plan.
        gain = (solve_raw(frozenset(), frozenset()).raw_total
                - solve_raw(keep_in, keep_out).raw_total) if drops_base else 0.0
        if gain > NEST_TIE_PTS:
            note = _plan_note(base, free, gain, players, window)
            log.info("Scenario %d_%d drops the smaller plan's moves (+%.1f)", ft, hits, gain)
            sol, changed, costs = free, free_changed, free_costs
    return PlannedSolve(sol, changed, note, costs)
