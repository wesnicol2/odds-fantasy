export interface BuildInfo {
  commit: string;
  commit_short: string;
  source: string;
  dirty: boolean;
  image_tag: string | null;
  branch: string | null;
  commit_at: string | null;
  built_at: string | null;
}

export interface HealthResponse {
  status: string;
  build: BuildInfo;
  error?: string;
}

export interface FantasyCurvePoint {
  x: number;
  survival: number;
}

export interface ProjectionPlayer {
  name: string;
  alias: string;
  pos: string;
  team: string | null;
  floor: number | null;
  mid: number | null;
  ceiling: number | null;
  mean: number | null;
  curve: FantasyCurvePoint[];
  books_used: number;
  markets_used: number;
  has_projection: boolean;
  coverage_status?: 'complete' | 'partial' | 'missing';
  required_markets?: string[];
  missing_markets?: string[];
  projection_note?: string | null;
  data_status?: 'ok' | 'degraded' | 'fetch_failed';
  data_issues?: ProviderDiagnostic[];
  locked?: boolean;
  lineup_status?: 'starter' | 'bench' | null;
  actual_points?: number | null;
}

export interface ProjectionResponse {
  week: string;
  players: ProjectionPlayer[];
  roster_positions: string[];
  started_count?: number;
  message?: string;
  error?: string;
  ratelimit?: string;
}

export interface ProbabilityPoint {
  x: number;
  probability: number;
}

export type StatGraphKind = 'continuous_density' | 'discrete_pmf' | 'threshold_gauge';

export interface ProbabilitySeries {
  id: string;
  label: string;
  points: ProbabilityPoint[];
  kind?: StatGraphKind;
}

export interface StatGraph {
  kind: StatGraphKind;
  points: ProbabilityPoint[];
}

export interface ConsensusAnchor {
  threshold: number;
  survival: number;
}

export interface ProviderDiagnostic {
  provider_id: string;
  code: string;
  message: string;
  severity: 'info' | 'warning' | 'error';
  game_id?: string | null;
  player_id?: string | null;
  market_key?: string | null;
}

export interface SportsbookLine {
  book: string;
  source: 'main' | 'alternate';
  point: number | null;
  over_odds: number | null;
  under_odds: number | null;
}

export interface PlayerBookLine {
  market_key: string;
  source: 'main' | 'alternate';
  point: number | null;
  over_odds: number | null;
  under_odds: number | null;
}

export interface PlayerBookEvidence {
  book: string;
  provider?: string | null;
  lines: PlayerBookLine[];
}

export interface MarketDetail {
  stat_range: [number, number, number];
  stat_mean?: number;
  expected_points: number;
  graph: StatGraph;
  anchors: ConsensusAnchor[];
  lines: SportsbookLine[];
}

/** Several markets summed into one comparable quantity by the backend. */
export interface CombinedMarketDetail {
  markets: string[];
  stat_range: [number, number, number];
  stat_mean?: number;
  expected_points: number;
}

export interface PlayerSearchCandidate {
  id: string;
  name: string;
  pos: string;
  team: string | null;
}

export interface PlayerSearchResponse {
  players: PlayerSearchCandidate[];
  error?: string;
}

export interface PlayerOddsDetails {
  player: {
    name: string;
    pos?: string | null;
    team?: string | null;
  };
  projection: {
    floor: number;
    mid: number;
    ceiling: number;
    mean: number;
    curve: FantasyCurvePoint[];
  } | null;
  projection_note?: string | null;
  matchup?: {
    opponent: string;
    venue: 'home' | 'away';
    commence_time: string;
    game_total: number | null;
    team_spread: number | null;
    team_implied_total: number | null;
    books_used: number;
  } | null;
  markets: Record<string, MarketDetail>;
  combined_markets?: Record<string, CombinedMarketDetail>;
  books?: PlayerBookEvidence[];
  data_status?: 'ok' | 'degraded' | 'fetch_failed';
  data_issues?: ProviderDiagnostic[];
  message?: string;
  error?: string;
  ratelimit?: string;
}

export interface ChartEvidence {
  playerId: string;
  anchors: ConsensusAnchor[];
  lines: SportsbookLine[];
}

/** One sportsbook's total and spread, plus the implied total they produce. */
export interface ImpliedBookLine {
  book: string;
  game_total: number;
  opponent_spread: number;
  implied_total: number;
}

export interface DefenseBracketRow {
  bracket: string;
  bracket_label: string;
  probability: number;
  points: number;
  contribution: number;
}

export interface DefenseBracketPick {
  opponent_points: number;
  percentile: number;
  bracket: string;
  bracket_label: string;
  points: number;
}

export interface DefenseRangeBreakdown {
  opponent_mean: number;
  sigma: number;
  floor: DefenseBracketPick;
  ceiling: DefenseBracketPick;
  mid: { points: number; brackets: DefenseBracketRow[] };
}

export interface DefenseRow {
  defense: string;
  abbr: string | null;
  opponent: string;
  game_date: string | null;
  implied_total: number | null;
  book_count: number;
  taken: boolean;
  owner: string | null;
  owned_by_current: boolean;
  floor: number | null;
  mid: number | null;
  ceiling: number | null;
  implied_books?: ImpliedBookLine[];
  range_breakdown?: DefenseRangeBreakdown | null;
}

export interface DefenseResponse {
  week: string;
  defenses: DefenseRow[];
  note?: string;
  message?: string;
  error?: string;
  ratelimit?: string;
}

export interface AdvisorSignal {
  status: string;
  detail: string;
  source: string | null;
  projected?: boolean;
  as_of?: string | null;
}

export interface AdvisorMatchup {
  week: number;
  opponent: string | null;
  opponent_abbr: string | null;
  game_date: string | null;
  recent_ppg: number | null;
  recent_games: number;
  recent_scores?: number[];
  trend: number | null;
  season_rank: number | null;
  qb: AdvisorSignal;
  ol: AdvisorSignal;
  coaching: AdvisorSignal;
  conflict_players: string[] | null;
  conflict_basis: 'week_starters' | 'current_starters' | 'unknown';
  implied_total: number | null;
  book_count: number;
  score: number | null;
  score_adjustments: {
    base: number;
    decline_bonus: number;
    qb_bonus: number;
    ol_bonus: number;
    coaching_bonus: number;
    conflict_penalty: number;
  } | null;
}

export interface AdvisorDefense {
  defense: string;
  abbr: string;
  rank: number | null;
  combined_score: number | null;
  availability: 'available' | 'taken' | 'yours' | 'unknown';
  owner: string | null;
  matchups: AdvisorMatchup[];
}

export interface DefenseAdvisorResponse {
  season: string;
  weeks: number[];
  as_of: string | null;
  issues: string[];
  note: string;
  defenses: AdvisorDefense[];
  error?: string;
  ratelimit?: string;
}

export interface LineupRow {
  slot: string;
  name: string;
  pos: string;
  team: string | null;
  points: number | null;
  floor: number | null;
  mid: number | null;
  ceiling: number | null;
  projection_note?: string | null;
  coverage_status?: 'complete' | 'partial' | 'missing';
  missing_markets?: string[];
  data_status?: 'ok' | 'degraded' | 'fetch_failed';
  locked?: boolean;
  actual_points?: number | null;
}

export interface BenchPressureRow {
  name: string;
  pos: string;
  team: string | null;
  points: number;
  projection_note?: string | null;
  coverage_status?: 'complete' | 'partial' | 'missing';
  missing_markets?: string[];
  data_status?: 'ok' | 'degraded' | 'fetch_failed';
  delta_to_lineup: number;
  direct_fp_gap?: number | null;
  displaced_points?: number | null;
  slot: string | null;
  displaces: string | null;
  displaces_slot: string | null;
}

export interface CoverageWatchRow {
  name: string;
  pos: string;
  team: string | null;
  coverage_status: 'partial' | 'missing';
  missing_markets: string[];
  has_projection: boolean;
  data_status?: 'ok' | 'degraded' | 'fetch_failed';
}

export interface LockedBenchRow {
  name: string;
  pos: string | null;
  team: string | null;
  actual_points: number | null;
  lineup_status: 'bench';
}

export interface LineupResponse {
  week: string;
  target: 'floor' | 'mid' | 'ceiling';
  lineup: LineupRow[];
  total_points: number | null;
  actual_points?: number;
  remaining_projected_points?: number;
  locked_count?: number;
  pending_actual_count?: number;
  decisions_remaining?: number;
  locked_bench?: LockedBenchRow[];
  bench_pressure: BenchPressureRow[];
  coverage_watch?: CoverageWatchRow[];
  unmodeled_slots: string[];
  unfilled_slots: string[];
  defense_note?: string;
  error?: string;
  ratelimit?: string;
}

export interface SleeperLeagueSummary {
  league_id: string;
  name: string | null;
  status: string | null;
  season: string | null;
}

export interface UserLeaguesResponse {
  username: string;
  user_id: string;
  season: string;
  leagues: SleeperLeagueSummary[];
  error?: string;
}

export interface SleeperLeagueTeam {
  roster_id: number;
  owner_id?: string | null;
  team_name: string | null;
  display_name?: string | null;
}

export interface LeagueResolution {
  league_id: string;
  name: string | null;
  season?: string | null;
  status?: string | null;
  roster_positions: string[];
  teams: SleeperLeagueTeam[];
  error?: string;
}
