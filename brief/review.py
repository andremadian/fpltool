"""Last-GW review: me vs the brief's plan vs each rival, on actual FPL points.

Pure functions only; the engine fetches the API data and calls `build_review`.
"""
import logging

log = logging.getLogger(__name__)

# Free transfers: 1 for GW2, then +1 per GW up to the cap, minus transfers made (floor 0 before
# the +1). A Wildcard or Free Hit week carries the count over unchanged, with no +1 — confirmed
# against the user's GW10 on 2026-11-16. Assumes no special top-ups (e.g. a mid-season FT
# reset) this season.
FT_CAP = 5
CHIPS_KEEP_FT = {"wildcard", "freehit"}
HIT_LEVELS = (0, 4, 8)
XI_MIN = {"GKP": 1, "DEF": 3, "MID": 2, "FWD": 1}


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
    """Per player, what he swung between me and a rival: a base entry and a separate captain entry."""
    out = []
    for pid in sorted(set(mine) | set(theirs)):
        m, t, pts = mine.get(pid, 0), theirs.get(pid, 0), points.get(pid, 0)
        base = (min(m, 1) - min(t, 1)) * pts
        armband = (max(m - 1, 0) - max(t - 1, 0)) * pts
        name = names.get(pid, str(pid))
        if base:
            out.append({"id": pid, "name": name, "points": base, "captain": False})
        if armband:
            out.append({"id": pid, "name": name, "points": armband, "captain": True})
    return out


def top_swings(contribs: list[dict], n: int = 2) -> tuple[list[dict], list[dict]]:
    """The n biggest swings my way and the n biggest his way."""
    for_me = sorted((c for c in contribs if c["points"] > 0), key=lambda c: -c["points"])[:n]
    for_them = sorted((c for c in contribs if c["points"] < 0), key=lambda c: c["points"])[:n]
    return for_me, for_them
