-- ==================================================================
-- Transfer overview — combined attacking + defensive projection
-- ==================================================================
-- One row per player, blending both projection models into a single ranking
-- so every position can be compared on one list. Built for the question
-- "who should I bring in?" rather than "who is the best defender".
--
-- WHY A BLEND, NOT A SUM. The two models produce numbers on wildly different
-- scales — attacking avg_projection currently spans 0-6.7, defensive 0-23.6.
-- Adding them would make the composite a defensive metric wearing a disguise.
-- So each model's score is converted to a PERCENTILE (0-100) across the whole
-- player pool first, then the two percentiles are blended using
-- position_weights below. attack_pct 90 means "better attacking projection
-- than 90% of players in this window".
--
-- POSITION WEIGHTS. Attacking output matters more the further forward a
-- player plays; clean sheets and defensive contributions matter more at the
-- back. Defaults:
--     FWD  100% attack /   0% defence
--     MID   70% attack /  30% defence
--     DEF   30% attack /  70% defence
--     GKP    0% attack / 100% defence
-- Edit the position_weights CTE to taste — e.g. raise DEF's attacking weight
-- if you specifically hunt attacking full-backs.
--
-- THREE RANKING COLUMNS, READ THEM TOGETHER.
--   composite_score      — 0-100, the weighted percentile blend. Cross-position
--                          comparable. This is the default sort.
--   proj_points_window   — expected FPL points over the window, in real points.
--                          Uses one blended fixture-difficulty multiplier per
--                          position rather than two, so a forward's number is
--                          driven by how leaky the opponent's defence is and a
--                          defender's by how toothless their attack is.
--   proj_pts_per_million — proj_points_window / price. The budget question.
-- composite_score ranks on underlying process (xGI, CBIT, xGC); the points
-- columns rank on actual returns. Where they disagree, one of the two is
-- wrong and it is worth knowing which.
--
-- AVAILABILITY. The final WHERE keeps only status 'a' (available) and 'd'
-- (doubtful) and requires chance_of_playing_next_round >= params.min_chance.
-- FPL leaves that column NULL when there is no doubt at all, hence the
-- coalesce.
--   Be clear about what this filter does and does not do. 118 of the 610
-- current-season players carry a non-available status, but an injured player
-- who has not appeared has no player_history rows either, so he never reaches
-- the pool — the status filter currently excludes ZERO extra players. It
-- earns its place later in the season, when someone plays five gameweeks and
-- then picks up a knock: that player DOES have form, and without the filter
-- would be recommended while injured.
--   What matters right now is the surfaced columns, not the filter. Seven
-- players in the pool are doubtful (status 'd'), including two in the top
-- six: Mendy (thigh, 75%) and Ajayi (hamstring, 75%). They rank on their form
-- and are not removed. Read `status`, `chance_next` and `news` on every row
-- before acting, or set params.min_chance to 100 to drop every doubt.
--
-- GOALKEEPERS ARE UNDER-RATED BY THE COMPOSITE — a known limitation. The
-- defensive model is driven by CBIT, which is a defender's stat: mean CBIT
-- per appearance is 6.06 for DEF but 1.25 for GKP. A keeper's real value is
-- saves and clean sheets, which the model does not read. So GKPs bunch at the
-- bottom (best keeper scores composite 65 against 99 for the best defender)
-- and will never surface in a global top-40. Use `pos_rank`, or add
-- `and pm.position = 'GKP'` to the final WHERE, to shortlist keepers — never
-- read their absence from the top of this list as a verdict.
--
-- SMALL-SAMPLE SHRINKAGE (params.shrink_games) applies to the points columns
-- exactly as in the two sibling horizon queries: form is pulled toward the
-- league mean, weighted by how many games back it. Set 0 to disable. It does
-- not touch composite_score.
--
-- Requires: migrations 0001 (base), 0002 (xgc), 0003 (fixtures),
-- 0005 (season), 0006 (availability), 0013 (last_seen_season).
--
-- SEASON SAFETY (decisions #10, #13, #14): every source is pinned to the
-- latest season in `fixtures`, and the club-enumeration join is additionally
-- pinned on players_master.last_seen_season, because FPL re-issues both
-- player IDs and team IDs 1-20 each season and players_master never deletes
-- old rows.
--
-- EARLY SEASON. With N gameweeks played the form window holds at most N
-- games. Defaults below are set for the opening weeks; raise min_games /
-- min_mins to 3 / 180 from GW5 onward. While gp_window reads 1, percentiles
-- are ranking single performances — directional only.
--
-- Sibling queries: attackers_projection_horizon.sql and
-- defenders_projection_horizon.sql keep the models separate, with the
-- per-model diagnostic columns (xg/xa split, own xGC, best/worst fixture).
-- Come here to shortlist, go there to check why.
-- ==================================================================

with params as (
  select 5   as gw_horizon,        -- gameweeks to project over
         1   as min_games,         -- raise to 3   from GW5 onward
         60  as min_mins,          -- raise to 180 from GW5 onward
         0   as min_chance,        -- min chance_of_playing_next_round (%)
         0.6 as points_adj_floor,  -- clamp on the fixture-difficulty
         1.6 as points_adj_cap,    -- multiplier
         3   as shrink_games       -- small-sample pull toward league mean
),
-- Attacking vs defensive weighting per position. Must sum to 1.0 per row.
position_weights (position, w_attack, w_defence) as (
  values ('FWD', 1.00, 0.00),
         ('MID', 0.70, 0.30),
         ('DEF', 0.30, 0.70),
         ('GKP', 0.00, 1.00)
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
         sum(goals)        filter (where rn <= 5) as goals_sum,
         sum(assists)      filter (where rn <= 5) as assists_sum,
         sum(cbit)         filter (where rn <= 5) as cbit_sum,
         sum(xgc)          filter (where rn <= 5) as xgc_sum,
         sum(clean_sheets) filter (where rn <= 5) as cs_sum,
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
-- Opponent leakiness (target for attackers) and opponent threat (danger for
-- defenders), both over the same 5-GW window.
team_form as (
  select team_id,
         avg(team_xgc) as avg_xgc_last_5,
         avg(total_xg) as avg_xg_last_5
  from last_5_per_team
  where rn <= 5
  group by team_id
),
league_avg as (
  select avg(team_xgc) as avg_xgc,
         avg(total_xg)  as avg_xg
  from last_5_per_team
  where rn <= 5
),
league_ppg as (
  select avg(total_points)::numeric as avg_ppg
  from last_5_per_player
  where rn <= 5
),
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
-- One row per (player, fixture in window). Both model scores plus the
-- position-blended points figure are computed per fixture, because all three
-- depend on that specific opponent.
scored as (
  select pf.player_id,
         pf.gw,
         pf.venue,
         pf.fdr,
         ot.short_name as opponent,

         -- Attacking model: own xGI x opponent leakiness x form multiplier.
         (pr.xgi_sum / pr.recent_games)
           * tf.avg_xgc_last_5
           * (pr.pts_sum::numeric / pr.recent_games / 5.0)   as attack_component,

         -- Defensive model: own CBIT x form, damped by own xGC and the
         -- opponent's threat. +0.5 avoids divide-by-zero and softens extremes.
         (pr.cbit_sum::numeric / pr.recent_games)
           * (pr.pts_sum::numeric / pr.recent_games / 5.0)
           / ((pr.xgc_sum::numeric / pr.recent_games + 0.5)
              * (tf.avg_xg_last_5 + 0.5))                    as defence_component,

         -- Points model: shrunk form x ONE fixture multiplier, blended by
         -- position. The attacking half rewards a leaky opponent; the
         -- defensive half rewards a toothless one — note the inverted ratio.
         ((pr.pts_sum + (select avg_ppg from league_ppg)
                      * (select shrink_games from params))::numeric
          / (pr.recent_games + (select shrink_games from params)))
           * (
               w.w_attack * least(
                 greatest(tf.avg_xgc_last_5 / (select avg_xgc from league_avg),
                          (select points_adj_floor from params)),
                 (select points_adj_cap from params))
             + w.w_defence * least(
                 greatest(((select avg_xg from league_avg) + 0.5)
                            / (tf.avg_xg_last_5 + 0.5),
                          (select points_adj_floor from params)),
                 (select points_adj_cap from params))
             )                                               as fixture_points
  from player_fixtures pf
  join players_master pm    on pm.id        = pf.player_id
  join position_weights w   on w.position   = pm.position
  join player_recent pr     on pr.player_id = pf.player_id
  join teams ot             on ot.id        = pf.opponent_team_id
  join team_form tf         on tf.team_id   = pf.opponent_team_id
  where pr.recent_games >= (select min_games from params)
    and pr.recent_mins  >= (select min_mins  from params)
),
horizon_agg as (
  select player_id,
         count(*)                    as fixtures_in_window,
         avg(attack_component)       as avg_attack,
         avg(defence_component)      as avg_defence,
         avg(fixture_points)         as proj_points_per_game,
         sum(fixture_points)         as proj_points_window,
         avg(fdr)                    as avg_fdr,
         string_agg(opponent || ' (' || venue || ')', ', ' order by gw)
                                     as fixture_run
  from scored
  group by player_id
),
-- Percentile-rank each model across the whole pool so the two become
-- comparable, then blend by position weight.
ranked as (
  select ha.*,
         100 * percent_rank() over (order by ha.avg_attack)  as attack_pct,
         100 * percent_rank() over (order by ha.avg_defence) as defence_pct
  from horizon_agg ha
)
select
  pm.web_name,
  pm.position,
  pm.price,
  pt.short_name                                            as team,
  pm.status,
  coalesce(pm.chance_of_playing_next_round, 100)            as chance_next,
  pm.ownership,
  pr.recent_games                                           as gp_window,
  round(pr.pts_sum::numeric / pr.recent_games, 2)            as form_recent,
  round((pr.xgi_sum  / pr.recent_games)::numeric, 2)         as xgi_per_game,
  round( pr.cbit_sum::numeric / pr.recent_games, 1)          as cbit_per_game,
  round( pr.xgc_sum::numeric  / pr.recent_games, 2)          as own_xgc_per_game,
  pr.goals_sum                                              as goals_window,
  pr.assists_sum                                            as assists_window,
  pr.cs_sum                                                 as cs_window,
  r.fixtures_in_window,
  round(r.avg_fdr::numeric, 2)                              as avg_fdr,
  round(r.attack_pct::numeric, 1)                           as attack_pct,
  round(r.defence_pct::numeric, 1)                          as defence_pct,
  round((w.w_attack * r.attack_pct
       + w.w_defence * r.defence_pct)::numeric, 1)          as composite_score,
  round(r.proj_points_per_game::numeric, 2)                 as proj_points_per_game,
  round(r.proj_points_window::numeric, 1)                   as proj_points_window,
  round((r.proj_points_window / pm.price)::numeric, 2)      as proj_pts_per_million,
  rank() over (
    partition by pm.position
    order by (w.w_attack * r.attack_pct + w.w_defence * r.defence_pct) desc
  )                                                         as pos_rank,
  pm.news,
  r.fixture_run
from ranked r
join players_master pm  on pm.id        = r.player_id
join position_weights w on w.position   = pm.position
join teams pt           on pt.id        = pm.team_id
join player_recent pr   on pr.player_id = r.player_id
-- Availability: 'a' available, 'd' doubtful, 'i' injured, 's' suspended,
-- 'u' unavailable (left club / not registered). Keep only the first two.
where pm.status in ('a', 'd')
  and coalesce(pm.chance_of_playing_next_round, 100)
        >= (select min_chance from params)
order by composite_score desc, proj_points_window desc
limit 40;
