-- Migration 025: Expected Threat (xT) Grid, Match/Season Aggregations, Team Metrics & Percentiles
-- Note: player_passes does not contain a pass receiver identifier (verified via PRAGMA table_info(player_passes));
-- therefore xt_received_pos and xt_received_net are omitted by specification.

-- 1. Surface grid cells for Expected Threat (xT) Markov model (e.g. 12x8 M3a grid)
CREATE TABLE IF NOT EXISTS xt_grid_cells (
    season_id        INTEGER NOT NULL,
    model_version    TEXT    NOT NULL,
    col_idx          INTEGER NOT NULL, -- 0..11, X axis [0, 100], attacking toward 100
    row_idx          INTEGER NOT NULL, -- 0..7,  Y axis [0, 100], right flank 0 to left flank 100
    x_min            REAL    NOT NULL,
    x_max            REAL    NOT NULL,
    y_min            REAL    NOT NULL,
    y_max            REAL    NOT NULL,
    shots_count      INTEGER NOT NULL,
    move_succ_count  INTEGER NOT NULL,
    move_fail_count  INTEGER NOT NULL,
    total_actions    INTEGER NOT NULL,
    shot_prob        REAL    NOT NULL,
    shot_value       REAL    NOT NULL,
    xt_value         REAL    NOT NULL,
    calculated_at    TEXT    NOT NULL,
    PRIMARY KEY (season_id, model_version, col_idx, row_idx)
);

-- 2. Match-level xT per player (no strict FK to players(player_id) because 10 players in player_match_stats are absent from players)
CREATE TABLE IF NOT EXISTS player_match_xt (
    match_id            INTEGER NOT NULL,
    player_id           INTEGER NOT NULL,
    team_id             INTEGER NOT NULL,
    season_id           INTEGER NOT NULL,
    minutes_played      INTEGER NOT NULL,
    xt_pass_pos         REAL    NOT NULL,
    xt_pass_net         REAL    NOT NULL,
    xt_pass_loss_origin REAL    NOT NULL,
    xt_carry_pos        REAL    NOT NULL,
    xt_carry_net        REAL    NOT NULL,
    xt_total_pos        REAL    NOT NULL,
    xt_total_net        REAL    NOT NULL,
    prog_xt_passes      INTEGER NOT NULL,
    prog_xt_carries     INTEGER NOT NULL,
    model_version       TEXT    NOT NULL,
    calculated_at       TEXT    NOT NULL,
    PRIMARY KEY (match_id, player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_match_xt_player_season ON player_match_xt(player_id, season_id);
CREATE INDEX IF NOT EXISTS idx_player_match_xt_match_team    ON player_match_xt(match_id, team_id);

-- 3. Season-level xT per player
CREATE TABLE IF NOT EXISTS player_season_xt (
    player_id           INTEGER NOT NULL,
    season_id           INTEGER NOT NULL,
    team_id             INTEGER,
    minutes_played      INTEGER NOT NULL,
    xt_pass_pos         REAL    NOT NULL,
    xt_pass_net         REAL    NOT NULL,
    xt_pass_loss_origin REAL    NOT NULL,
    xt_carry_pos        REAL    NOT NULL,
    xt_carry_net        REAL    NOT NULL,
    xt_total_pos        REAL    NOT NULL,
    xt_total_net        REAL    NOT NULL,
    xt_total_pos_p90    REAL    NOT NULL,
    xt_pass_pos_p90     REAL    NOT NULL,
    xt_carry_pos_p90    REAL    NOT NULL,
    xt_total_net_p90    REAL    NOT NULL,
    prog_xt_passes      INTEGER NOT NULL,
    prog_xt_carries     INTEGER NOT NULL,
    model_version       TEXT    NOT NULL,
    calculated_at       TEXT    NOT NULL,
    PRIMARY KEY (player_id, season_id)
);

-- 4. Additive xT columns in team_match_metrics
ALTER TABLE team_match_metrics ADD COLUMN xt_pass_pos    REAL DEFAULT 0.0;
ALTER TABLE team_match_metrics ADD COLUMN xt_carry_pos   REAL DEFAULT 0.0;
ALTER TABLE team_match_metrics ADD COLUMN xt_total_pos   REAL DEFAULT 0.0;
ALTER TABLE team_match_metrics ADD COLUMN xt_total_net   REAL DEFAULT 0.0;
ALTER TABLE team_match_metrics ADD COLUMN xt_against_pos REAL DEFAULT 0.0;
ALTER TABLE team_match_metrics ADD COLUMN xt_against_net REAL DEFAULT 0.0;

-- 5. Additive xT percentile columns in player_season_percentiles
ALTER TABLE player_season_percentiles ADD COLUMN xt_total_pos_pct REAL;
ALTER TABLE player_season_percentiles ADD COLUMN xt_pass_pos_pct  REAL;
ALTER TABLE player_season_percentiles ADD COLUMN xt_carry_pos_pct REAL;

-- 6. Additive xT percentile columns in player_season_role_percentiles
ALTER TABLE player_season_role_percentiles ADD COLUMN xt_total_pos_pct REAL;
ALTER TABLE player_season_role_percentiles ADD COLUMN xt_pass_pos_pct  REAL;
ALTER TABLE player_season_role_percentiles ADD COLUMN xt_carry_pos_pct REAL;
