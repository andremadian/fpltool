// Mirrors the version-1 payload built by `brief/payload.py`. Field names and
// nullability match it exactly; change both sides together.

export type Position = 'GKP' | 'DEF' | 'MID' | 'FWD'

export interface PlayerRef {
  id: number
  name: string
  team: string
  pos: Position
  price: number
}

export interface PlayerFlag {
  status: string
  chance: number | null
  news: string
}

export interface PlayerSlot extends PlayerRef {
  proj: number
  flag: PlayerFlag | null
}

/** A PlayerSlot plus its target-GW captain basis (expected output, 1 decimal). */
export interface BasisSlot extends PlayerSlot {
  basis: number
}

export interface CaptainSlot extends BasisSlot {
  reason: string
}

export interface Transfer {
  out: PlayerRef
  in: PlayerRef
  gain_window: number
  reason: string
}

export interface PrioritySell {
  player: PlayerRef
  reason: string
}

export type ChipCode = 'wildcard' | 'freehit' | 'bboost' | '3xc'

export interface ChipAdvice {
  chip: ChipCode
  gain_now: number
  best_gw: number
  gain_best: number
  play_now: boolean
  reason: string
}

export interface Scenario {
  transfers: Transfer[]
  hit_cost: number
  net_gain_window: number
  hit_note: string | null
  /** Why this plan drops a move from the smaller plan (absent on briefs before Nov 2026). */
  plan_note?: string | null
  priority_sells: PrioritySell[]
  formation: string
  xi: PlayerSlot[]
  bench: PlayerSlot[]
  captain: CaptainSlot
  vice: BasisSlot
  /** Top 5 XI players by captain basis, highest first. */
  captain_options: BasisSlot[]
  projected_points: number
  mode_changed_answer: boolean
  chips: ChipAdvice[]
}

export interface ModeTarget {
  entry_id: number
  team_name: string
  player_name: string
  rank: number
  total: number
}

export interface Mode {
  kind: 'defend' | 'chase'
  my_rank: number
  my_total: number
  /** Target total minus my total: negative when I lead. */
  gap: number
  target: ModeTarget | null
}

export interface RivalRow {
  entry_id: number
  team_name: string
  player_name: string
  rank: number
  total: number
  projected_points: number | null
  /** Most likely captain for the target GW (estimated; picks are hidden until the deadline). */
  captain: string | null
  /** Captain in his last known picks (last GW's). Absent in briefs before Nov 2026. */
  last_captain?: string | null
  /** Most likely captains with P(captain) 0-1, highest first. Absent in briefs before Nov 2026. */
  captain_odds?: CaptainOdds[]
  is_target: boolean
}

export interface CaptainOdds {
  id: number
  name: string
  prob: number
}

export interface BriefInputs {
  bank: number
  squad_ids: number[]
  selling: Record<string, number>
  flagged_ids: number[]
}

export interface BriefPayload {
  version: 1
  season: string
  gw: number
  generated_at: string
  /** ISO deadline of the target GW (`gw`). */
  deadline: string
  window: number[]
  mode: Mode
  assumption: string
  rivals: RivalRow[]
  /** Keyed by `${ft}_${hits}`, e.g. '2_4'. */
  scenarios: Record<string, Scenario>
  inputs: BriefInputs
  /** Last-GW review (absent on briefs before Nov 2026, null when it couldn't be built). */
  review?: Review | null
}

/** A player with his actual FPL points in the reviewed GW. */
export interface Pts {
  id: number
  name: string
  points: number
}

export interface Move {
  out: Pts
  in: Pts
}

/** What one player swung between me and a rival; `captain` is the armband's share of `points`. */
export interface Contrib extends Pts {
  captain: number
}

export interface ReviewVsBrief {
  /** Scenario key used, e.g. '1_0': the FT and hits I actually had. */
  scenario: string
  brief_points: number
  /** My points minus the brief plan's (both net of hits). */
  delta: number
  my_transfers: Move[]
  brief_transfers: Move[]
  my_captain: Pts
  brief_captain: Pts
  best_in_my_xi: Pts
  bench_points: number
}

export interface ReviewRival {
  entry_id: number
  player_name: string
  team_name: string
  rank: number
  points: number
  hits: number
  chip: ChipCode | null
  captain: Pts & { multiplier: number }
  transfers: Move[]
  /** My points minus his. */
  swing: number
  for_me: Contrib[]
  for_them: Contrib[]
}

export interface Review {
  gw: number
  status: 'live' | 'final'
  my_points: number
  my_hits: number
  my_chip: ChipCode | null
  note: string | null
  vs_brief: ReviewVsBrief | null
  rivals: ReviewRival[]
}
