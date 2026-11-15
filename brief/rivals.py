"""Rival-aware decisions: defend/chase mode, utility weights, near-tie guardrail, captaincy.

The rival bonus only steers *which* near-equal option is picked. It never changes a
displayed number: every Solution's `raw_total` and every projection stay raw.
"""
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from brief.model import Projection
from brief.optimise import Solution, optimise
from brief.squad import MySquad
from brief.types import Player

log = logging.getLogger(__name__)

RIVAL_BONUS = 0.08
NEAR_TIE_PTS = 2.0  # max raw points over the window the rival bonus may cost
CAPTAIN_NEAR_TIE = 0.5  # captain candidates are within this of the top captain_basis
# Defend-mode captain shield: when I lead, matching the rivals' captain removes the
# biggest single swing against me. Worth up to this much captain_basis vs the top pick.
CAPTAIN_SHIELD_PTS = 1.5
SHIELD_MIN_SHARE = 0.5  # a player counts as "the rivals' captain" when at least half captain him
# Defend near-tie break: a rival captain share below this is noise, so the higher basis wins.
CONSENSUS_MIN_SHARE = 0.25


@dataclass(frozen=True)
class Rival:
    """One mini-league entry with his last known picks (None when no squad is available yet).

    `captain_probs` is his estimated P(captain) per player for the target GW
    (brief.captaincy); empty means fall back to the `is_captain` flag in `picks`.
    """
    entry_id: int
    team_name: str
    player_name: str
    rank: int
    total: int
    picks: list[dict] | None
    chip: str | None
    captain_probs: dict[int, float] = field(default_factory=dict)


def captain_odds(r: Rival) -> dict[int, float]:
    """P(captain) per player for this rival: estimated odds, else 1.0 on the flagged captain."""
    if r.captain_probs:
        return r.captain_probs
    return {p["element"]: 1.0 for p in r.picks or [] if p.get("is_captain")}


@dataclass(frozen=True)
class Mode:
    """Defend (I lead) or chase (someone is above me), with the rival being targeted."""
    kind: str
    my_rank: int
    my_total: int
    target: Rival | None
    gap: int


def decide_mode(standings: list[Rival], my_entry: int) -> Mode:
    """Defend against the entry below if I'm first, else chase the entry directly above me."""
    ordered = sorted(standings, key=lambda r: r.rank)  # stable: ties keep list order
    idx = next(i for i, r in enumerate(ordered) if r.entry_id == my_entry)
    me = ordered[idx]
    if idx == 0:
        target = ordered[1] if len(ordered) > 1 else None
        gap = target.total - me.total if target else 0
        return Mode("defend", me.rank, me.total, target, gap)
    target = ordered[idx - 1]
    return Mode("chase", me.rank, me.total, target, target.total - me.total)


def _with_picks(rivals: list[Rival], my_entry: int) -> list[Rival]:
    """Rivals other than me who have picks."""
    return [r for r in rivals if r.entry_id != my_entry and r.picks is not None]


def ownership(rivals: list[Rival], my_entry: int) -> dict[int, float]:
    """Share of rivals (excluding me and those without picks) owning each player."""
    active = _with_picks(rivals, my_entry)
    counts: dict[int, int] = {}
    for r in active:
        for pick in r.picks or []:
            counts[pick["element"]] = counts.get(pick["element"], 0) + 1
    return {pid: n / len(active) for pid, n in counts.items()}


def captain_share(rivals: list[Rival], my_entry: int) -> dict[int, float]:
    """Expected share of rivals (excluding me and those without picks) captaining each player."""
    active = _with_picks(rivals, my_entry)
    counts: dict[int, float] = {}
    for r in active:
        for pid, prob in captain_odds(r).items():
            counts[pid] = counts.get(pid, 0.0) + prob
    return {pid: n / len(active) for pid, n in counts.items()}


def utility_weights(
    mode: Mode,
    own: dict[int, float],
    bonus: float = RIVAL_BONUS,
    player_ids: set[int] | None = None,
) -> dict[int, float]:
    """Per-player utility multipliers: differentials vs the target (chase) or shared players (defend).

    `player_ids` (optional) is the full player universe, so players no rival owns still get the
    chase differential bonus; without it only players in `own` (or the target's picks) are weighted.
    """
    ids = set(own) | (player_ids or set())
    if mode.kind == "defend":
        return {pid: 1 + bonus * own.get(pid, 0.0) for pid in ids}
    target = mode.target
    if target is None or target.picks is None:
        return {pid: 1 + bonus * (1 - own.get(pid, 0.0)) for pid in ids}
    target_owns = {p["element"] for p in target.picks}
    ids |= target_owns
    return {pid: 1 + bonus * (0 if pid in target_owns else 1) for pid in ids}


def optimise_with_guardrail(
    projs: dict[int, Projection],
    players: dict[int, Player],
    squad: MySquad,
    window: list[int],
    max_transfers: int | None,
    free_transfers: int,
    buyable: set[int] | None,
    weights: dict[int, float],
    near_tie: float = NEAR_TIE_PTS,
    min_transfers: int = 0,
    keep_in: frozenset[int] = frozenset(),
    keep_out: frozenset[int] = frozenset(),
) -> tuple[Solution, bool]:
    """Solve raw and with rival utility; keep the utility answer only if it costs <= near_tie raw points."""
    raw = optimise(projs, players, squad, window, max_transfers, free_transfers, buyable=buyable,
                   min_transfers=min_transfers, keep_in=keep_in, keep_out=keep_out)
    if all(w == 1.0 for w in weights.values()):
        return raw, False
    util = optimise(projs, players, squad, window, max_transfers, free_transfers,
                    utility=weights, buyable=buyable, min_transfers=min_transfers,
                    keep_in=keep_in, keep_out=keep_out)
    if raw.raw_total - util.raw_total > near_tie:
        return raw, False
    return util, set(util.squad) != set(raw.squad)


def _target_odds(mode: Mode) -> dict[int, float]:
    """The targeted rival's P(captain) per player (empty without picks)."""
    if mode.target is None or not mode.target.picks:
        return {}
    return captain_odds(mode.target)


def _target_captain(mode: Mode) -> int | None:
    """The targeted rival's most likely captain (None without picks)."""
    odds = _target_odds(mode)
    return max(odds, key=lambda p: (odds[p], -p)) if odds else None


def shield_captain(
    xi: list[int], basis: Callable[[int], float], mode: Mode, own_captain: dict[int, float],
) -> int | None:
    """Defend only: the rivals' likely captain if he's in my XI and within CAPTAIN_SHIELD_PTS of the top.

    "Likely" means the target captains him with P >= SHIELD_MIN_SHARE, or the expected
    share of rivals captaining him is at least SHIELD_MIN_SHARE.
    """
    if mode.kind != "defend":
        return None
    top = max(basis(p) for p in xi)
    target = _target_odds(mode)
    shielded = {p for p, share in own_captain.items() if share >= SHIELD_MIN_SHARE}
    shielded |= {p for p, prob in target.items() if prob >= SHIELD_MIN_SHARE}
    eligible = [p for p in xi if p in shielded and basis(p) >= top - CAPTAIN_SHIELD_PTS]
    if not eligible:
        return None
    return max(eligible, key=lambda p: (target.get(p, 0.0), own_captain.get(p, 0.0), basis(p)))


def pick_captain(
    xi: list[int],
    projs: dict[int, Projection],
    gw: int,
    mode: Mode,
    own_captain: dict[int, float],
) -> tuple[int, int]:
    """Choose (captain, vice) from the XI.

    Defend: the shield captain if there is one, else the most-captained near-tie
    (counting only shares of at least CONSENSUS_MIN_SHARE; otherwise the top basis).
    Chase: rival mode only breaks near-ties in captain_basis.
    """
    def basis(pid: int) -> float:
        """Captain basis of `pid` in `gw`."""
        proj = projs.get(pid)
        return proj.captain_basis.get(gw, 0.0) if proj else 0.0

    top = max(basis(p) for p in xi)
    candidates = [p for p in xi if basis(p) >= top - CAPTAIN_NEAR_TIE]
    if mode.kind == "defend":
        captain = shield_captain(xi, basis, mode, own_captain)
        if captain is None:
            def consensus(pid: int) -> float:
                """Rival captain share of `pid`, zero when too small to matter."""
                share = own_captain.get(pid, 0.0)
                return share if share >= CONSENSUS_MIN_SHARE else 0.0
            captain = max(candidates, key=lambda p: (consensus(p), basis(p)))
    else:
        target_captain = _target_captain(mode)
        pool = [p for p in candidates if p != target_captain] or candidates
        captain = min(pool, key=lambda p: (own_captain.get(p, 0.0), -basis(p)))
    vice = max((p for p in xi if p != captain), key=basis)
    return captain, vice


def rival_projection(r: Rival, projs: dict[int, Projection], gw: int) -> float | None:
    """Projected points for a rival's XI this GW (None without picks); raw, no rival bonus.

    With captain odds the armband is an expectation: XI points plus sum of P(captain) x points.
    """
    if r.picks is None:
        return None
    if r.captain_probs:
        def pts(pid: int) -> float:
            """Projected points of `pid` in `gw`."""
            proj = projs.get(pid)
            return proj.points.get(gw, 0.0) if proj else 0.0
        xi = sum(pts(p["element"]) for p in r.picks if p["position"] <= 11)
        return xi + sum(prob * pts(pid) for pid, prob in r.captain_probs.items())
    total = 0.0
    for pick in r.picks:
        proj = projs.get(pick["element"])
        pts = proj.points.get(gw, 0.0) if proj else 0.0
        mult = pick.get("multiplier")
        if mult is None:
            if pick["position"] <= 11 or r.chip == "bboost":
                mult = 1
            else:
                mult = 0
            if pick.get("is_captain"):
                mult = 3 if r.chip == "3xc" else 2
        total += pts * mult
    return total
