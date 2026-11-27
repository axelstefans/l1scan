-- Migration 029: Additive match-level statistics & tournament-level tables (Apertura / Clausura)
-- Strictly additive: does NOT modify player_season_stats, player_season_percentiles,
-- player_season_role_percentiles, or player_season_xt.
-- All newly added columns on player_match_stats use DEFAULT NULL (NULL = missing/no data, never 0).

-- =============================================================================
-- 1. Goalkeeper columns on player_match_stats (12 columns)
-- =============================================================================
ALTER TABLE player_match_stats ADD COLUMN high_claims INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN runs_out INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN successful_runs_out INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN punches INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN saved_shots_inside_box INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN saved_shots_outside_box INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN goals_conceded_inside_box INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN goals_conceded_outside_box INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN error_lead_to_shot INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN error_lead_to_goal INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN accurate_long_balls INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN total_long_balls INTEGER DEFAULT NULL;

-- =============================================================================
-- 2. Outfield columns on player_match_stats (17 columns)
-- =============================================================================
ALTER TABLE player_match_stats ADD COLUMN total_passes INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN accurate_crosses INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN total_crosses INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN aerial_duels_lost INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN ground_duels_lost INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN total_duels_won INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN total_duels_lost INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN big_chances_missed INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN dribbled_past INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN dispossessed INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN possession_lost INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN blocked_shots INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN hit_woodwork INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN offsides INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN pass_to_assist INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN total_dribbles INTEGER DEFAULT NULL;
ALTER TABLE player_match_stats ADD COLUMN accurate_final_third_passes INTEGER DEFAULT NULL;

-- =============================================================================
-- 3. Parallel tournament-level tables (Apertura / Clausura)
-- =============================================================================
CREATE TABLE IF NOT EXISTS player_tournament_stats (
    player_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    tournament TEXT NOT NULL CHECK (tournament IN ('Apertura', 'Clausura')),
    team_id INTEGER DEFAULT NULL,
    appearances INTEGER DEFAULT NULL,
    started INTEGER DEFAULT NULL,
    minutes_played INTEGER DEFAULT NULL,
    goals INTEGER DEFAULT NULL,
    assists INTEGER DEFAULT NULL,
    yellow_cards INTEGER DEFAULT NULL,
    red_cards INTEGER DEFAULT NULL,
    rating REAL DEFAULT NULL,
    total_shots INTEGER DEFAULT NULL,
    shots_on_target INTEGER DEFAULT NULL,
    blocked_shots INTEGER DEFAULT NULL,
    big_chances_missed INTEGER DEFAULT NULL,
    hit_woodwork INTEGER DEFAULT NULL,
    expected_goals REAL DEFAULT NULL,
    goal_conversion_percentage REAL DEFAULT NULL,
    offsides INTEGER DEFAULT NULL,
    accurate_passes INTEGER DEFAULT NULL,
    accurate_passes_percentage REAL DEFAULT NULL,
    key_passes INTEGER DEFAULT NULL,
    accurate_long_balls INTEGER DEFAULT NULL,
    accurate_long_balls_percentage REAL DEFAULT NULL,
    accurate_crosses INTEGER DEFAULT NULL,
    accurate_crosses_percentage REAL DEFAULT NULL,
    total_crosses INTEGER DEFAULT NULL,
    accurate_final_third_passes INTEGER DEFAULT NULL,
    big_chances_created INTEGER DEFAULT NULL,
    pass_to_assist INTEGER DEFAULT NULL,
    successful_dribbles INTEGER DEFAULT NULL,
    successful_dribbles_percentage REAL DEFAULT NULL,
    ground_duels_won INTEGER DEFAULT NULL,
    ground_duels_won_percentage REAL DEFAULT NULL,
    aerial_duels_won INTEGER DEFAULT NULL,
    aerial_duels_won_percentage REAL DEFAULT NULL,
    total_duels_won INTEGER DEFAULT NULL,
    total_duels_won_percentage REAL DEFAULT NULL,
    tackles INTEGER DEFAULT NULL,
    interceptions INTEGER DEFAULT NULL,
    clearances INTEGER DEFAULT NULL,
    dribbled_past INTEGER DEFAULT NULL,
    error_lead_to_goal INTEGER DEFAULT NULL,
    error_lead_to_shot INTEGER DEFAULT NULL,
    fouls INTEGER DEFAULT NULL,
    was_fouled INTEGER DEFAULT NULL,
    dispossessed INTEGER DEFAULT NULL,
    possession_lost INTEGER DEFAULT NULL,
    saves INTEGER DEFAULT NULL,
    clean_sheets INTEGER DEFAULT NULL,
    saved_shots_inside_box INTEGER DEFAULT NULL,
    saved_shots_outside_box INTEGER DEFAULT NULL,
    goals_conceded_inside_box INTEGER DEFAULT NULL,
    goals_conceded_outside_box INTEGER DEFAULT NULL,
    high_claims INTEGER DEFAULT NULL,
    successful_runs_out INTEGER DEFAULT NULL,
    punches INTEGER DEFAULT NULL,
    runs_out INTEGER DEFAULT NULL,
    calculated_at TEXT NOT NULL,
    PRIMARY KEY (player_id, season_id, tournament),
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_tournament_stats_lookup
    ON player_tournament_stats (season_id, tournament, team_id);

CREATE TABLE IF NOT EXISTS player_tournament_percentiles (
    player_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    tournament TEXT NOT NULL CHECK (tournament IN ('Apertura', 'Clausura')),
    goals_pct REAL DEFAULT NULL,
    assists_pct REAL DEFAULT NULL,
    key_passes_pct REAL DEFAULT NULL,
    successful_dribbles_pct REAL DEFAULT NULL,
    tackles_pct REAL DEFAULT NULL,
    interceptions_pct REAL DEFAULT NULL,
    rating_pct REAL DEFAULT NULL,
    minutes_played_pct REAL DEFAULT NULL,
    accurate_passes_percentage_pct REAL DEFAULT NULL,
    ground_duels_won_percentage_pct REAL DEFAULT NULL,
    saves_pct REAL DEFAULT NULL,
    clean_sheets_pct REAL DEFAULT NULL,
    expected_goals_pct REAL DEFAULT NULL,
    accurate_final_third_passes_pct REAL DEFAULT NULL,
    clearances_pct REAL DEFAULT NULL,
    shots_on_target_pct REAL DEFAULT NULL,
    aerial_duels_won_pct REAL DEFAULT NULL,
    xt_total_pos_pct REAL DEFAULT NULL,
    xt_pass_pos_pct REAL DEFAULT NULL,
    xt_carry_pos_pct REAL DEFAULT NULL,
    save_pct_pct REAL DEFAULT NULL,
    goals_conceded_p90_pct REAL DEFAULT NULL,
    high_claims_pct REAL DEFAULT NULL,
    successful_runs_out_pct REAL DEFAULT NULL,
    punches_pct REAL DEFAULT NULL,
    accurate_long_balls_percentage_pct REAL DEFAULT NULL,
    PRIMARY KEY (player_id, season_id, tournament),
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_tournament_percentiles_lookup
    ON player_tournament_percentiles (season_id, tournament);

CREATE TABLE IF NOT EXISTS player_tournament_role_percentiles (
    player_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    tournament TEXT NOT NULL CHECK (tournament IN ('Apertura', 'Clausura')),
    role_group TEXT DEFAULT NULL,
    cohort_size INTEGER DEFAULT NULL,
    goals_pct REAL DEFAULT NULL,
    assists_pct REAL DEFAULT NULL,
    key_passes_pct REAL DEFAULT NULL,
    successful_dribbles_pct REAL DEFAULT NULL,
    tackles_pct REAL DEFAULT NULL,
    interceptions_pct REAL DEFAULT NULL,
    rating_pct REAL DEFAULT NULL,
    minutes_played_pct REAL DEFAULT NULL,
    accurate_passes_percentage_pct REAL DEFAULT NULL,
    ground_duels_won_percentage_pct REAL DEFAULT NULL,
    saves_pct REAL DEFAULT NULL,
    clean_sheets_pct REAL DEFAULT NULL,
    expected_goals_pct REAL DEFAULT NULL,
    accurate_final_third_passes_pct REAL DEFAULT NULL,
    clearances_pct REAL DEFAULT NULL,
    shots_on_target_pct REAL DEFAULT NULL,
    aerial_duels_won_pct REAL DEFAULT NULL,
    xt_total_pos_pct REAL DEFAULT NULL,
    xt_pass_pos_pct REAL DEFAULT NULL,
    xt_carry_pos_pct REAL DEFAULT NULL,
    save_pct_pct REAL DEFAULT NULL,
    goals_conceded_p90_pct REAL DEFAULT NULL,
    high_claims_pct REAL DEFAULT NULL,
    successful_runs_out_pct REAL DEFAULT NULL,
    punches_pct REAL DEFAULT NULL,
    accurate_long_balls_percentage_pct REAL DEFAULT NULL,
    PRIMARY KEY (player_id, season_id, tournament),
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_tournament_role_percentiles_lookup
    ON player_tournament_role_percentiles (season_id, tournament, role_group);

CREATE TABLE IF NOT EXISTS player_tournament_xt (
    player_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    tournament TEXT NOT NULL CHECK (tournament IN ('Apertura', 'Clausura')),
    team_id INTEGER DEFAULT NULL,
    minutes_played INTEGER NOT NULL,
    xt_pass_pos REAL NOT NULL,
    xt_pass_net REAL NOT NULL,
    xt_pass_loss_origin REAL NOT NULL,
    xt_carry_pos REAL NOT NULL,
    xt_carry_net REAL NOT NULL,
    xt_total_pos REAL NOT NULL,
    xt_total_net REAL NOT NULL,
    xt_total_pos_p90 REAL NOT NULL,
    xt_pass_pos_p90 REAL NOT NULL,
    xt_carry_pos_p90 REAL NOT NULL,
    xt_total_net_p90 REAL NOT NULL,
    prog_xt_passes INTEGER NOT NULL,
    prog_xt_carries INTEGER NOT NULL,
    model_version TEXT NOT NULL,
    calculated_at TEXT NOT NULL,
    PRIMARY KEY (player_id, season_id, tournament),
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_tournament_xt_lookup
    ON player_tournament_xt (season_id, tournament, team_id);
