from pydantic import BaseModel
from typing import Optional, List, Literal

HeatmapSource = Literal["sofascore_heatmap", "event_aggregate"]

class TeamBase(BaseModel):
    team_id: int
    name: str
    short_name: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: Optional[str] = None

class PlayerProfile(BaseModel):
    player_id: int
    name: str
    date_of_birth: Optional[str] = None
    nationality: Optional[str] = None
    position: Optional[str] = None
    position_group: Optional[str] = None
    role_group: Optional[str] = None
    cohort_role_group: Optional[str] = None
    shirt_number: Optional[int] = None
    height: Optional[int] = None
    preferred_foot: Optional[str] = None
    team: Optional[TeamBase] = None
    market_value_eur: Optional[int] = None
    market_value_str: Optional[str] = None

class PlayerSearchResult(BaseModel):
    player_id: int
    name: str
    position_group: Optional[str] = None
    team_name: Optional[str] = None
    team_logo_url: Optional[str] = None

class PlayerSeasonStats(BaseModel):
    player_id: int
    appearances: Optional[int] = None
    started: Optional[int] = None
    minutes_played: Optional[int] = None
    goals: Optional[int] = None
    assists: Optional[int] = None
    rating: Optional[float] = None
    yellow_cards: Optional[int] = None
    red_cards: Optional[int] = None
    shots_on_target: Optional[int] = None
    successful_dribbles: Optional[int] = None
    accurate_passes_percentage: Optional[float] = None
    ground_duels_won: Optional[int] = None
    ground_duels_won_percentage: Optional[float] = None
    aerial_duels_won: Optional[int] = None
    key_passes: Optional[int] = None
    interceptions: Optional[int] = None
    tackles: Optional[int] = None
    clearances: Optional[int] = None
    total_shots: Optional[int] = None
    goal_conversion_percentage: Optional[float] = None
    accurate_crosses: Optional[int] = None
    total_crosses: Optional[int] = None
    saves: Optional[int] = None
    clean_sheets: Optional[int] = None
    saved_shots_inside_box: Optional[int] = None
    saved_shots_outside_box: Optional[int] = None
    goals_conceded_inside_box: Optional[int] = None
    goals_conceded_outside_box: Optional[int] = None
    high_claims: Optional[int] = None
    runs_out: Optional[int] = None
    successful_runs_out: Optional[int] = None
    punches: Optional[int] = None
    accurate_long_balls_percentage: Optional[float] = None
    save_pct: Optional[float] = None
    goals_conceded_p90: Optional[float] = None
    clean_sheets_rate: Optional[float] = None
    
    big_chances_missed: Optional[int] = None
    accurate_final_third_passes: Optional[int] = None
    accurate_long_balls: Optional[int] = None
    successful_dribbles_percentage: Optional[float] = None
    total_duels_won: Optional[int] = None
    total_duels_won_percentage: Optional[float] = None
    big_chances_created: Optional[int] = None
    was_fouled: Optional[int] = None
    fouls: Optional[int] = None
    expected_goals: Optional[float] = None
    
    goals_pct: Optional[float] = None
    assists_pct: Optional[float] = None
    rating_pct: Optional[float] = None
    yellow_cards_pct: Optional[float] = None
    red_cards_pct: Optional[float] = None
    shots_on_target_pct: Optional[float] = None
    successful_dribbles_pct: Optional[float] = None
    accurate_passes_percentage_pct: Optional[float] = None
    ground_duels_won_percentage_pct: Optional[float] = None
    aerial_duels_won_pct: Optional[float] = None
    key_passes_pct: Optional[float] = None
    interceptions_pct: Optional[float] = None
    tackles_pct: Optional[float] = None
    saves_pct: Optional[float] = None
    clean_sheets_pct: Optional[float] = None
    save_pct_pct: Optional[float] = None
    goals_conceded_p90_pct: Optional[float] = None
    high_claims_pct: Optional[float] = None
    successful_runs_out_pct: Optional[float] = None
    punches_pct: Optional[float] = None
    accurate_long_balls_percentage_pct: Optional[float] = None
    minutes_played_pct: Optional[float] = None
    expected_goals_pct: Optional[float] = None
    accurate_final_third_passes_pct: Optional[float] = None
    clearances_pct: Optional[float] = None
    
    cohort_role_group: Optional[str] = None
    cohort_size: Optional[int] = None
    low_confidence_metrics: List[str] = []

    xt_pass_pos: Optional[float] = None
    xt_pass_net: Optional[float] = None
    xt_pass_loss_origin: Optional[float] = None
    xt_carry_pos: Optional[float] = None
    xt_carry_net: Optional[float] = None
    xt_total_pos: Optional[float] = None
    xt_total_net: Optional[float] = None
    xt_total_pos_p90: Optional[float] = None
    xt_pass_pos_p90: Optional[float] = None
    xt_carry_pos_p90: Optional[float] = None
    xt_total_net_p90: Optional[float] = None
    prog_xt_passes: Optional[int] = None
    prog_xt_carries: Optional[int] = None
    xt_total_pos_pct: Optional[float] = None
    xt_pass_pos_pct: Optional[float] = None
    xt_carry_pos_pct: Optional[float] = None


class PlayerXtZoneCell(BaseModel):
    col_idx: int
    row_idx: int
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    grid_xt_value: float
    xt_pass_pos: float
    xt_carry_pos: float
    xt_total_pos: float
    xt_total_pos_p90: Optional[float] = None
    xt_total_net: float
    actions_count: int
    total_actions: int = 0
    shots_count: int = 0


class PlayerXtZonesResponse(BaseModel):
    player_id: int
    season_id: int
    model_version: str
    shrinkage_m: float = 10.0
    minutes_played: int
    xt_total_pos: float
    xt_pass_pos: float
    xt_carry_pos: float
    xt_total_net: float
    xt_total_pos_p90: float
    xt_pass_pos_p90: float
    xt_carry_pos_p90: float
    xt_total_net_p90: float
    xt_pass_loss_origin: float
    prog_xt_passes: int
    prog_xt_carries: int
    cells: List[PlayerXtZoneCell]

class PlayerMatchStats(BaseModel):
    match_id: int
    match_date: str
    opponent_name: str
    opponent_logo_url: Optional[str] = None  # Team logo for opponent
    is_home: bool
    minutes_played: Optional[int] = None
    sofascore_rating: Optional[float] = None
    goals: Optional[int] = None
    assists: Optional[int] = None
    shots_on_target: Optional[int] = None
    key_passes: Optional[int] = None
    accurate_passes_pct: Optional[float] = None
    result: Optional[str] = None   # W / D / L
    score: Optional[str] = None    # e.g. "2-1" from player team's perspective
    round: Optional[int] = None    # League round number
    position: Optional[str] = None # Tactical position played
    position_source: Optional[str] = None # Provenance: starting_xi | sub_incident | spatial_inferred | fallback
    tournament_name: Optional[str] = None # Apertura/Clausura derived from date

class PlayerHeatmapPoint(BaseModel):
    x: int
    y: int
    count: int
    source: HeatmapSource


class PlayerPass(BaseModel):
    id: int
    match_id: int
    player_id: int
    x_start: Optional[float] = None
    y_start: Optional[float] = None
    x_end: Optional[float] = None
    y_end: Optional[float] = None
    is_successful: bool
    created_at: str
    event_action_type: Optional[str] = None
    is_key_pass: Optional[bool] = None
    is_assist: Optional[bool] = None
    is_long_ball: Optional[bool] = None


class PlayerShot(BaseModel):
    shot_id: int
    match_id: int
    season_id: Optional[int] = None
    shot_type: Optional[str] = None
    situation: Optional[str] = None
    body_part: Optional[str] = None
    distance_m: Optional[float] = None
    angle_rad: Optional[float] = None
    x: Optional[float] = None
    y: Optional[float] = None
    goal_mouth_x: Optional[float] = None
    goal_mouth_y: Optional[float] = None
    goal_mouth_z: Optional[float] = None
    goal_mouth_location: Optional[str] = None
    calculated_xg: Optional[float] = None

class SimilarPlayer(BaseModel):
    player_id: int
    name: str
    team_name: Optional[str] = None
    team_id: Optional[int] = None
    position: Optional[str] = None
    role_group: Optional[str] = None
    similarity_pct: float
    minutes_played: Optional[int] = None
    shirt_number: Optional[int] = None
    date_of_birth: Optional[str] = None
    age: Optional[int] = None
    shared_metrics_count: Optional[int] = None
    effective_cohort: Optional[str] = None
