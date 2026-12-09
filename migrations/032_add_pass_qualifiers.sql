-- ============================================================================
-- Migration 032: Add Sofascore pass qualifiers to player_passes
-- Scope: Sub-phase P3 (eventActionType, keypass, isAssist, isLongBall)
-- Strictly additive; existing rows preserve NULL until backfilled.
-- ============================================================================

ALTER TABLE player_passes ADD COLUMN event_action_type TEXT DEFAULT NULL;
ALTER TABLE player_passes ADD COLUMN is_key_pass INTEGER DEFAULT NULL;
ALTER TABLE player_passes ADD COLUMN is_assist INTEGER DEFAULT NULL;
ALTER TABLE player_passes ADD COLUMN is_long_ball INTEGER DEFAULT NULL;

CREATE INDEX IF NOT EXISTS idx_player_passes_player_chances
    ON player_passes (player_id, match_id)
    WHERE is_key_pass = 1 OR is_assist = 1;
