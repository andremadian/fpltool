-- ==================================================================
-- Attackers — averaged projection over the next N gameweeks
-- ==================================================================
-- One row per player. The sibling query attackers_projection.sql scores each
-- (player × remaining fixture) pair, which returns ~37 rows per player early
-- in a season and lets one player's whole run of easy fixtures fill the LIMIT.
-- This version scores the same way, then collapses the window to a single row.
--
-- Per-fixture score is unchanged from attackers_projection.sql:
--   (xGI/game last 5)  ×  (opponent xGC/game last 5)  ×  (form_recent / 5)
--
-- Note this is a bare product with no smoothing constants — unlike the
-- defensive query, which adds +0.5 to each denominator term. So any zero
-- factor zeroes the score: a player with no xGI in the window scores 0
-- regardless of fixtures, and an opponent with 0 xGC conceded zeroes every
-- attacker facing them. That is fine mid-season but brutal in the opening
-- weeks, when most players have one match of data and many have xGI = 0.
--
-- `opponent xGC` comes from the team_history view, where team_xgc is
-- MAX(xgc) across the team's players rather than SUM (migration 0002) —
-- xgc scales with minutes, so summing would overcount. Read it as "xG the
-- opponent conceded in that match". Higher = weaker defence = better target.
--
-- AVG vs TOTAL — read both columns, they answer different questions.
--   avg_projection   — per-match quality of the run. Blind to blanks: a team
--                      playing 4 of the next 5 GWs is judged on those 4.
--                      Use it for "who is the better pick per game".
--   total_projection — the same scores summed. Rewards double gameweeks and
--                      punishes blanks, because a missing fixture contributes
--                      nothing. Use it for "who returns most over the window".
--   fixtures_in_window — how many fixtures actually fell in the window.
--                      Anything below gw_horizon is a blank; above it, a DGW.
-- Ranking by avg_projection alone will happily recommend a player who only
-- plays twice in five gameweeks, so check fixtures_in_window before acting.
--
--
-- TWO SCORES, DIFFERENT PURPOSES.
--   avg_projection / total_projection — the original composite. UNITLESS:
--     a product of xG-flavoured terms and a form multiplier. Sharper at
--     ranking players against each other, but the magnitude means nothing on
--     its own (a "33" is not 33 of anything).
--   proj_points_per_game / proj_points_window — in ACTUAL FPL POINTS. Built
--     as form_recent (real points per match over the last 5) scaled by how
--     easy each fixture is relative to the league:
--         points_per_game  =  form_recent  x  (fixture difficulty multiplier)
--     Cruder than the composite — it knows nothing about xG — but you can
--     sanity-check it against reality, and proj_points_window is a genuine
--     "expected points over the next N gameweeks" figure.
--   Rank by avg_projection; use proj_points_window to judge whether a move is
--   worth a -4 hit. If the two disagree sharply, the player's points and
--   their underlying numbers are telling different stories — worth a look.
--
--
-- SMALL-SAMPLE SHRINKAGE (params.shrink_games). form_recent is points per
-- match over at most 5 games — and after one gameweek it IS that one game.
-- Feeding it straight into a points projection extrapolates a single haul
-- across the whole window: at GW2 the raw formula projected De Cuyper at
-- 109 points over 5 gameweeks, because he scored 17 once. So the points
-- figure pulls form toward the league average, weighted by how much evidence
-- there is:
--     shrunk_ppg = (pts_sum + league_avg_ppg * shrink_games)
--                  / (recent_games + shrink_games)
-- With 1 game played and shrink_games = 3, a 17-point haul reads as ~6.5 ppg;
-- with a full 5-game window the adjustment is mild; set shrink_games = 0 to
-- disable it and use raw form. This affects ONLY proj_points_*, never
-- avg_projection / total_projection or the form_recent column, both of which
-- stay raw.
--
-- The difficulty multiplier is clamped to [points_adj_floor, points_adj_cap].
-- Without a clamp, one-game-sample opponent numbers produce multipliers like
-- 2.5x (league_avg_xgc is 1.56 but the per-team spread runs 0.20-3.87), which
-- would project a 17 ppg player at 40+ points a match. The clamp keeps the
-- fixture adjustment inside a believable +/-60%.
--
-- Requires: migrations 0001 (base), 0002 (xgc), 0003 (fixtures),
-- 0005 (season), 0013 (players_master.last_seen_season).
--
-- SEASON SAFETY (decisions #10, #13, #14): every source is pinned to the
-- latest season in `fixtures`, and the club-enumeration join is additionally
-- pinned on players_master.last_seen_season, because FPL re-issues both
-- player IDs and team IDs 1-20 each season and players_master never deletes
-- old rows.
--
-- EARLY SEASON. With N gameweeks played the "last 5" form window holds at
-- most N games, so the mid-season thresholds (3 games / 180 mins) return zero
-- rows until GW3. Defaults below are set for the opening weeks; raise them to
-- 3 / 180 from GW5 onward. Until then treat the ranking as directional — one
-- goal in one match can dominate. gp_window shows what each row is built on.
--
-- Tunable knobs:
--   - params.gw_horizon — how many gameweeks to average over
--   - params.min_games / params.min_mins — appearance thresholds (see above)
--   - LIMIT
--   - rn <= 5 — form window size
--   - position filter — 'FWD','MID' only for pure attackers; 'DEF' is included
--     by default to surface attacking full-backs
--   - Add `and pm.price <= 7.0` to the final WHERE for budget options
-- ==================================================================

with params as (
  select 5   as gw_horizon,        -- gameweeks to average the projection over
         1   as min_games,         -- raise to 3   from GW5 onward
         60  as min_mins,          -- raise to 180 from GW5 onward
         0.6 as points_adj_floor,  -- clamp on the fixture-difficulty
         1.6 as points_adj_cap,    -- multiplier (see header)
         3   as shrink_games       -- small-sample pull toward league mean;
                                   -- 0 disables (see header)
),
current_season as (
  select max(season) as season from fixtures
),
last_5_per_player as (
  select ph.*,
         row_number() over (partition by player_id order by gw desc) as rn
  from player_history ph
  where minutes > 0
    and season = (select season from current_season)
),
player_recent as (
  select player_id,
         count(*)          filter (where rn <= 5) as recent_games,
         sum(minutes)      filter (where rn <= 5) as recent_mins,
         sum(xgi)          filter (where rn <= 5) as xgi_sum,
         sum(xg)           filter (where rn <= 5) as xg_sum,
         sum(xa)           filter (where rn <= 5) as xa_sum,
         sum(goals)        filter (where rn <= 5) as goals_sum,
         sum(assists)      filter (where rn <= 5) as assists_sum,
         sum(total_points) filter (where rn <= 5) as pts_sum
  from last_5_per_player
  where rn <= 5
  group by player_id
),
last_5_per_team as (
  select th.*,
         row_number() over (partition by team_id order by gw desc) as rn
  from team_history th
  where th.season = (select season from current_season)
),
team_def as (
  select team_id, avg(team_xgc) as avg_xgc_last_5
  from last_5_per_team
  where rn <= 5
  group by team_id
),
-- League mean points per match over the same window — the value that
-- small samples are pulled toward in the points-scaled figure.
league_ppg as (
  select avg(total_points)::numeric as avg_ppg
  from last_5_per_player
  where rn <= 5
),
-- League baseline over the same window, so a fixture can be expressed as
-- "easier or harder than an average opponent" for the points-scaled figure.
league_avg as (
  select avg(team_xgc) as avg_xgc,
         avg(total_xg)  as avg_xg
  from last_5_per_team
  where rn <= 5
),
-- The window: the next unplayed gameweek, plus gw_horizon - 1 after it.
horizon as (
  select min(gw)                                          as first_gw,
         min(gw) + (select gw_horizon from params) - 1     as last_gw
  from fixtures
  where finished = false and gw is not null
    and season = (select season from current_season)
),
upcoming as (
  select id, gw, kickoff_time, home_team_id, away_team_id,
         home_difficulty, away_difficulty
  from fixtures
  where finished = false and gw is not null
    and season = (select season from current_season)
    and gw between (select first_gw from horizon)
               and (select last_gw  from horizon)
),
-- Only current-season players may be enumerated by club: team IDs 1-20 are
-- re-issued each season, so a leftover row would otherwise attach itself to
-- whichever club inherited its old team_id.
player_fixtures as (
  select pm.id as player_id, pm.team_id as player_team_id,
         u.gw, u.kickoff_time, 'H' as venue,
         u.away_team_id as opponent_team_id, u.home_difficulty as fdr
  from upcoming u
  join players_master pm
    on pm.team_id = u.home_team_id
   and pm.last_seen_season = (select season from current_season)
  union all
  select pm.id as player_id, pm.team_id as player_team_id,
         u.gw, u.kickoff_time, 'A' as venue,
         u.home_team_id as opponent_team_id, u.away_difficulty as fdr
  from upcoming u
  join players_master pm
    on pm.team_id = u.away_team_id
   and pm.last_seen_season = (select season from current_season)
),
-- One row per (player, fixture in window) — same score as the per-fixture query.
scored as (
  select pf.player_id,
         pf.gw,
         pf.venue,
         pf.fdr,
         ot.short_name          as opponent,
         td.avg_xgc_last_5      as opp_xgc,
         (pr.xgi_sum / pr.recent_games)
           * td.avg_xgc_last_5
           * (pr.pts_sum::numeric / pr.recent_games / 5.0)  as fixture_score,
         -- Points-scaled companion: real points-per-game, adjusted by how
         -- weak this opponent's defence is relative to the league average.
         -- Higher opponent xGC = leakier defence = easier fixture.
         ((pr.pts_sum + (select avg_ppg from league_ppg)
                          * (select shrink_games from params))::numeric
            / (pr.recent_games + (select shrink_games from params)))
           * least(
               greatest(
                 td.avg_xgc_last_5 / (select avg_xgc from league_avg),
                 (select points_adj_floor from params)
               ),
               (select points_adj_cap from params)
             )                                              as fixture_points
  from player_fixtures pf
  join player_recent pr on pr.player_id = pf.player_id
  join teams ot         on ot.id        = pf.opponent_team_id
  join team_def td      on td.team_id   = pf.opponent_team_id
  where pr.recent_games >= (select min_games from params)
    and pr.recent_mins  >= (select min_mins  from params)
),
-- Collapse the window to one row per player.
horizon_agg as (
  select player_id,
         count(*)                as fixtures_in_window,
         avg(fixture_score)      as avg_projection,
         sum(fixture_score)      as total_projection,
         avg(fixture_points)     as proj_points_per_game,
         sum(fixture_points)     as proj_points_window,
         min(fixture_score)      as worst_fixture,
         max(fixture_score)      as best_fixture,
         avg(fdr)                as avg_fdr,
         avg(opp_xgc)            as avg_opp_xgc,
         string_agg(
           opponent || ' (' || venue || ')',
           ', ' order by gw
         )                       as fixture_run
  from scored
  group by player_id
)
select
  pm.web_name,
  pm.position,
  pm.price,
  pt.short_name                                            as team,
  pm.form                                                  as fpl_form,
  pr.recent_games                                          as gp_window,
  round(pr.pts_sum::numeric / pr.recent_games, 2)          as form_recent,
  round(((pr.pts_sum + (select avg_ppg from league_ppg)
                     * (select shrink_games from params))::numeric
         / (pr.recent_games + (select shrink_games from params))), 2)
                                                           as form_shrunk,
  round((pr.xgi_sum / pr.recent_games)::numeric, 2)        as xgi_per_game,
  round((pr.xg_sum  / pr.recent_games)::numeric, 2)        as xg_per_game,
  round((pr.xa_sum  / pr.recent_games)::numeric, 2)        as xa_per_game,
  pr.goals_sum                                             as goals_window,
  pr.assists_sum                                           as assists_window,
  ha.fixtures_in_window,
  round(ha.avg_fdr::numeric, 2)                            as avg_fdr,
  round(ha.avg_opp_xgc::numeric, 2)                        as avg_opp_xgc_per_game,
  round(ha.proj_points_per_game::numeric, 2)               as proj_points_per_game,
  round(ha.proj_points_window::numeric, 1)                 as proj_points_window,
  round(ha.avg_projection::numeric, 3)                     as avg_projection,
  round(ha.total_projection::numeric, 3)                   as total_projection,
  round(ha.worst_fixture::numeric, 3)                      as worst_fixture,
  round(ha.best_fixture::numeric, 3)                       as best_fixture,
  ha.fixture_run
from horizon_agg ha
join players_master pm on pm.id        = ha.player_id
join teams pt          on pt.id        = pm.team_id
join player_recent pr  on pr.player_id = ha.player_id
where pm.position in ('MID', 'FWD', 'DEF')
order by ha.avg_projection desc
limit 30;
