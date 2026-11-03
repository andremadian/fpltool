"""Rival captain probabilities for the target GW.

Rivals' picks for the target GW stay hidden until its deadline, so the captain the
API shows is last GW's. Each rival's chance of captaining each player in his last
known XI blends two signals:

    P(p) = HABIT_WEIGHT x habit(p) + (1 - HABIT_WEIGHT) x model(p)

habit: his decayed share of recent captaincies (most recent GW = 1.0, x HABIT_DECAY
per GW back), counting only players still in his XI; model: a softmax of this GW's
captain_basis over his XI. The constants are stated, not fitted to past captaincy.
"""
import math
from collections import defaultdict

from brief.model import Projection

HABIT_WEIGHT = 0.6        # share of the probability from his own recent captaincy
HABIT_DECAY = 0.7         # per-GW decay of older captaincies
SOFTMAX_TEMP = 1.0        # captain_basis points per e-fold of preference in the model term
CAPTAIN_HISTORY_GWS = 4   # recent GWs of captaincy read per rival


def _model_probs(xi: list[int], projs: dict[int, Projection], gw: int) -> dict[int, float]:
    """Softmax of this GW's captain_basis over the XI."""
    basis = {p: (projs[p].captain_basis.get(gw, 0.0) if p in projs else 0.0) for p in xi}
    top = max(basis.values())
    weights = {p: math.exp((b - top) / SOFTMAX_TEMP) for p, b in basis.items()}
    total = sum(weights.values())
    return {p: w / total for p, w in weights.items()}


def _habit_probs(xi: list[int], past_captains: list[tuple[int, int]]) -> dict[int, float]:
    """Decayed share of recent captaincies among players still in the XI (empty if none are)."""
    if not past_captains:
        return {}
    latest = max(gw for gw, _ in past_captains)
    weights: dict[int, float] = defaultdict(float)
    for gw, pid in past_captains:
        if pid in xi:
            weights[pid] += HABIT_DECAY ** (latest - gw)
    total = sum(weights.values())
    return {p: w / total for p, w in weights.items()} if total else {}


def captain_probabilities(
    xi: list[int], past_captains: list[tuple[int, int]], projs: dict[int, Projection], gw: int,
) -> dict[int, float]:
    """P(captain) for each XI player in `gw`, from (gw, captain id) history plus this GW's projections."""
    if not xi:
        return {}
    model = _model_probs(xi, projs, gw)
    habit = _habit_probs(xi, past_captains)
    if not habit:
        return model
    return {p: HABIT_WEIGHT * habit.get(p, 0.0) + (1 - HABIT_WEIGHT) * model[p] for p in xi}
