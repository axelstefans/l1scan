-- ============================================================================
-- Migration 030: Database Hygiene, Spatial Deduplication, and Composite Indexes
-- Scope: Sub-phase S1A (AUDITORIA_BD.md: DB-04, DB-09, DB-10, DB-13)
-- Strictly additive & idempotent; historical migrations 001-029 untouched.
-- ============================================================================

-- ============================================================================
-- 1. [DB-04] Deduplicacion espacial (conservando MIN(id)) y blindaje UNIQUE
-- ============================================================================

-- 1a. player_ball_carries: (match_id, player_id, x_start, y_start, x_end, y_end)
DELETE FROM player_ball_carries
WHERE id NOT IN (
    SELECT MIN(id)
    FROM player_ball_carries
    GROUP BY match_id, player_id, x_start, y_start, x_end, y_end
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_player_ball_carries
    ON player_ball_carries (match_id, player_id, x_start, y_start, x_end, y_end);

-- 1b. player_defensive_actions: indice UNIQUE por expresion con COALESCE
--     en las 3 columnas nulables (action_type, end_x, end_y) porque SQLite
--     trata NULL != NULL en indices UNIQUE planos.
DELETE FROM player_defensive_actions
WHERE id NOT IN (
    SELECT MIN(id)
    FROM player_defensive_actions
    GROUP BY
        match_id,
        player_id,
        COALESCE(action_type, ''),
        x,
        y,
        COALESCE(end_x, -9999.0),
        COALESCE(end_y, -9999.0)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_player_defensive_actions
    ON player_defensive_actions (
        match_id,
        player_id,
        COALESCE(action_type, ''),
        x,
        y,
        COALESCE(end_x, -9999.0),
        COALESCE(end_y, -9999.0)
    );

-- 1c. player_dribbles: (match_id, player_id, x, y, is_successful)
DELETE FROM player_dribbles
WHERE id NOT IN (
    SELECT MIN(id)
    FROM player_dribbles
    GROUP BY match_id, player_id, x, y, is_successful
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_player_dribbles
    ON player_dribbles (match_id, player_id, x, y, is_successful);

-- ============================================================================
-- 2. [DB-09] Retiro de 9 indices redundantes o muertos
-- ============================================================================
DROP INDEX IF EXISTS idx_unique_player_pass;
DROP INDEX IF EXISTS idx_player_passes_match;
DROP INDEX IF EXISTS idx_player_ball_carries_player;
DROP INDEX IF EXISTS idx_pms_match;
DROP INDEX IF EXISTS idx_pms_player;
DROP INDEX IF EXISTS idx_mps_match;
DROP INDEX IF EXISTS idx_fmts_event_id;
DROP INDEX IF EXISTS idx_player_heatmap_lookup;
DROP INDEX IF EXISTS idx_teams_flashscore_id;

-- ============================================================================
-- 3. [DB-10] Creacion de 7 indices compuestos de alto retorno
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_matches_season_status
    ON matches (season_id, status, match_date);

CREATE INDEX IF NOT EXISTS idx_matches_season_referee
    ON matches (season_id, referee_id, status);

CREATE INDEX IF NOT EXISTS idx_tmm_season_tourn_match
    ON team_match_metrics (season_id, tournament, match_id);

CREATE INDEX IF NOT EXISTS idx_pda_match_player
    ON player_defensive_actions (match_id, player_id);

CREATE INDEX IF NOT EXISTS idx_pbc_match_player
    ON player_ball_carries (match_id, player_id);

CREATE INDEX IF NOT EXISTS idx_pdrib_match_player
    ON player_dribbles (match_id, player_id);

CREATE INDEX IF NOT EXISTS idx_player_shots_season_match
    ON player_shots (season_id, match_id, situation);

-- ============================================================================
-- 4. [DB-13] Deprecacion de 4 objetos muertos (player_market_values intacta)
-- ============================================================================
DROP TABLE IF EXISTS player_heatmap;
DROP TABLE IF EXISTS transfer_history;
DROP VIEW IF EXISTS vw_team_metrics;
DROP VIEW IF EXISTS vw_fuerza_ataque_xg90;
