import { TeamMatchItem, TeamMetricEntry } from '../../services/api';
import { formatEditorialDate } from './MatchReportSheet01';

export function formatMatchSelectorLabel(m: TeamMatchItem, clubDisplayName: string): string {
  const roundPrefix = m.round ? `Fecha ${m.round}: ` : '';
  const homeName = m.is_home ? clubDisplayName : m.opponent_name;
  const awayName = m.is_home ? m.opponent_name : clubDisplayName;
  const homeScore = m.is_home ? (m.team_score ?? '—') : (m.opponent_score ?? '—');
  const awayScore = m.is_home ? (m.opponent_score ?? '—') : (m.team_score ?? '—');
  const venueCode = m.is_home ? 'L' : 'V';
  const datePart = m.date ? ` • ${formatEditorialDate(m.date)}` : '';
  return `${roundPrefix}${homeName} ${homeScore} – ${awayScore} ${awayName} (${venueCode})${datePart}`;
}

export interface EmptyTeamBaseInput {
  team_id: number;
  name: string;
  short_name: string | null;
  primary_color?: string | null;
  logo_url: string | null;
}

export const createEmptyTeam = (base: EmptyTeamBaseInput): TeamMetricEntry => ({
  team_id: base.team_id,
  name: base.name,
  short_name: base.short_name,
  primary_color: base.primary_color ?? null,
  logo_url: base.logo_url,
  matches_played: 0,
  wins: 0,
  draws: 0,
  losses: 0,
  points: 0,
  points_per_match: null,
  goals_scored: 0,
  goals_conceded: 0,
  goal_difference: 0,
  total_shots: 0,
  shots_on_target: 0,
  shots_inside_box: 0,
  shots_outside_box: 0,
  xg: 0,
  npxg: 0,
  xg_per_shot: null,
  goals_minus_xg: null,
  conversion_rate_pct: null,
  possession_pct: null,
  passes_completed: 0,
  passes_total: null,
  pass_accuracy_pct: null,
  progressive_passes: 0,
  passes_into_final_third: 0,
  passes_into_box: 0,
  crosses_completed: 0,
  progressive_carries: 0,
  successful_dribbles: 0,
  field_tilt: null,
  field_tilt_pct: null,
  verticality_ratio_pct: null,
  avg_shot_distance: null,
  ppda: null,
  high_recoveries: 0,
  defensive_actions: 0,
  tackles: 0,
  interceptions: 0,
  clearances: 0,
  shots_conceded: 0,
  shots_on_target_conceded: 0,
  shots_conceded_inside_box: 0,
  xga: 0,
  xgd: 0,
  defensive_resistance_ratio: null,
  xg_per_match: null,
  xga_per_match: null,
  shots_per_match: null,
  shots_conceded_per_match: null,
  npxg_per_match: null,
  npxg_xt_pg: null,
  high_recoveries_per_match: null,
  defensive_actions_per_match: null,
  passes_into_box_per_match: null,
  npxg_per_shot: null,
  conversion_ratio: null,
  set_piece_xg: null,
  set_piece_xg_p90: null,
  set_piece_xg_per_match: null,
  progressive_passes_p90: null,
  progressive_passes_per_match: null,
  final_third_passes_p90: null,
  final_third_passes_per_match: null,
  xt_matches_played: null,
  xt_pass_pos: null,
  xt_carry_pos: null,
  xt_total_pos: null,
  xt_total_net: null,
  xt_against_pos: null,
  xt_against_net: null,
  xt_pass_pos_pg: null,
  xt_carry_pos_pg: null,
  xt_total_pos_pg: null,
  xt_total_net_pg: null,
  xt_against_pos_pg: null,
});
