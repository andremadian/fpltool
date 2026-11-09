-- ============================================
-- Defenders — projection for upcoming fixtures
-- ============================================
-- For each defender's upcoming fixture, scores them by
--   (CBIT/game last 5)  ×  (form_recent / 5)
--     ───────────────────────────────────────────────────────
--   (own xGC/game last 5 + 0.5)  ×  (opp xG/game last 5 + 0.5)
--
-- High CBIT volume + tight own defense + opponent not creating
-- + currently in form = high score. The +0.5 prevents divide-by-zero
-- and dampens extreme matchups.
--
-- Also returns `form_3gw` and `form_delta` (3GW form minus 5GW form)
-- as acceleration signals:
--   form_delta > 0  → player is heating up; projection may understate ceiling
--   form_delta < 0  → player is cooling off; projection may overstate ceiling
--   form_delta ≈ 0  → signal stable, trust the projection
--
-- Requires: migrations 0001 (base), 0002 (xgc), 0003 (fixtures),
-- 0005 (season), 0013 (players_master.last_seen_season).
--
-- SEASON SAFETY (decisions #10, #13, #14). Every source is pinned to the
-- latest season in `fixtures`, and the club-enumeration join is additionally
-- pinned on `players_master.last_seen_season`:
--   - player_history / team_history hold every season; without the filter
--     the "last 5" window silently reaches back into last season's GW38.
--   - players_master is upserted by id and never deleted, and FPL re-issues
--     both player IDs and team IDs 1-20 each season — so enumerating players
--     by club without `last_seen_season` attaches last season's leftovers to
--     whichever club inherited their old team_id.
-- team_history is itself keyed through players_master, so it is only valid
-- for the current season — which is exactly how it is used here.
--
-- EARLY SEASON. The `params` CTE below matters: with N gameweeks played the
-- "last 5" window is at most N games, so the mid-season thresholds
-- (3 games / 180 mins) return ZERO rows until GW3. Defaults here are set for
-- the opening weeks; raise them to 3 / 180 from GW5 onward. Note that with
-- fewer than 3 GWs played, form_3gw == form_recent and form_delta == 0 —
-- the acceleration signal only becomes meaningful once the 3GW and 5GW
-- windows actually differ (GW4+).
--
-- Tunable knobs:
--   - params.min_games / params.min_mins — appearance thresholds (see above)
--   - LIMIT
--   - rn <= 5 — window size
--   - position filter — narrow to 'DEF' for pure defender picks
--   - The +0.5 smoothing constants — raise to dampen, lower for harsher rejection of bad matchups
--   - Uncomment the `gw_horizon` filter in `upcoming` to score only the next
--     N gameweeks instead of every remaining fixture
-- ============================================

with params as (
  select 1  as min_games,   -- raise to 3   from GW5 onward
         60 as min_mins,    -- raise to 180 from GW5 onward
         3  as gw_horizon   -- only used if the filter below is uncommented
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
         sum(cbit)         filter (where rn <= 5) as cbit_sum,
         sum(xgc)          filter (where rn <= 5) as xgc_sum,
         sum(clean_sheets) filter (where rn <= 5) as cs_sum,
         sum(total_points) filter (where rn <= 5) as pts_sum,
         count(*)          filter (where rn <= 3) as games_3gw,
         sum(total_points) filter (where rn <= 3) as pts_sum_3gw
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
team_atk as (
  select team_id, avg(total_xg) as avg_xg_last_5
  from last_5_per_team
  where rn <= 5
  group by team_id
),
upcoming as (
  select id, gw, kickoff_time, home_team_id, away_team_id,
         home_difficulty, away_difficulty
  from fixtures
  where finished = false and gw is not null
    and season = (select season from current_season)
    -- and gw <= (select min(gw) from fixtures
    --            where finished = false and gw is not null
    --              and season = (select season from current_season))
    --           + (select gw_horizon from params) - 1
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
)
select
  pm.web_name,
  pm.position,
  pm.price,
  pm.form                                                     as fpl_form,
  round((pr.pts_sum::numeric / pr.recent_games), 2)           as form_recent,
  case when pr.games_3gw > 0
       then round((pr.pts_sum_3gw::numeric / pr.games_3gw), 2)
  end                                                         as form_3gw,
  case when pr.games_3gw > 0
       then round(
              (pr.pts_sum_3gw::numeric / pr.games_3gw)
              - (pr.pts_sum::numeric / pr.recent_games),
              2
            )
  end                                                         as form_delta,
  pr.recent_games                                             as gp_window,
  pf.gw                                                       as upcoming_gw,
  pf.kickoff_time,
  pf.venue,
  pt.short_name                                               as player_team,
  ot.short_name                                               as opponent,
  pf.fdr,
  round((pr.cbit_sum::numeric / pr.recent_games), 1)          as cbit_per_game,
  round((pr.xgc_sum::numeric / pr.recent_games), 2)           as own_xgc_per_game,
  round(ta.avg_xg_last_5::numeric, 2)                         as opp_xg_per_game,
  round(
    (
      (pr.cbit_sum::numeric / pr.recent_games)
      * (pr.pts_sum::numeric / pr.recent_games / 5.0)
      / ((pr.xgc_sum::numeric / pr.recent_games + 0.5) * (ta.avg_xg_last_5 + 0.5))
    )::numeric,
    3
  )                                                           as projection_score
from player_fixtures pf
join players_master pm on pm.id = pf.player_id
join teams pt on pt.id = pf.player_team_id
join teams ot on ot.id = pf.opponent_team_id
join player_recent pr on pr.player_id = pm.id
join team_atk ta on ta.team_id = pf.opponent_team_id
where pr.recent_games >= (select min_games from params)
  and pr.recent_mins  >= (select min_mins  from params)
  and pm.position in ('DEF', 'GKP', 'MID')
order by projection_score desc, pf.gw asc
limit 30;
