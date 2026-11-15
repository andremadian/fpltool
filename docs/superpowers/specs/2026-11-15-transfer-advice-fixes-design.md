# Transfer advice fixes — design

Date: 2026-11-15 · Size: small change · Status: approved 2026-11-15

## Why

The GW10 review (last brief before the 6 Nov deadline vs actual points) showed three ways the
Transfers card reads as "odd" even when the optimiser is doing its job:

1. **The "+gain" number misleads.** `gain_window` is incoming player's window points minus the
   outgoing player's. João Pedro → Evanilson showed +14.9, but João Pedro was benched either way;
   at team level it was worth about the same as the recommended Davis → Van Hecke (~+2.5 each in GW10).
2. **Plans don't nest.** 1 FT said Davis → Van Hecke; 2 FT said João Pedro → Evanilson + Davis →
   Gabriel, and Van Hecke vanished.
3. **The card contradicts itself.** João Pedro was flagged a priority sell (out 2 of 3 GWs) while
   the recommended move sold someone else.

These are presentation and decision-rule flaws, not model-accuracy problems, so they're fixed
deterministically. Tuning model constants from results is out of scope (needs saved
projected-vs-actual data across several GWs).

## Goals / non-goals

- Goal: every number on the Transfers card means "what this does to my team's projected points".
- Goal: moving the FT / hit selectors only ever *adds* moves, unless a clearly better plan exists,
  and then the card says so.
- Goal: a flagged priority sell is either sold or the card explains, with a number, why not.
- Non-goal: changing the projection model, captain logic, chips, or rival mode.
- Non-goal: the GW review feature itself (separate piece of work, next).
- Anti-goal: hiding a clearly better plan to keep things tidy; costing more than a couple of
  projected points for consistency.

## Approaches (decided 2026-11-15 — user took all three recommendations)

| Fix | Considered | Picked |
|---|---|---|
| 1. Gain number | A. team-level gain per move (undo one move, re-pick XI) · B. plan total only | **A** |
| 2. Nesting | A. nested with escape hatch · B. always nested · C. free solves + explain differences | **A** |
| 3. Priority sell | A. prefer within a near-tie, else explain · B. always sell first | **A** |

## Design

### 1. Team-level gain per transfer
- For each paired transfer (out → in, paired within position as today by `_pair_transfers`), take
  the scenario's final squad, swap `in` back to `out`, re-pick the best XI + captain per window GW,
  and score it the same way as `Solution.raw_total` (raw, undecayed, captain counted twice).
  `gain_window` = scenario raw total − that counterfactual total (hit cost excluded from both).
- Best XI for a fixed 15 is a small enumeration (formations within `XI_RANGE`, top-n per position,
  captain = top points in XI) — no MILP needed.
- The reason text keeps the in-vs-out comparison ("Evanilson projects 16.9 … vs 2.1 for João Pedro").
- Per-move gains needn't sum to `net_gain_window` (moves interact); that's accepted.

### 2. Nested plans with an escape hatch
- Each scenario's base plan: `(ft, hits)` with `hits > 0` nests on `(ft, hits − 4)`; `(ft, 0)` with
  `ft > 1` nests on `(ft − 1, 0)`; `(1, 0)` has no base. Solve in that order.
- `optimise()` gains `keep_in` / `keep_out` (force squad membership on / off). A nested solve
  passes the base plan's ins and outs. `optimise_with_guardrail` passes them through to both its solves.
- Escape hatch: also solve without the nesting constraint. If its raw total beats the nested one by
  more than `NEST_TIE_PTS = 2.0` (same size as `NEAR_TIE_PTS`), use the free solve and set a new
  scenario field `plan_note`, e.g. "With 2 FT, Gabriel replaces Van Hecke: +3.1 better over 3 GWs".
  Otherwise `plan_note` is null.
- Hit-note logic (`_hit_note` / extras) keeps working; with nesting, a hit plan is usually the
  hit-free plan plus extra moves, so its text gets simpler and more accurate.

### 3. Priority sells
- Applied while solving each scenario, before the nesting escape hatch compares: if any priority
  sell is still in the chosen squad and the scenario makes ≥ 1 move, solve again with priority
  sells in `keep_out` (plus the nesting constraints). If that plan is within
  `PRIORITY_SELL_TIE_PTS = 2.0` raw points of the chosen one, use it.
- Otherwise keep the chosen plan, and that scenario's priority-sell `reason` becomes e.g.
  "Out for 2 of the next 3 GWs · holding: selling him now costs 3.4 over 3 GWs vs this plan".
- Nesting carries the sale forward, so it's decided once in the 1-move plan and stays.

### Payload / PWA
- `gain_window` keeps its name and type; its meaning changes to team-level gain. Payload stays
  version 1.
- New scenario field `plan_note: string | null`. In `web/src/brief/types.ts` it's optional
  (`plan_note?: string | null`) so older rows still render. `cards.tsx` shows it under the
  transfer list when present.
- Priority-sell `reason` text changes only; no shape change.

### Constraints
- Scenario solving currently takes ~1.3s of a ~35s run; extra solves (nested + free + priority)
  roughly triple that. Acceptable; log the scenario lap as today.
- Displayed numbers stay raw (decision #16 convention); decay and rival weights only steer choices.
- Tests in `tests/` stay green; add tests for each fix.
- Update CLAUDE.md decision #16 with three bullets describing the new rules.

## Left to the builder
- Exact wording of `plan_note` and the priority-sell hold text (keep the style of existing reasons).
- Where the helpers live (e.g. a new `brief/plans.py` vs extending `optimise.py`).
- How the counterfactual-XI scorer is shared with or kept separate from the optimiser.
