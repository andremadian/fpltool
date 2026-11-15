# Transfer Advice Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Transfers card trustworthy: per-move gains measured at team level, FT/hit plans that build on each other, and priority sells that are either sold or explained.

**Architecture:** `optimise()` learns to force players in/out of the squad. A new `brief/plans.py` holds the fixed-squad XI scorer (team gain) and `solve_plan()`, which wraps `optimise_with_guardrail` with nesting, an escape hatch and the priority-sell preference. The engine's scenario loop calls `solve_plan`; the payload uses team gain and two new pieces of text; the PWA shows `plan_note`.

**Tech Stack:** Python 3.11, scipy `milp`, pytest (`.venv/bin/python -m pytest`); React + TypeScript (`web/`, `npm run build`).

**Spec:** [docs/superpowers/specs/2026-11-15-transfer-advice-fixes-design.md](../specs/2026-11-15-transfer-advice-fixes-design.md)

## Global Constraints

- `NEST_TIE_PTS = 2.0` and `PRIORITY_SELL_TIE_PTS = 2.0`, raw projected points over the window, defined in `brief/plans.py`.
- The escape hatch fires only when the free plan is **strictly more than** `NEST_TIE_PTS` better.
- Every displayed number is raw (undecayed, no rival utility); decay and weights only steer choices (CLAUDE.md decision #16).
- Payload stays `PAYLOAD_VERSION = 1`; `gain_window` keeps its name and type; new scenario field `plan_note: str | None`.
- `web/src/brief/types.ts`: `plan_note?: string | null` (optional, so older rows render).
- Sync Python only, `logging` not `print`, type hints + one-line docstrings on every function.
- The engine still writes only `weekly_brief`. No migration.

## Review Focus

1. **Two priority sells, one free transfer** — forcing both out is infeasible; expect each to be tried alone (most GWs out first) and the one not sold to read "holding: no transfer left to sell him in this plan". Test: `test_priority_sells_tried_one_at_a_time` (Task 3).
2. **Free plan exactly 2.0 better** — nested plan must be kept, `plan_note` null. Test: `test_escape_hatch_threshold_is_strict` (Task 3).
3. **Bench-only swap** — a move whose incoming player never starts must show gain 0.0, not the in-vs-out difference. Test: `test_team_gain_zero_when_incoming_never_starts` (Task 2).
4. **Base plan made no moves** (1 FT plan was "hold") — the 2 FT plan nests on an empty base, so it must behave exactly like today's free solve with no `plan_note`. Test: `test_empty_base_never_writes_plan_note` (Task 3).
5. **Old `weekly_brief` rows without `plan_note`** — the card must render with no note and no crash. Covered by the optional TS type + `npm run build` (Task 4); check by loading the PWA on the current latest row before the engine reruns.

---

### Task 1: Force squad membership in the optimiser

**Files:**
- Modify: `brief/optimise.py` (`optimise`, around lines 120–200)
- Modify: `brief/rivals.py:122-145` (`optimise_with_guardrail`)
- Test: `tests/test_optimise.py`, `tests/test_rivals.py`

**Interfaces:**
- Produces: `optimise(..., min_transfers: int = 0, keep_in: frozenset[int] = frozenset(), keep_out: frozenset[int] = frozenset()) -> Solution`
- Produces: `optimise_with_guardrail(..., min_transfers: int = 0, keep_in: frozenset[int] = frozenset(), keep_out: frozenset[int] = frozenset()) -> tuple[Solution, bool]` — passes both sets to both of its solves.

- [ ] **Step 1: Write the failing tests** in `tests/test_optimise.py`

```python
def test_keep_in_forces_a_buy(players, projs, my_squad, window, make_proj) -> None:
    """keep_in buys a player the free solve would not."""
    projs[23] = make_proj(23, 12.0)
    sol = optimise(projs, players, my_squad, window, max_transfers=1, free_transfers=1,
                   keep_in=frozenset({24}))
    _assert_legal(sol, players, window)
    assert sol.transfers_in == [24]

def test_keep_out_forces_a_sale(players, projs, my_squad, window) -> None:
    """keep_out sells a squad player even with nothing better to buy."""
    sol = optimise(projs, players, my_squad, window, max_transfers=1, free_transfers=1,
                   keep_out=frozenset({33}))
    assert 33 not in sol.squad and sol.transfers_out == [33]

def test_keep_out_beyond_allowance_is_infeasible(players, projs, my_squad, window) -> None:
    """Forcing two sales with one move allowed raises RuntimeError."""
    with pytest.raises(RuntimeError):
        optimise(projs, players, my_squad, window, max_transfers=1, free_transfers=1,
                 keep_out=frozenset({32, 33}))
```

And in `tests/test_rivals.py`: `test_guardrail_passes_keep_sets` — call `optimise_with_guardrail` with non-neutral weights and `keep_out=frozenset({33})`; assert `33 not in sol.squad`.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_optimise.py tests/test_rivals.py -q`
Expected: 4 failures (`unexpected keyword argument 'keep_in'` / `'keep_out'`).

- [ ] **Step 3: Implement.** In `optimise`, add `keep_in`/`keep_out` to the signature; set the lower bound of `s_col[p]` to 1 for `p in keep_in` and the upper bound to 0 for `p in keep_out`. Make sure every `keep_in` id is in the pool (union it into the `_build_pool` result) so a forced buy outside the top 40 still works. Thread both through `optimise_with_guardrail`.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass (115 + 4).

- [ ] **Step 5: Commit**

```bash
git add brief/optimise.py brief/rivals.py tests/test_optimise.py tests/test_rivals.py
git commit -m "Brief: optimiser can force players in or out of the squad"
```

---

### Task 2: Team-level gain per transfer

**Files:**
- Create: `brief/plans.py`
- Modify: `brief/payload.py` (`_pair_transfers`, `build_payload` call sites)
- Modify: `tests/conftest.py` (move `_solution` from `tests/test_payload.py` here as `make_solution`, unchanged; update `test_payload.py` to import it)
- Test: `tests/test_plans.py` (new), `tests/test_payload.py`

**Interfaces:**
- Produces: `best_xi_total(squad: list[int], players: dict[int, Player], projs: dict[int, Projection], window: list[int]) -> float` — per window GW, the best legal XI (`XI_RANGE` from `brief/optimise.py`, exactly 1 GKP) from the 15, plus that XI's top scorer counted again as captain; summed over the window. Raw points, no decay, no hit.
- Produces: `team_gain(squad: list[int], out_id: int, in_id: int, players, projs, window) -> float` = `best_xi_total(squad)` − `best_xi_total(squad with in_id replaced by out_id)`.
- Produces: `_pair_transfers(..., squad: list[int])` in payload — the scenario's final squad; `gain_window` and the sort key `_gain` both become `team_gain(squad, out, in, ...)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_plans.py` (fixture squad `SQUAD_IDS`, 5-GW `WINDOW`)

```python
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
```

In `tests/test_payload.py`, add `test_gain_window_is_team_level`: scenario `make_solution([(22, 23)], 110.0)` with `projs[22]=0.0`, `projs[23]=3.0` → `transfers[0]["gain_window"] == 0.0` and the reason still contains `"projects 15.0 over the next 5 GWs vs 0.0"`.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_plans.py tests/test_payload.py -q`
Expected: import error for `brief.plans`; payload test fails with gain 15.0.

- [ ] **Step 3: Implement `best_xi_total` and `team_gain` in `brief/plans.py`.** Enumerate the legal (DEF, MID, FWD) counts summing to 10 within `XI_RANGE`, take the top-n by points per position for each, keep the best; captain = highest points in that XI. Then switch `_pair_transfers` to team gain, passing `res.solution.squad` for scenario transfers and `hit.solution.squad` for the hit-note extras.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. If an existing payload test relied on in-vs-out ordering, update its expectation to the team-gain value and say so in the commit message.

- [ ] **Step 5: Commit**

```bash
git add brief/plans.py brief/payload.py tests/conftest.py tests/test_plans.py tests/test_payload.py
git commit -m "Brief: transfer gain is what the move adds to the team"
```

---

### Task 3: Nested plans and priority-sell preference

**Files:**
- Modify: `brief/plans.py`
- Modify: `brief/payload.py` (`ScenarioResult` only)
- Modify: `fpl_brief_engine.py:417-441` (scenario loop; compute `priority_sells` before it)
- Test: `tests/test_plans.py`, `tests/test_engine.py`

**Interfaces:**
- Consumes: `optimise_with_guardrail(..., keep_in, keep_out)` (Task 1).
- Produces in `brief/plans.py`:
  ```python
  NEST_TIE_PTS = 2.0
  PRIORITY_SELL_TIE_PTS = 2.0

  @dataclass(frozen=True)
  class PlannedSolve:
      solution: Solution
      mode_changed: bool
      plan_note: str | None
      sell_costs: dict[int, float | None]  # unsold priority sell -> raw cost of selling now; None = infeasible

  def solve_plan(projs, players, squad, window, ft: int, hits: int, buyable: set[int] | None,
                 weights: dict[int, float], base: Solution | None,
                 priority_sells: dict[int, int]) -> PlannedSolve
  ```
- Produces: `ScenarioResult` gains `plan_note: str | None = None` and `sell_costs: dict[int, float | None] = field(default_factory=dict)` (defaults keep existing constructors valid).

**`solve_plan` rules** (moves = `ft + hits // 4`; `min_transfers = moves if hits else 0`):
1. `nested` = guardrail solve with `keep_in = base.transfers_in`, `keep_out = base.transfers_out` (empty when `base is None`).
2. Priority step, applied to a candidate plan: for each priority sell still in its squad, most GWs out first (ties: lower id), solve with that player added to `keep_out`. Infeasible (`RuntimeError`) → `sell_costs[pid] = None`. Else if `candidate.raw_total − forced.raw_total <= PRIORITY_SELL_TIE_PTS` → the forced plan becomes the candidate (and later sells keep this sale in `keep_out`). Else `sell_costs[pid] = candidate.raw_total − forced.raw_total`. Only priority sells still unsold in the final plan keep a `sell_costs` entry.
3. `chosen` = priority step on `nested`. If `base` has moves, `free` = priority step on the guardrail solve with no keep sets; if `free.raw_total − chosen.raw_total > NEST_TIE_PTS`, use `free` and set
   `plan_note = f"Changes the smaller plan: {added} instead of {dropped}, +{gain:.1f} over {len(window)} GWs."`
   where `added`/`dropped` are names (`players[p].name`) of `free.transfers_in − base.transfers_in` and `base.transfers_in − free.transfers_in`, sorted by id, joined with `" + "`; when no incoming player was dropped, use transfers out in both places instead.
4. Engine loop: iterate `ft` ascending then `hits` ascending; `base` = result for `(ft, hits − 4)` if `hits` else `(ft − 1, 0)` if `ft > 1` else `None`. Nest on the planned (pre-`display_captains`) solution. Pass `plan_note` and `sell_costs` into `ScenarioResult`.

- [ ] **Step 1: Write the failing tests** in `tests/test_plans.py`. Monkeypatch `brief.plans.optimise_with_guardrail` with a fake that looks up `(frozenset(keep_in), frozenset(keep_out))` in a dict of `(Solution, False)` (raise `RuntimeError` for keys mapped to `None`) and records each call; build Solutions with `make_solution`.

```python
def test_nested_plan_keeps_base_moves(...):
    # base: make_solution([(21, 23)], 105.0); nested key ({23},{21}) -> [(21,23),(22,24)] @110.0;
    # free key ((),()) -> [(21,24),(22,25)] @111.0
    res = solve_plan(..., ft=2, hits=0, base=base, priority_sells={})
    assert res.solution.transfers_in == [23, 24] and res.plan_note is None

def test_escape_hatch_when_free_plan_clearly_better(...):
    # same, free @112.5
    assert res.solution.transfers_in == [24, 25]
    assert res.plan_note == "Changes the smaller plan: P24 + P25 instead of P23, +2.5 over 5 GWs."

def test_escape_hatch_threshold_is_strict(...):
    # free @112.0 (exactly 2.0 better) -> nested kept, plan_note None

def test_empty_base_never_writes_plan_note(...):
    # base = make_solution([], 100.0); nested and free keys are both ((),()) -> one plan, plan_note None

def test_priority_sell_taken_within_tie(...):
    # base None, priority_sells={22: 2}; ((),()) -> [(21,23)] @110.0 (22 still in squad);
    # ((),{22}) -> [(22,23)] @108.5
    assert 22 in res.solution.transfers_out and res.sell_costs == {}

def test_priority_sell_held_with_cost(...):
    # ((),{22}) -> @106.6
    assert res.sell_costs == {22: pytest.approx(3.4)} and 22 in res.solution.squad

def test_priority_sells_tried_one_at_a_time(...):
    # priority_sells={21: 2, 22: 3}; ((),()) -> make_solution([], 110.0);
    # ((),{22}) -> [(22,23)] @109.0 accepted (22 tried first: more GWs out);
    # ((),{22,21}) -> None (infeasible)
    assert 22 in res.solution.transfers_out and res.sell_costs == {21: None}
```

In `tests/test_engine.py`, tighten `test_injured_squad_player_is_priority_sell`: in every scenario, player 8 is either sold or listed (loop over all 15 blocks), and add `test_scenarios_nest`: for each `(ft, 0)` with `ft > 1`, the `(ft − 1, 0)` ins are a subset of its ins unless its `plan_note` is set.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_plans.py tests/test_engine.py -q`
Expected: `ImportError: cannot import name 'solve_plan'`; engine nesting test may pass or fail on fakes — it must pass after Step 3.

- [ ] **Step 3: Implement `solve_plan`, extend `ScenarioResult`, rewire the engine loop.**

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add brief/plans.py brief/payload.py fpl_brief_engine.py tests/test_plans.py tests/test_engine.py
git commit -m "Brief: FT/hit plans build on each other; priority sells sold when close"
```

---

### Task 4: Show the new notes in the payload and PWA

**Files:**
- Modify: `brief/payload.py` (`_scenario_block`)
- Modify: `web/src/brief/types.ts` (`Scenario`), `web/src/brief/cards.tsx` (`TransfersCard`)
- Test: `tests/test_payload.py`

**Interfaces:**
- Consumes: `ScenarioResult.plan_note`, `ScenarioResult.sell_costs` (Task 3).
- Produces: scenario block key `"plan_note"`; priority-sell `reason` text:
  - cost known: `f"Out for {n_out} of the next {W} GWs · holding: selling him now costs {_r1(cost)} over {W} GWs vs this plan"`
  - cost `None`: `f"Out for {n_out} of the next {W} GWs · holding: no transfer left to sell him in this plan"`
  - no entry: unchanged `f"Out for {n_out} of the next {W} GWs"`

- [ ] **Step 1: Write the failing tests** in `tests/test_payload.py`

```python
def test_plan_note_passed_through(players, projs):
    scen = [ScenarioResult(1, 0, make_solution([], 100.0), False, [], plan_note="X")]
    assert _build(players, projs, scen)["scenarios"]["1_0"]["plan_note"] == "X"

def test_priority_sell_hold_reasons(players, projs):
    scen = [ScenarioResult(1, 0, make_solution([], 100.0), False, [], sell_costs={6: 3.44, 7: None})]
    sells = {s["player"]["id"]: s["reason"]
             for s in _build(players, projs, scen, sells={6: 4, 7: 3})["scenarios"]["1_0"]["priority_sells"]}
    assert sells[6] == "Out for 4 of the next 5 GWs · holding: selling him now costs 3.4 over 5 GWs vs this plan"
    assert sells[7] == "Out for 3 of the next 5 GWs · holding: no transfer left to sell him in this plan"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_payload.py -q`
Expected: 2 failures (`KeyError: 'plan_note'`, reason mismatch).

- [ ] **Step 3: Implement.** Payload: add `"plan_note": res.plan_note` and the reason suffixes. PWA: `plan_note?: string | null` on `Scenario`; in `TransfersCard`, render `{scenario.plan_note && <p className="brief-note">{scenario.plan_note}</p>}` directly after the transfer list, before `hit_note`.

- [ ] **Step 4: Verify**

Run: `.venv/bin/python -m pytest -q` → all pass.
Run: `cd web && npm run build` → exits 0, no type errors.

- [ ] **Step 5: Commit**

```bash
git add brief/payload.py tests/test_payload.py web/src/brief/types.ts web/src/brief/cards.tsx
git commit -m "Brief: show plan changes and why a priority sell is held"
```

---

### Task 5: Live check and docs

**Files:**
- Modify: `CLAUDE.md` (decision #16 bullets)
- Modify: `docs/TODOS.md` (add the GW review feature as the next item under "Weekly brief follow-ups")

- [ ] **Step 1: Dry run on live data**

Run: `.venv/bin/python fpl_brief_engine.py --dry-run`
Expected: exit 0; log line `Brief computed in …` with the `scenarios` lap under ~6s. In `~/Library/Logs/fplsniper/brief-dryrun.json`, check: each `(ft,0)` plan's ins contain the `(ft−1,0)` ins or it has a `plan_note`; every unsold priority sell carries a "holding:" reason; no `gain_window` exceeds the in-vs-out figure in its reason text by more than the captain double-count.

- [ ] **Step 2: Check the PWA** at `http://localhost:5173` — the current latest row (no `plan_note`) renders the Transfers card without errors in the console.

- [ ] **Step 3: Docs.** Add three bullets to CLAUDE.md decision #16: team-level `gain_window`; nested plans with the 2.0 escape hatch and `plan_note`; priority-sell preference within 2.0 with the "holding" reason. Add to TODOS: "GW review: you vs the brief vs rivals after each GW; start saving every player's projection per run so projected-vs-actual can be measured."

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md docs/TODOS.md
git commit -m "Docs: transfer advice fixes and GW review follow-up"
```
