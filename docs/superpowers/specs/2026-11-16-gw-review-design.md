# GW review — design

Date: 2026-11-16 · Size: project · Status: approved 2026-11-16

## Why

After each gameweek the user wants to know:

1. **Me vs the brief** — were my transfers, XI and captain better or worse than what the brief
   recommended, on actual points?
2. **Me vs my rivals** — what each rival transferred and captained, where I gained on them, where
   they gained on me.

And over time, the model should **learn**, mainly on transfers, which "felt odd". The odd parts
were fixed deterministically on 2026-11-15
([transfer-advice-fixes](2026-11-15-transfer-advice-fixes-design.md)). Real learning means measuring
projected vs actual points across many players and GWs, which needs every player's projection saved —
the brief today keeps only the squad's and recommended players'. This feature starts saving them;
tuning the model from them is a later piece of work.

Prompt: a manual GW10 review (2026-11-15) — my João Pedro → Evanilson beat the brief's Davis → Van
Hecke by 5; the Haaland shield matched Jaka but Edwin's Cherki captaincy gained him 14.

## Goals / non-goals / anti-goals

- Goal: a **"Last GW" card** on the brief screen, always showing the most recent GW whose deadline
  has passed: live during the GW, final once FPL confirms it.
- Goal: every brief run saves every player's projection for the target window, so projected vs
  actual can be measured later.
- Non-goal (later): a transfer's full 3-GW verdict, season-to-date "you vs brief" scoreboard, tuning
  model constants from saved projections, Telegram push.
- Anti-goal: a review failure must never stop the weekly brief from being written.
- Anti-goal: blaming the brief for something it never saw (a chip I played, transfers it couldn't
  know about) without saying so.

## Approaches (decided 2026-11-16)

| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | Brief engine computes the review every run and adds it to the `weekly_brief` payload; projections go to a new `player_projections` table (migration 0015) | One migration; engine now writes two tables. No new schedule, no new browser query, live weekend view for free. |
| B | Separate Tuesday review engine with its own table | New launchd job, new RLS policy, second PWA query, no live view |
| C | Like A, projections inside the payload | No migration, but ~20KB more per row and projected-vs-actual analysis means unpacking jsonb from hundreds of rows |

Surface: the user picked a card on the brief screen over a Telegram message or both.

## Design

### Which GW, which brief, which scenario
- **Reviewed GW `L`** = `target − 1` (target = the GW the brief is advising on). `L < 2` → no review.
- **Status**: `"final"` when bootstrap marks event `L` `finished` and `data_checked`, else `"live"`.
- **Recommendation used** = the latest `weekly_brief` row with `season` = this season, `gw = L`
  and `generated_at` < GW `L`'s deadline. None → review still shows rivals; the "vs brief" part
  says "No brief before the GW`L` deadline".
- **Scenario** = the one matching what I actually had: free transfers available for GW `L`
  (computed, below) clamped to 1–5, hits = my `event_transfers_cost` for `L` clamped to 0/4/8.
- **Free transfers** from my `entry/{id}/history`: 1 FT for GW2; then each GW
  `next = min(5, max(0, ft − transfers_made) + 1)`; a GW where Wildcard or Free Hit was played
  leaves `ft` unchanged for the next GW (no +1; confirmed against the user's GW10). Assumes no
  special FT top-ups this season — say so in the code.

### Actual points
- Per player: `event/{L}/live` → `stats.total_points`, `stats.minutes`.
- **Me**: points, hits, chip, captain, XI/bench and automatic subs from my `picks(L)` and
  `history` (FPL's official numbers, not recomputed).
- **The brief's plan** scored on actual points: its XI, with FPL-style automatic substitution (a
  0-minute starter is replaced by the first bench player, in bench order, who played and keeps the
  formation legal; GK only for GK), captain doubled, vice takes the armband if the captain played
  0 minutes, minus the scenario's hit cost. No chips.
- If I played a chip in `L`, the comparison still runs and the card says
  "You played <chip>; the brief's plan is scored without one."

### What the review contains (payload `review`, null when it can't be built)
- `gw`, `status` (`live`/`final`), `my_points`, `my_hits`, `my_chip`.
- `vs_brief` (null without a brief): `brief_points`, `delta` (mine − brief); `transfers`
  (mine and the brief's, each move with both players' actual points); `captain` (mine, the brief's,
  their points, and the best scorer in my XI); `bench_points` (points I left on the bench);
  `scenario` key used; `note` for the chip case.
- `rivals`: one row per league rival — name, GW points, hits, captain (name + points × multiplier),
  transfers in/out with actual points, `swing` (my GW points − theirs, hits included), and the
  biggest single contributors each way: per player, (my multiplier − their multiplier) × points,
  the captaincy part shown separately. Top 2 each way.
- Rival data for `L` comes from the FPL API: `picks(L)`, `transfers` (filtered to `event = L`),
  `history` (hits, chip). Standings for names come from the league fetch the brief already does.

### Saving projections (migration 0015)
- Table `player_projections`: `season`, `made_for_gw` (the target GW), `gw` (the projected GW, in the
  window), `player_id`, `points`, `captain_basis`, `minutes`, `generated_at`. PK
  `(season, made_for_gw, gw, player_id)`. Upserted every non-dry run, so the **last run before
  the deadline is what remains** (after the deadline, runs target the next GW and stop touching it).
- RLS on, no browser policies, `revoke all` from `anon` and `authenticated` — written by the
  engine with the service role, read from Studio for analysis.
- Engine `SCHEMA_CHECKS` requires 0015. CLAUDE.md's "brief engine writes only `weekly_brief`" rule
  becomes "writes `weekly_brief` and `player_projections`".

### PWA
- New `LastGwCard` in `web/src/brief/cards.tsx`, rendered after `ChipsCard`. Collapsed view:
  header (GW, status, my points vs brief, delta), one line each for transfers, captain, bench,
  rivals' swings. Detail (the existing `Card` `detail` pattern): every rival's contributors and
  transfers, the brief's plan line by line. Scenario selectors don't affect it.
- `types.ts`: `review?: Review | null` on the brief payload, so older rows render without the card.

### Failure handling and cost
- Review building is wrapped: any exception is logged as a warning and `review` = null; the brief
  is still written and `pipeline_runs` still records success.
- Extra API calls per run: live points (1), my picks for `L` (1), per rival transfers + history +
  picks for `L` (~3 × 3). Adds a few seconds to a ~36s run.
- Dry run computes the review and includes it in the dry-run JSON; writes no projections.

### Constraints
- Displayed numbers are actual FPL points; the brief's projected numbers are not mixed in.
- Payload stays version 1; `review` is additive.
- Sync Python, logging, type hints + docstrings; tests in `tests/` stay green; new modules get tests
  with canned API responses (no live calls in tests).

## Builder check (self-read; no separate reviewer)
Settled as designer's calls:
- A rival who played Free Hit in `L` is scored on the Free Hit squad (that's what scored).
- If both the brief's captain and vice played 0 minutes, nobody is doubled (FPL rule).
- The brief's bench order comes from the scenario's `bench` list (keepers first), as stored.
- Old brief rows (e.g. GW10's) already have every field the review reads (`scenarios.*.xi/bench/
  captain/vice/transfers/hit_cost`), so GW10 can be reviewed today.
- Wildcard/Free Hit weeks add no +1: the count carries over unchanged. Confirmed by the user on
  2026-11-16 (1 FT going into GW10; GW6 was the Wildcard). Test: the user's real GW1–GW10 history
  must give 1 FT for GW10.

## Left to the builder
- Module layout (suggest `brief/review.py` for the review, projections writer next to the insert).
- Exact copy on the card, in the style of the existing cards.
- Ordering of rival rows (suggest league rank).
