-- 0015: every player's projection per brief run, for measuring projected vs actual points.
-- The brief engine upserts on the PK every run, so the last run before a GW's deadline is
-- what remains for that GW (after the deadline runs target the next GW). Idempotent.

create table if not exists player_projections (
  season        text not null,
  made_for_gw   int not null,          -- the GW the brief was advising on
  gw            int not null,          -- the projected GW (inside that brief's window)
  player_id     int not null,
  points        real not null,
  captain_basis real not null,
  minutes       real not null,
  generated_at  timestamptz not null,
  primary key (season, made_for_gw, gw, player_id)
);

-- Engine-only (service role). No browser policies: analysis happens in Studio.
alter table player_projections enable row level security;
revoke all on player_projections from anon, authenticated;
