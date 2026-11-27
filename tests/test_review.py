"""Tests for brief.review: free transfers, FPL-style scoring, rival swings, review assembly."""
from brief.types import Player
from brief.review import (
    EntryGw,
    build_review,
    contributions,
    effective_multipliers,
    free_transfers_for,
    scenario_key_for,
    score,
    top_swings,
)

REAL_HISTORY = {"current": [{"event": g, "event_transfers": t} for g, t in
                            zip(range(1, 11), [0, 0, 1, 2, 1, 0, 0, 2, 1, 1])],
                "chips": [{"name": "wildcard", "event": 6}]}

# A 3-4-3 world. Starters by position 1-11, bench 12-15 in order: GK 2, MID 12, DEF 6, DEF 7.
POS = {1: "GKP", 2: "GKP", 3: "DEF", 4: "DEF", 5: "DEF", 6: "DEF", 7: "DEF",
       8: "MID", 9: "MID", 10: "MID", 11: "MID", 12: "MID", 13: "FWD", 14: "FWD", 15: "FWD"}
ORDER = [1, 3, 4, 5, 8, 9, 10, 11, 13, 14, 15, 2, 12, 6, 7]


def _picks(captain: int = 13, vice: int = 14, cap_mult: int = 2) -> list[dict]:
    """FPL picks for ORDER with the given armbands."""
    return [{"element": pid, "position": i + 1,
             "multiplier": cap_mult if pid == captain else (1 if i < 11 else 0),
             "is_captain": pid == captain, "is_vice_captain": pid == vice}
            for i, pid in enumerate(ORDER)]


def _mins(**zero) -> dict[int, int]:
    """Everyone played 90 except the ids passed as p<id>=0."""
    out = {pid: 90 for pid in POS}
    out.update({int(k[1:]): v for k, v in zero.items()})
    return out


def test_free_transfers_real_gw10():
    """The user's real season: Wildcard GW6 adds no FT, so GW10 starts with 1."""
    assert free_transfers_for(REAL_HISTORY, 10) == 1


def test_free_transfers_bank_caps_at_five():
    """No transfers GW2-GW9 banks to the cap of 5 by GW10."""
    hist = {"current": [{"event": g, "event_transfers": 0} for g in range(1, 10)], "chips": []}
    assert free_transfers_for(hist, 10) == 5


def test_free_transfers_hit_floor():
    """Three transfers on 1 FT (a hit) still leaves 1 FT next GW."""
    hist = {"current": [{"event": 1, "event_transfers": 0}, {"event": 2, "event_transfers": 3}],
            "chips": []}
    assert free_transfers_for(hist, 3) == 1


def test_scenario_key_for_clamps():
    """FT clamps to 1-5 and hits to 0/4/8."""
    assert scenario_key_for(0, 0) == "1_0"
    assert scenario_key_for(7, 12) == "5_8"
    assert scenario_key_for(2, 4) == "2_4"


def test_autosub_keeps_three_defenders():
    """A blank DEF in a 3-DEF XI is replaced by the first bench DEF, skipping the bench MID."""
    m = effective_multipliers(_picks(), False, POS, _mins(p3=0))
    assert m[3] == 0 and m[12] == 0 and m[6] == 1 and m[7] == 0


def test_autosub_gk_only_for_gk():
    """A blank starting GK is replaced by the bench GK; outfield bench players never go in goal."""
    m = effective_multipliers(_picks(), False, POS, _mins(p1=0))
    assert m[1] == 0 and m[2] == 1 and m[12] == 0


def test_autosub_outfield_takes_first_playing_bench():
    """A blank MID is replaced by the first bench outfielder who played (bench MID 12)."""
    m = effective_multipliers(_picks(), False, POS, _mins(p8=0))
    assert m[8] == 0 and m[12] == 1


def test_score_xi_vice_takes_armband():
    """Captain blanked: the vice is doubled."""
    m = effective_multipliers(_picks(), False, POS, _mins(p13=0))
    assert m[13] == 0 and m[14] == 2
    pts = {pid: 2 for pid in POS} | {14: 10}
    assert score(m, pts) == 10 * 2 + 2 * 9 + 2  # vice x2, 9 other starters, bench MID 12 subbed on


def test_score_xi_no_captain_when_both_blank():
    """Captain and vice blank: nobody is doubled."""
    m = effective_multipliers(_picks(), False, POS, _mins(p13=0, p14=0))
    assert max(m.values()) == 1


def test_bench_boost_counts_bench():
    """Bench Boost counts all 15, no autosubs."""
    m = effective_multipliers(_picks(), True, POS, _mins(p3=0))
    assert sum(1 for v in m.values() if v >= 1) == 15 and m[13] == 2


def test_triple_captain_keeps_three():
    """A 3x captain stays 3x; if he blanks the vice gets 3x."""
    assert effective_multipliers(_picks(cap_mult=3), False, POS, _mins())[13] == 3
    assert effective_multipliers(_picks(cap_mult=3), False, POS, _mins(p13=0))[14] == 3


def test_live_skips_autosubs():
    """While the GW is live, nobody is subbed on or handed the armband."""
    m = effective_multipliers(_picks(), False, POS, _mins(p3=0, p13=0), apply_subs=False)
    assert m[3] == 1 and m[6] == 0 and m[13] == 2


NAMES = {pid: f"P{pid}" for pid in range(1, 40)}


def test_contributions_split_captaincy():
    """Both own 7, he captains him (9 pts): -9, all of it from the armband."""
    out = contributions({7: 1}, {7: 2}, {7: 9}, NAMES)
    assert out == [{"id": 7, "name": "P7", "points": -9, "captain": -9}]


def test_contributions_differential():
    """I own 5 (16 pts), he doesn't: +16 base."""
    assert contributions({5: 1}, {}, {5: 16}, NAMES) == [
        {"id": 5, "name": "P5", "points": 16, "captain": 0}]


def test_contributions_respect_triple_captain_and_bench_boost():
    """His 3x on 9 (2 pts) vs my 1x: -4 from the armband. His bench-boosted 6 (6 pts): -6."""
    out = contributions({9: 1, 6: 0}, {9: 3, 6: 1}, {9: 2, 6: 6}, NAMES)
    assert out == [{"id": 6, "name": "P6", "points": -6, "captain": 0},
                   {"id": 9, "name": "P9", "points": -4, "captain": -4}]


def test_contributions_rank_captain_by_total():
    """His captain I don't own (9 pts) is one -18 entry (-9 of it armband), so it outranks a -10."""
    out = contributions({5: 0}, {7: 2, 5: 1}, {7: 9, 5: 10}, NAMES)
    _, for_them = top_swings(out)
    assert for_them[0] == {"id": 7, "name": "P7", "points": -18, "captain": -9}


def test_contributions_drop_zero_and_benched():
    """Same multiplier, or both benched, contributes nothing."""
    assert contributions({1: 1, 2: 0}, {1: 1, 2: 0}, {1: 5, 2: 8}, NAMES) == []


def test_top_swings_orders_and_limits():
    """Best two each way, biggest first."""
    rows = [{"id": i, "name": f"P{i}", "points": p, "captain": 0}
            for i, p in enumerate([5, -3, 16, -9, 1, -1])]
    for_me, for_them = top_swings(rows)
    assert [r["points"] for r in for_me] == [16, 5]
    assert [r["points"] for r in for_them] == [-9, -3]


# ---- build_review ---------------------------------------------------------------------------

PLAYERS = {pid: Player(pid, f"P{pid}", 1, "C1", POS.get(pid, "MID"), 5.0, "a", None, "")
           for pid in range(1, 21)}


def _history(points: int, chip: str | None = None, cost: int = 0) -> dict:
    """A season with the user's real transfer pattern; GW10 scored `points`."""
    rows = [{"event": g, "event_transfers": t, "event_transfers_cost": 0, "points": 50}
            for g, t in zip(range(1, 11), [0, 0, 1, 2, 1, 0, 0, 2, 1, 1])]
    rows[-1] |= {"points": points, "event_transfers_cost": cost}
    chips = [{"name": "wildcard", "event": 6}] + ([{"name": chip, "event": 10}] if chip else [])
    return {"current": rows, "chips": chips}


def _entry(eid: int, rank: int, order: list[int], captain: int, points: int, chip=None,
           transfers=None) -> EntryGw:
    """An entry's GW10 data with the squad in `order` (positions 1-15)."""
    picks = [{"element": pid, "position": i + 1, "multiplier": 2 if pid == captain else (1 if i < 11 else 0),
              "is_captain": pid == captain, "is_vice_captain": pid == order[9]}
             for i, pid in enumerate(order)]
    return EntryGw(eid, f"N{eid}", f"T{eid}", rank, _history(points, chip),
                   {"active_chip": chip, "picks": picks}, transfers or [])


ORDER_16 = [16 if p == 15 else p for p in ORDER]
LIVE = {pid: (2, 90) for pid in range(1, 21)} | {13: (10, 90), 15: (1, 90), 16: (6, 90)}


def _brief() -> dict:
    """A stored brief whose 1_0 plan sells 15 for 16 and captains 13."""
    slot = lambda pid: {"id": pid, "name": f"P{pid}"}  # noqa: E731
    return {"scenarios": {"1_0": {
        "xi": [slot(p) for p in ORDER_16[:11]], "bench": [slot(p) for p in ORDER_16[11:]],
        "captain": slot(13), "vice": slot(14), "hit_cost": 0,
        "transfers": [{"out": slot(15), "in": slot(16)}]}}}


def _review(**kw) -> dict:
    """build_review on the canned GW10 world."""
    args = {"gw": 10, "final": True, "brief": _brief(), "live": LIVE, "players": PLAYERS,
            "me": _entry(1, 1, ORDER, 13, 39, transfers=[{"event": 10, "element_out": 7,
                                                           "element_in": 15}]),
            "rivals": [_entry(2, 2, ORDER_16, 16, 42)]}
    return build_review(**(args | kw))


def test_review_vs_brief_scores_both_sides():
    """Mine 39 (15 scored 1) vs the brief's 44 (16 scored 6): -5, using scenario 1_0."""
    vs = _review()["vs_brief"]
    assert vs["scenario"] == "1_0" and vs["brief_points"] == 44 and vs["delta"] == -5
    assert vs["my_transfers"] == [{"out": {"id": 7, "name": "P7", "points": 2},
                                   "in": {"id": 15, "name": "P15", "points": 1}}]
    assert vs["brief_transfers"][0]["in"] == {"id": 16, "name": "P16", "points": 6}
    assert vs["my_captain"]["id"] == 13 and vs["best_in_my_xi"] == {"id": 13, "name": "P13", "points": 10}
    assert vs["bench_points"] == 8


def test_review_rival_swing_and_contributors():
    """Rival owns 16 (6) as captain instead of my 15 (1): swing 39-42, his 16 is his best."""
    rival = _review()["rivals"][0]
    assert rival["swing"] == -3 and rival["points"] == 42
    assert rival["captain"] == {"id": 16, "name": "P16", "points": 6, "multiplier": 2}
    assert rival["for_me"] == [{"id": 13, "name": "P13", "points": 10, "captain": 10},
                               {"id": 15, "name": "P15", "points": 1, "captain": 0}]
    assert rival["for_them"] == [{"id": 16, "name": "P16", "points": -12, "captain": -6}]


def test_review_without_brief_still_has_rivals():
    """No brief before the deadline: vs_brief is None, rivals still listed."""
    out = _review(brief=None)
    assert out["vs_brief"] is None and out["note"] == "No brief before the GW10 deadline"
    assert len(out["rivals"]) == 1


def test_review_chip_note():
    """I played Triple Captain: the note says the brief's plan is scored without a chip."""
    me = _entry(1, 1, ORDER, 13, 49, chip="3xc")
    assert _review(me=me)["note"] == "You played Triple Captain; the brief's plan is scored without one."


def test_review_skips_rival_without_picks():
    """A rival with no picks for the GW is left out; the others stay."""
    late = EntryGw(3, "N3", "T3", 3, _history(30), None, [])
    out = _review(rivals=[_entry(2, 2, ORDER_16, 16, 42), late])
    assert [r["entry_id"] for r in out["rivals"]] == [2]


def test_review_status_live_vs_final():
    """final -> 'final', else 'live'."""
    assert _review()["status"] == "final" and _review(final=False)["status"] == "live"


def test_review_subs_apply_once_finished_even_before_data_checked():
    """Finished but not data-checked: labelled live, yet autosubs already apply to the brief."""
    live = LIVE | {3: (0, 0)}  # a brief starter (DEF 3) blanked; bench DEF 6 comes on
    subbed = _review(final=False, apply_subs=True, live=live)
    raw = _review(final=False, apply_subs=False, live=live)
    assert subbed["status"] == "live"
    assert subbed["vs_brief"]["brief_points"] == raw["vs_brief"]["brief_points"] + 2


def test_review_warns_when_my_score_disagrees_with_fpl(caplog):
    """Final GW: if my replicated score differs from FPL's history points, log a warning."""
    me = _entry(1, 1, ORDER, 13, 45)  # replica scores 39
    with caplog.at_level("WARNING"):
        _review(me=me)
    assert "differs from FPL" in caplog.text


def test_review_no_warning_when_scores_match(caplog):
    """The canned world scores 39 both ways: no warning."""
    with caplog.at_level("WARNING"):
        _review()
    assert "differs from FPL" not in caplog.text
