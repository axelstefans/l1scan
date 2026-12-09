import { apiClient } from './apiClient';

export type TournamentFilter = 'all' | 'Apertura' | 'Clausura';

const appendTournament = (url: string, tournament?: TournamentFilter): string => {
  if (!tournament || tournament === 'all') return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}tournament=${encodeURIComponent(tournament)}`;
};

export interface PlayerSearchResult {
  player_id: number;
  name: string;
  position_group: string | null;
  team_name: string | null;
  team_logo_url: string | null;
}

export interface TeamBase {
  team_id: number;
  name: string;
  short_name: string | null;
  logo_url: string | null;
  primary_color?: string | null;
}

export interface TeamNextMatch {
  match_date: string;
  opponent_name: string;
  opponent_logo_url: string | null;
  home_away: string;
  match_id: number;
}

export interface PlayerProfile {
  player_id: number;
  name: string;
  date_of_birth: string | null;
  nationality: string | null;
  position: string | null;
  position_group: string | null;
  shirt_number: number | null;
  height?: number | null;
  preferred_foot?: string | null;
  team: TeamBase | null;
  market_value_eur: number | null;
  market_value_str: string | null;
  role_group?: string | null;
  cohort_role_group?: string | null;
}

export interface PlayerSeasonStats {
  player_id: number;
  appearances: number | null;
  started: number | null;
  minutes_played: number | null;
  goals: number | null;
  goals_pct?: number | null;
  assists: number | null;
  assists_pct?: number | null;
  rating: number | null;
  rating_pct?: number | null;
  yellow_cards: number | null;
  yellow_cards_pct?: number | null;
  red_cards: number | null;
  red_cards_pct?: number | null;
  shots_on_target: number | null;
  shots_on_target_pct?: number | null;
  successful_dribbles: number | null;
  successful_dribbles_percentage?: number | null;
  successful_dribbles_pct?: number | null;
  accurate_passes_percentage: number | null;
  accurate_passes_percentage_pct?: number | null;
  ground_duels_won?: number | null;
  ground_duels_won_percentage: number | null;
  ground_duels_won_percentage_pct?: number | null;
  aerial_duels_won: number | null;
  aerial_duels_won_pct?: number | null;
  key_passes: number | null;
  key_passes_pct?: number | null;
  interceptions: number | null;
  interceptions_pct?: number | null;
  tackles: number | null;
  tackles_pct?: number | null;
  saves: number | null;
  saves_pct?: number | null;
  saved_shots_inside_box?: number | null;
  saved_shots_outside_box?: number | null;
  goals_conceded_inside_box?: number | null;
  goals_conceded_outside_box?: number | null;
  high_claims?: number | null;
  high_claims_pct?: number | null;
  runs_out?: number | null;
  successful_runs_out?: number | null;
  successful_runs_out_pct?: number | null;
  punches?: number | null;
  punches_pct?: number | null;
  accurate_long_balls_percentage?: number | null;
  accurate_long_balls_percentage_pct?: number | null;
  save_pct?: number | null;
  save_pct_pct?: number | null;
  goals_conceded_p90?: number | null;
  goals_conceded_p90_pct?: number | null;
  clean_sheets: number | null;
  clean_sheets_rate?: number | null;
  clean_sheets_pct?: number | null;
  minutes_played_pct?: number | null;
  expected_goals?: number | null;
  expected_goals_pct?: number | null;
  accurate_final_third_passes?: number | null;
  accurate_final_third_passes_pct?: number | null;
  clearances?: number | null;
  clearances_pct?: number | null;
  total_shots?: number | null;
  goal_conversion_percentage?: number | null;
  accurate_crosses?: number | null;
  total_crosses?: number | null;
  accurate_passes?: number | null;
  accurate_long_balls?: number | null;
  big_chances_missed?: number | null;
  big_chances_created?: number | null;
  total_duels_won?: number | null;
  total_duels_won_percentage?: number | null;
  was_fouled?: number | null;
  fouls?: number | null;
  cohort_role_group?: string | null;
  cohort_size?: number | null;
  low_confidence_metrics?: string[];
  xt_pass_pos?: number | null;
  xt_pass_net?: number | null;
  xt_pass_loss_origin?: number | null;
  xt_carry_pos?: number | null;
  xt_carry_net?: number | null;
  xt_total_pos?: number | null;
  xt_total_net?: number | null;
  xt_total_pos_p90?: number | null;
  xt_pass_pos_p90?: number | null;
  xt_carry_pos_p90?: number | null;
  xt_total_net_p90?: number | null;
  prog_xt_passes?: number | null;
  prog_xt_carries?: number | null;
  xt_total_pos_pct?: number | null;
  xt_pass_pos_pct?: number | null;
  xt_carry_pos_pct?: number | null;
}

export interface PlayerMatchStats {
  match_id: number;
  match_date: string;
  opponent_name: string;
  opponent_logo_url: string | null;
  is_home: boolean;
  minutes_played: number | null;
  sofascore_rating: number | null;
  goals: number | null;
  assists: number | null;
  shots_on_target: number | null;
  key_passes?: number | null;
  accurate_passes_pct: number | null;
  result: string | null;
  score: string | null;
  position?: string | null;
  position_source?: string | null;
  round?: number | null;
  tournament_name?: string | null;
}

export interface PlayerRankingEntry {
  rank: number;
  player_id: number;
  name: string;
  team_name: string | null;
  team_logo_url: string | null;
  position_group: string | null;
  position: string | null;
  role_group?: string | null;
  minutes_played: number | null;
  value: number | string;
  accurate_passes_percentage?: number | null;
  date_of_birth?: string | null;
  age?: number | null;
}

export interface HeatmapPoint {
  x: number;
  y: number;
  count: number;
  source?: 'sofascore_heatmap' | 'event_aggregate';
}

export interface PlayerShot {
  shot_id: number;
  match_id: number;
  season_id?: number | null;
  shot_type: string | null;
  situation: string | null;
  body_part: string | null;
  distance_m: number | null;
  angle_rad: number | null;
  x: number | null;
  y: number | null;
  goal_mouth_x?: number | null;
  goal_mouth_y?: number | null;
  goal_mouth_z?: number | null;
  goal_mouth_location?: string | null;
  calculated_xg: number | null;
}

export interface PlayerPass {
  id: number;
  match_id: number;
  player_id: number;
  x_start: number | null;
  y_start: number | null;
  x_end: number | null;
  y_end: number | null;
  is_successful: boolean;
  created_at: string;
  event_action_type?: string | null;
  is_key_pass?: boolean | null;
  is_assist?: boolean | null;
  is_long_ball?: boolean | null;
}

export interface PlayerDefensiveAction {
  id: number;
  match_id: number;
  player_id: number;
  x: number | null;
  y: number | null;
  action_type: string | null;
  end_x: number | null;
  end_y: number | null;
  is_home: boolean | null;
  created_at: string;
}

export interface PlayerDribble {
  id: number;
  match_id: number;
  player_id: number;
  x: number | null;
  y: number | null;
  is_successful: boolean;
  created_at: string;
}

export interface PlayerBallCarry {
  id: number;
  match_id: number;
  player_id: number;
  x_start: number | null;
  y_start: number | null;
  x_end: number | null;
  y_end: number | null;
  is_home: boolean;
  created_at: string;
}

export interface PlayerDefendingStats {
  defensive_actions: PlayerDefensiveAction[];
  dribbles: PlayerDribble[];
  ball_carries: PlayerBallCarry[];
}

export interface SimilarPlayer {
  player_id: number;
  name: string;
  team_name: string | null;
  team_id: number | null;
  position: string | null;
  role_group?: string | null;
  similarity_pct: number;
  minutes_played: number | null;
  shirt_number: number | null;
  date_of_birth?: string | null;
  age?: number | null;
  shared_metrics_count?: number | null;
  effective_cohort?: string | null;
}

export interface PlayerXtZoneCell {
  col_idx: number;
  row_idx: number;
  x_min: number;
  x_max: number;
  y_min: number;
  y_max: number;
  grid_xt_value: number;
  xt_pass_pos: number;
  xt_carry_pos: number;
  xt_total_pos: number;
  xt_total_pos_p90?: number | null;
  xt_total_net: number;
  actions_count: number;
  total_actions?: number;
  shots_count?: number;
}

export interface PlayerXtZonesResponse {
  player_id: number;
  season_id: number;
  model_version: string;
  shrinkage_m?: number;
  minutes_played: number;
  xt_total_pos: number;
  xt_pass_pos: number;
  xt_carry_pos: number;
  xt_total_net: number;
  xt_total_pos_p90: number;
  xt_pass_pos_p90: number;
  xt_carry_pos_p90: number;
  xt_total_net_p90: number;
  xt_pass_loss_origin: number;
  prog_xt_passes: number;
  prog_xt_carries: number;
  cells: PlayerXtZoneCell[];
}

export const playersApi = {
  search: async (query: string): Promise<PlayerSearchResult[]> => {
    const response = await apiClient.get(`/players/search?q=${query}`);
    return response.data;
  },
  getProfile: async (id: number, tournament?: TournamentFilter): Promise<PlayerProfile> => {
    const response = await apiClient.get(appendTournament(`/players/${id}`, tournament));
    return response.data;
  },
  getSeasonStats: async (
    id: number,
    percentileBasis?: 'group' | 'role',
    tournament?: TournamentFilter
  ): Promise<PlayerSeasonStats> => {
    const base = percentileBasis
      ? `/players/${id}/season-stats?percentile_basis=${percentileBasis}`
      : `/players/${id}/season-stats`;
    const response = await apiClient.get(appendTournament(base, tournament));
    return response.data;
  },
  getMatchStats: async (id: number, tournament?: TournamentFilter): Promise<PlayerMatchStats[]> => {
    const response = await apiClient.get(appendTournament(`/players/${id}/match-stats`, tournament));
    return response.data;
  },
  getHeatmap: async (id: number, tournament?: TournamentFilter): Promise<HeatmapPoint[]> => {
    const response = await apiClient.get(appendTournament(`/players/${id}/heatmap`, tournament));
    return response.data;
  },
  getShotmap: async (id: number, tournament?: TournamentFilter): Promise<PlayerShot[]> => {
    const response = await apiClient.get(appendTournament(`/players/${id}/shotmap`, tournament));
    return response.data;
  },
  getPasses: async (
    id: number,
    matchId?: number,
    tournament?: TournamentFilter
  ): Promise<PlayerPass[]> => {
    const base = matchId ? `/players/${id}/passes?match_id=${matchId}` : `/players/${id}/passes`;
    const response = await apiClient.get(appendTournament(base, tournament));
    return response.data;
  },
  getDefending: async (
    id: number,
    tournament?: TournamentFilter
  ): Promise<PlayerDefendingStats> => {
    const response = await apiClient.get(appendTournament(`/players/${id}/defending`, tournament));
    return response.data;
  },
  getSimilarPlayers: async (
    id: number,
    limit: number = 10,
    sameRole?: boolean,
    percentileBasis?: 'group' | 'role',
    tournament?: TournamentFilter
  ): Promise<SimilarPlayer[]> => {
    let url = `/players/${id}/similar?limit=${limit}`;
    if (sameRole !== undefined) {
      url += `&same_role=${sameRole}`;
    }
    if (percentileBasis) {
      url += `&percentile_basis=${percentileBasis}`;
    }
    const response = await apiClient.get(appendTournament(url, tournament));
    return response.data;
  },
  getXtZones: async (
    playerId: number,
    matchId?: number,
    tournament?: TournamentFilter
  ): Promise<PlayerXtZonesResponse> => {
    const base = matchId
      ? `/players/${playerId}/xt-zones?match_id=${matchId}`
      : `/players/${playerId}/xt-zones`;
    const response = await apiClient.get(appendTournament(base, tournament));
    return response.data;
  },
};

export const rankingsApi = {
  getTopPlayers: async (
    stat: string,
    limit: number = 100,
    positionGroup?: string,
    minMinutes?: number,
    roleGroup?: string,
    tournament?: TournamentFilter,
    excludeGoalkeepers?: boolean
  ): Promise<PlayerRankingEntry[]> => {
    let url = `/rankings/players?stat=${stat}&limit=${limit}`;
    if (positionGroup) url += `&position_group=${encodeURIComponent(positionGroup)}`;
    if (minMinutes !== undefined) url += `&min_minutes=${minMinutes}`;
    if (roleGroup) url += `&role_group=${encodeURIComponent(roleGroup)}`;
    if (excludeGoalkeepers) url += `&exclude_goalkeepers=true`;
    const response = await apiClient.get(appendTournament(url, tournament));
    return response.data;
  },
};
