"""Last-GW review: me vs the brief's plan vs each rival, on actual FPL points.

Pure functions only; the engine fetches the API data and calls `build_review`.
"""
import logging
from dataclasses import dataclass

from brief.types import Player

log = logging.getLogger(__name__)

# Free transfers: 1 for GW2, then +1 per GW up to the cap, minus transfers made (floor 0 before
# the +1). A Wildcard or Free Hit week carries the count over unchanged, with no +1 — confirmed
# against the user's GW10 on 2026-11-16. Assumes no special top-ups (e.g. a mid-season FT
# reset) this season.
FT_CAP = 5
CHIPS_KEEP_FT = {"wildcard", "freehit"}
HIT_LEVELS = (0, 4, 8)
XI_MIN = {"GKP": 1, "DEF": 3, "MID": 2, "FWD": 1}
CHIP_NAMES = {"wildcard": "Wildcard", "freehit": "Free Hit", "bboost": "Bench Boost",
              "3xc": "Triple Captain"}


@dataclass(frozen=True)
class EntryGw:
    """One manager's raw FPL data for the reviewed GW (picks None = skip him)."""
    entry_id: int
    player_name: str
    team_name: str
    rank: int
    history: dict          # raw entry/{id}/history JSON
    picks: dict | None     # raw entry/{id}/event/{gw}/picks JSON
    transfers: list[dict]  # raw entry/{id}/transfers JSON, any GW


def free_transfers_for(history: dict, gw: int) -> int:
    """Free transfers available for `gw`, replayed from the entry's season history."""
    made = {row["event"]: row.get("event_transfers", 0) for row in history.get("current", [])}
    kept = {c["event"] for c in history.get("chips", []) if c.get("name") in CHIPS_KEEP_FT}
    ft = 1
    for g in range(2, gw):
        if g in kept:
            continue
        ft = min(FT_CAP, max(0, ft - made.get(g, 0)) + 1)
    return ft


def scenario_key_for(ft: int, hits: int) -> str:
    """The brief scenario key for what I actually had: FT clamped 1-5, hits rounded to 0/4/8."""
    ft = min(max(ft, 1), FT_CAP)
    level = max(h for h in HIT_LEVELS if h <= max(hits, 0))
    return f"{ft}_{level}"


def _valid(counts: dict[str, int]) -> bool:
    """True if the XI position counts meet the FPL minimums."""
    return all(counts.get(pos, 0) >= n for pos, n in XI_MIN.items())


def effective_multipliers(picks: list[dict], bench_boost: bool, positions: dict[int, str],
                          minutes: dict[int, int], apply_subs: bool = True) -> dict[int, int]:
    """FPL-style multipliers after automatic subs and the captain/vice rule.

    Bench (positions 12-15) is tried in order; a blank starter is replaced by the first bench
    player who played and keeps the formation legal, goalkeeper only for goalkeeper. The
    captain's multiplier (2, or 3 for Triple Captain) moves to the vice if the captain played
    0; if both blank nobody is doubled. Bench Boost counts all 15 with no subs. `apply_subs`
    False (a live GW) leaves the XI and armband as picked.
    """
    ordered = sorted(picks, key=lambda p: p["position"])
    starters = [p["element"] for p in ordered if p["position"] <= 11]
    bench = [p["element"] for p in ordered if p["position"] > 11]
    captain = next((p["element"] for p in ordered if p.get("is_captain")), None)
    vice = next((p["element"] for p in ordered if p.get("is_vice_captain")), None)
    cap_mult = max([2] + [p["multiplier"] for p in ordered if p["element"] in (captain, vice)])
    played = lambda pid: minutes.get(pid, 0) > 0  # noqa: E731 - tiny local predicate

    if bench_boost:
        counted = starters + bench
    else:
        counted = list(starters)
        if apply_subs:
            used: set[int] = set()
            for out in [p for p in starters if not played(p)]:
                for sub in bench:
                    if sub in used or not played(sub):
                        continue
                    if (positions[out] == "GKP") != (positions[sub] == "GKP"):
                        continue
                    trial = [sub if p == out else p for p in counted]
                    counts: dict[str, int] = {}
                    for p in trial:
                        counts[positions[p]] = counts.get(positions[p], 0) + 1
                    if _valid(counts):
                        counted, used = trial, used | {sub}
                        break

    mults = {p["element"]: 0 for p in ordered}
    for pid in counted:
        mults[pid] = 1
    armband = captain
    if apply_subs and captain is not None and not played(captain):
        armband = vice if vice is not None and played(vice) else None
    if armband is not None and mults.get(armband):
        mults[armband] = cap_mult
    return mults


def score(mults: dict[int, int], points: dict[int, int]) -> int:
    """Total points for a set of multipliers."""
    return sum(m * points.get(pid, 0) for pid, m in mults.items())


def contributions(mine: dict[int, int], theirs: dict[int, int], points: dict[int, int],
                  names: dict[int, str]) -> list[dict]:
    """Per player, what he swung between me and a rival; `captain` is the armband's share of it.

    One entry per player so a rival's captain I don't own ranks by his full swing (e.g. -18),
    not as two halves.
    """
    out = []
    for pid in sorted(set(mine) | set(theirs)):
        m, t, pts = mine.get(pid, 0), theirs.get(pid, 0), points.get(pid, 0)
        base = (min(m, 1) - min(t, 1)) * pts
        armband = (max(m - 1, 0) - max(t - 1, 0)) * pts
        if base or armband:
            out.append({"id": pid, "name": names.get(pid, str(pid)), "points": base + armband,
                        "captain": armband})
    return out


def top_swings(contribs: list[dict], n: int = 2) -> tuple[list[dict], list[dict]]:
    """The n biggest swings my way and the n biggest his way."""
    for_me = sorted((c for c in contribs if c["points"] > 0), key=lambda c: -c["points"])[:n]
    for_them = sorted((c for c in contribs if c["points"] < 0), key=lambda c: c["points"])[:n]
    return for_me, for_them



def _gw_row(history: dict, gw: int) -> dict:
    """The entry's history row for `gw` (empty if missing)."""
    return next((r for r in history.get("current", []) if r["event"] == gw), {})


def _chip(entry: EntryGw, gw: int) -> str | None:
    """The chip played in `gw`, from picks or history."""
    if entry.picks and entry.picks.get("active_chip"):
        return entry.picks["active_chip"]
    return next((c["name"] for c in entry.history.get("chips", []) if c.get("event") == gw), None)


def _pts(pid: int, players: dict[int, Player], points: dict[int, int]) -> dict:
    """A {id, name, points} block."""
    player = players.get(pid)
    return {"id": pid, "name": player.name if player else str(pid), "points": points.get(pid, 0)}


def _moves(pairs: list[tuple[int, int]], players: dict[int, Player], points: dict[int, int]) -> list[dict]:
    """Transfers as {out, in} blocks with actual points."""
    return [{"out": _pts(o, players, points), "in": _pts(i, players, points)} for o, i in pairs]


def _entry_transfers(entry: EntryGw, gw: int) -> list[tuple[int, int]]:
    """(out, in) pairs made for `gw`."""
    return [(t["element_out"], t["element_in"]) for t in entry.transfers if t.get("event") == gw]


def _mults(entry: EntryGw, gw: int, positions: dict[int, str], minutes: dict[int, int],
           final: bool) -> dict[int, int]:
    """Effective multipliers of an entry's GW picks."""
    return effective_multipliers(entry.picks["picks"], _chip(entry, gw) == "bboost", positions,
                                 minutes, apply_subs=final)


def _net(entry: EntryGw, gw: int) -> tuple[int, int]:
    """(GW points minus hits, hits) from the entry's history."""
    row = _gw_row(entry.history, gw)
    hits = row.get("event_transfers_cost", 0)
    return row.get("points", 0) - hits, hits


def _brief_plan(brief: dict, key: str, positions: dict[int, str], minutes: dict[int, int],
                points: dict[int, int], final: bool, players: dict[int, Player]) -> dict | None:
    """The brief scenario's plan scored on actual points (None if the scenario is missing)."""
    scen = brief.get("scenarios", {}).get(key)
    if scen is None:
        log.warning("Stored brief has no scenario %s; skipping the brief comparison", key)
        return None
    order = [s["id"] for s in scen["xi"]] + [s["id"] for s in scen["bench"]]
    cap, vice = scen["captain"]["id"], scen["vice"]["id"]
    picks = [{"element": pid, "position": i + 1, "multiplier": 2 if pid == cap else 1,
              "is_captain": pid == cap, "is_vice_captain": pid == vice}
             for i, pid in enumerate(order)]
    mults = effective_multipliers(picks, False, positions, minutes, apply_subs=final)
    return {"points": score(mults, points) - scen.get("hit_cost", 0),
            "captain": _pts(cap, players, points),
            "transfers": _moves([(t["out"]["id"], t["in"]["id"]) for t in scen["transfers"]],
                                players, points)}


def build_review(*, gw: int, final: bool, brief: dict | None, live: dict[int, tuple[int, int]],
                 players: dict[int, Player], me: EntryGw, rivals: list[EntryGw],
                 apply_subs: bool | None = None) -> dict:
    """The payload `review` block: me vs the brief's plan and vs each rival, on actual points.

    `final` sets the label (FPL finished + data_checked); `apply_subs` (default: `final`) turns on
    autosubs and the vice rule, which FPL applies once the GW is finished, before data_checked.
    """
    subs = final if apply_subs is None else apply_subs
    points = {pid: pts for pid, (pts, _) in live.items()}
    minutes = {pid: mins for pid, (_, mins) in live.items()}
    positions = {pid: p.pos for pid, p in players.items()}
    names = {pid: p.name for pid, p in players.items()}
    my_points, my_hits = _net(me, gw)
    my_chip = _chip(me, gw)
    my_mults = _mults(me, gw, positions, minutes, subs)
    replica = score(my_mults, points) - my_hits
    if final and replica != my_points:
        log.warning("GW%d review: replicated score %d differs from FPL's %d — check the autosub "
                    "rules", gw, replica, my_points)
    captain = next(p["element"] for p in me.picks["picks"] if p.get("is_captain"))

    note = None
    vs_brief = None
    if brief is None:
        note = f"No brief before the GW{gw} deadline"
    else:
        key = scenario_key_for(free_transfers_for(me.history, gw), my_hits)
        plan = _brief_plan(brief, key, positions, minutes, points, subs, players)
        if plan is not None:
            counted = [pid for pid, m in my_mults.items() if m >= 1]
            best = max(counted, key=lambda pid: (points.get(pid, 0), -pid))
            vs_brief = {
                "scenario": key, "brief_points": plan["points"],
                "delta": my_points - plan["points"],
                "my_transfers": _moves(_entry_transfers(me, gw), players, points),
                "brief_transfers": plan["transfers"],
                "my_captain": _pts(captain, players, points), "brief_captain": plan["captain"],
                "best_in_my_xi": _pts(best, players, points),
                "bench_points": sum(points.get(pid, 0) for pid, m in my_mults.items() if m == 0),
            }
        if my_chip:
            note = f"You played {CHIP_NAMES.get(my_chip, my_chip)}; the brief's plan is scored without one."

    rows = []
    for rival in sorted(rivals, key=lambda r: r.rank):
        if rival.picks is None:
            log.info("No GW%d picks for rival %s; left out of the review", gw, rival.entry_id)
            continue
        their_points, their_hits = _net(rival, gw)
        their_mults = _mults(rival, gw, positions, minutes, subs)
        their_cap = next(p["element"] for p in rival.picks["picks"] if p.get("is_captain"))
        for_me, for_them = top_swings(contributions(my_mults, their_mults, points, names))
        rows.append({
            "entry_id": rival.entry_id, "player_name": rival.player_name,
            "team_name": rival.team_name, "rank": rival.rank,
            "points": their_points, "hits": their_hits, "chip": _chip(rival, gw),
            "captain": {**_pts(their_cap, players, points), "multiplier": their_mults.get(their_cap, 0)},
            "transfers": _moves(_entry_transfers(rival, gw), players, points),
            "swing": my_points - their_points, "for_me": for_me, "for_them": for_them,
        })

    return {"gw": gw, "status": "final" if final else "live", "my_points": my_points,
            "my_hits": my_hits, "my_chip": my_chip, "note": note, "vs_brief": vs_brief,
            "rivals": rows}
