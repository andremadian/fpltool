"""Tests for brief.review: free transfers, FPL-style scoring, rival swings, review assembly."""
from brief.review import (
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
    """Both own 7, he captains him (9 pts): only a -9 captain entry, no base entry."""
    out = contributions({7: 1}, {7: 2}, {7: 9}, NAMES)
    assert out == [{"id": 7, "name": "P7", "points": -9, "captain": True}]


def test_contributions_differential():
    """I own 5 (16 pts), he doesn't: +16 base."""
    assert contributions({5: 1}, {}, {5: 16}, NAMES) == [
        {"id": 5, "name": "P5", "points": 16, "captain": False}]


def test_contributions_respect_triple_captain_and_bench_boost():
    """His 3x on 9 (2 pts) vs my 1x: captain entry -4. His bench-boosted 6 (6 pts): base -6."""
    out = contributions({9: 1, 6: 0}, {9: 3, 6: 1}, {9: 2, 6: 6}, NAMES)
    assert {"id": 9, "name": "P9", "points": -4, "captain": True} in out
    assert {"id": 6, "name": "P6", "points": -6, "captain": False} in out
    assert len(out) == 2


def test_contributions_drop_zero_and_benched():
    """Same multiplier, or both benched, contributes nothing."""
    assert contributions({1: 1, 2: 0}, {1: 1, 2: 0}, {1: 5, 2: 8}, NAMES) == []


def test_top_swings_orders_and_limits():
    """Best two each way, biggest first."""
    rows = [{"id": i, "name": f"P{i}", "points": p, "captain": False}
            for i, p in enumerate([5, -3, 16, -9, 1, -1])]
    for_me, for_them = top_swings(rows)
    assert [r["points"] for r in for_me] == [16, 5]
    assert [r["points"] for r in for_them] == [-9, -3]
