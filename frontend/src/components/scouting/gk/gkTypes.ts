export interface GoalkeeperMeta {
  player_id: number;
  player_name: string;
  team_id: number | null;
  team_name: string;
  season_id: number;
  minutes_played: number;
  appearances: number;
  qualified_gk_count: number;
}

export interface GoalkeeperPillars {
  shot_stopping: {
    score: number | null;
    save_pct: number | null;
    goals_conceded_p90: number | null;
    clean_sheets_pct: number | null;
  };
  command_aerial: {
    score: number | null;
    high_claims_p90: number | null;
    punches_p90: number | null;
  };
  distribution: {
    score: number | null;
    pass_accuracy_pct: number | null;
    long_balls_pct: number | null;
    xt_pass_p90: number | null;
  };
  sweeping: {
    score: number | null;
    runs_out_p90: number | null;
    sweeper_actions_p90: number | null;
  };
}

export interface GoalkeeperBoxBreakdown {
  saves_inside_box: number | null;
  saves_outside_box: number | null;
  goals_conceded_inside_box: number | null;
  goals_conceded_outside_box: number | null;
  save_pct_inside_box: number | null;
  save_pct_outside_box: number | null;
  errors_lead_to_shot: number | null;
  errors_lead_to_goal: number | null;
}

export interface GoalkeeperClubMinuteEntry {
  player_id: number;
  player_name: string;
  minutes_played: number;
  appearances: number;
  starts: number;
  share_pct: number;
  is_target: boolean;
}

export interface GoalkeeperClubMinutes {
  team_id: number | null;
  team_name: string;
  team_total_gk_minutes: number;
  goalkeepers: GoalkeeperClubMinuteEntry[];
}

export interface GoalkeeperShotsFacedSummary {
  total_sot: number;
  saved: number;
  goals_conceded: number;
  save_pct: number | null;
  xg_faced: number;
  goals_vs_xg: number;
  xgot_faced: number | null;
  goals_prevented: number | null;
  xgot_faced_p90?: number | null;
  goals_prevented_p90?: number | null;
  xgot_minutes?: number;
}

export interface GoalkeeperGoalMouthZone {
  zone: 'high-left' | 'high-centre' | 'high-right' | 'low-left' | 'low-centre' | 'low-right';
  shots: number;
  saved: number;
  goals: number;
  save_pct: number | null;
}

export interface GoalkeeperShotFaced {
  match_id: number;
  coord_x: number | null;
  coord_y: number | null;
  goal_mouth_y: number | null;
  goal_mouth_z: number | null;
  goal_mouth_location: string | null;
  xg: number;
  is_goal: boolean;
  situation: string | null;
  body_part: string | null;
}

export interface GoalkeeperShotsFaced {
  summary: GoalkeeperShotsFacedSummary;
  goal_mouth_zones: GoalkeeperGoalMouthZone[];
  shots: GoalkeeperShotFaced[];
}

export interface GoalkeeperExitsAerial {
  runs_out: number | null;
  successful_runs_out: number | null;
  runs_out_success_pct: number | null;
  runs_out_p90: number | null;
  runs_out_pct: number | null;
  high_claims: number | null;
  high_claims_p90: number | null;
  high_claims_pct: number | null;
  punches: number | null;
  punches_p90: number | null;
  punches_pct: number | null;
}

export interface GoalkeeperSweeperSummary {
  total_raw: number;
  total_filtered: number;
  in_6yd: number;
  in_box_control: number;
  outside_box_sweeper: number;
  avg_action_x: number;
  avg_action_m: number;
  sweeper_p90: number | null;
  clearances: number;
  tackles: number;
  recoveries_out_6yd: number;
}

export interface GoalkeeperSweeperEvent {
  x: number;
  y: number;
  action_type: string | null;
  is_outside_box: boolean;
}

export interface GoalkeeperSweeperActions {
  summary: GoalkeeperSweeperSummary;
  events: GoalkeeperSweeperEvent[];
}

export interface GoalkeeperCohortEntry {
  player_id: number;
  player_name: string;
  team_name: string;
  minutes_played: number;
  is_target: boolean;
  saves_p90: number | null;
  save_pct: number | null;
  goals_conceded_p90: number | null;
  clean_sheets_pct: number | null;
  high_claims_p90: number | null;
  punches_p90: number | null;
  runs_out_p90: number | null;
  long_balls_pct: number | null;
  pass_accuracy_pct: number | null;
  xt_pass_p90: number | null;
  sweeper_actions_p90: number | null;
  goals_vs_xg_p90: number | null;
  xgot_faced_p90?: number | null;
  goals_prevented_p90?: number | null;
}

export interface GoalkeeperProfile {
  meta: GoalkeeperMeta;
  pillars: GoalkeeperPillars;
  box_breakdown: GoalkeeperBoxBreakdown;
  club_minutes: GoalkeeperClubMinutes;
  shots_faced: GoalkeeperShotsFaced;
  exits_aerial: GoalkeeperExitsAerial;
  sweeper_actions: GoalkeeperSweeperActions;
  gk_cohort: GoalkeeperCohortEntry[];
}
