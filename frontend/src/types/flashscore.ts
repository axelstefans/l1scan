export interface FlashscorePeriodStats {
  avg_xg: number | null;
  avg_xg_conceded: number | null;
  avg_shots_total: number | null;
  avg_shots_on_target: number | null;
  avg_corner_kicks?: number | null;
  avg_xgot: number | null;
  avg_possession: number | null;
  avg_passes_completed: number | null;
  avg_passes_final_third_completed: number | null;
  avg_touches_in_box: number | null;
  xgot_faced: number | null;
  goals_conceded: number | null;
  goals_prevented: number | null;
  avg_crosses_total?: number | null;
  avg_crosses_completed?: number | null;
  cross_accuracy_pct?: number | null;
  total_headed_goals?: number | null;
  total_big_chances?: number | null;
  total_big_chances_scored?: number | null;
  total_big_chances_missed?: number | null;
  big_chances_conversion_pct?: number | null;
}

export interface FlashscoreGoalkeeperEfficiency {
  xgot_faced: number | null;
  goals_conceded: number | null;
  goals_prevented: number | null;
  prevented_per_match: number | null;
  gk_matches_analyzed?: number;
}

export interface TeamFlashscoreSummaryResponse {
  team_id: number;
  team_name: string;
  tournament?: string;
  venue?: string;
  context_filter?: string;
  matches_analyzed: number;
  periods: {
    '1T': FlashscorePeriodStats | null;
    '2T': FlashscorePeriodStats | null;
    'ALL': FlashscorePeriodStats | null;
  };
  goalkeeper_efficiency: FlashscoreGoalkeeperEfficiency;
}
