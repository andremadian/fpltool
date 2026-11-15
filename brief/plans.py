"""Scenario planning helpers: team-level transfer gain and nested FT/hit plans.

`team_gain` answers "what does this one move add to my team?": the best XI (plus captain)
the final squad can field, minus the best XI it could field with that move undone. Raw
points, no decay, no rival weights — the same scale as `Solution.raw_total`.
"""
import logging

from brief.model import Projection
from brief.optimise import XI_RANGE, XI_SIZE, _points
from brief.types import Player

log = logging.getLogger(__name__)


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
