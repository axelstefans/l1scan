-- Migration 028: Add Goalkeeper-specific percentile columns to player_season_percentiles
-- and player_season_role_percentiles (nullable REAL; NULL for outfield players).

ALTER TABLE player_season_percentiles ADD COLUMN save_pct_pct REAL DEFAULT NULL;
ALTER TABLE player_season_percentiles ADD COLUMN goals_conceded_p90_pct REAL DEFAULT NULL;
ALTER TABLE player_season_percentiles ADD COLUMN high_claims_pct REAL DEFAULT NULL;
ALTER TABLE player_season_percentiles ADD COLUMN successful_runs_out_pct REAL DEFAULT NULL;
ALTER TABLE player_season_percentiles ADD COLUMN punches_pct REAL DEFAULT NULL;
ALTER TABLE player_season_percentiles ADD COLUMN accurate_long_balls_percentage_pct REAL DEFAULT NULL;

ALTER TABLE player_season_role_percentiles ADD COLUMN save_pct_pct REAL DEFAULT NULL;
ALTER TABLE player_season_role_percentiles ADD COLUMN goals_conceded_p90_pct REAL DEFAULT NULL;
ALTER TABLE player_season_role_percentiles ADD COLUMN high_claims_pct REAL DEFAULT NULL;
ALTER TABLE player_season_role_percentiles ADD COLUMN successful_runs_out_pct REAL DEFAULT NULL;
ALTER TABLE player_season_role_percentiles ADD COLUMN punches_pct REAL DEFAULT NULL;
ALTER TABLE player_season_role_percentiles ADD COLUMN accurate_long_balls_percentage_pct REAL DEFAULT NULL;
