-- ============================================================================
-- Migration 026: Reparación de sub_incident, desbloqueo de position_role_map
-- y separación táctico-espacial Attacking Mid vs Winger (R1_50, huella global)
-- ============================================================================

-- 1. Eliminar vista dependiente antes de reparar datos y reconstruir tabla
DROP VIEW IF EXISTS player_role_groups;

-- 2. Reparación determinista de suplentes degradados a 'fallback' vía match_substitution_incidents
--    Se ejecuta 3 veces para resolver hasta cadenas de 2 niveles (esperado: 902 + 5 + 0 = 907 filas).
UPDATE player_match_stats
SET position = pout.position,
    position_source = 'sub_incident',
    replaced_player_id = msi.player_out_id
FROM match_substitution_incidents msi
JOIN player_match_stats pout
  ON pout.match_id = msi.match_id
 AND pout.team_id = msi.team_id
 AND pout.player_id = msi.player_out_id
WHERE player_match_stats.was_substitute = 1
  AND player_match_stats.position_source = 'fallback'
  AND msi.match_id = player_match_stats.match_id
  AND msi.team_id = player_match_stats.team_id
  AND msi.player_in_id = player_match_stats.player_id
  AND pout.position IS NOT NULL
  AND pout.position NOT IN ('G', 'D', 'M', 'F', 'Unknown');

UPDATE player_match_stats
SET position = pout.position,
    position_source = 'sub_incident',
    replaced_player_id = msi.player_out_id
FROM match_substitution_incidents msi
JOIN player_match_stats pout
  ON pout.match_id = msi.match_id
 AND pout.team_id = msi.team_id
 AND pout.player_id = msi.player_out_id
WHERE player_match_stats.was_substitute = 1
  AND player_match_stats.position_source = 'fallback'
  AND msi.match_id = player_match_stats.match_id
  AND msi.team_id = player_match_stats.team_id
  AND msi.player_in_id = player_match_stats.player_id
  AND pout.position IS NOT NULL
  AND pout.position NOT IN ('G', 'D', 'M', 'F', 'Unknown');

UPDATE player_match_stats
SET position = pout.position,
    position_source = 'sub_incident',
    replaced_player_id = msi.player_out_id
FROM match_substitution_incidents msi
JOIN player_match_stats pout
  ON pout.match_id = msi.match_id
 AND pout.team_id = msi.team_id
 AND pout.player_id = msi.player_out_id
WHERE player_match_stats.was_substitute = 1
  AND player_match_stats.position_source = 'fallback'
  AND msi.match_id = player_match_stats.match_id
  AND msi.team_id = player_match_stats.team_id
  AND msi.player_in_id = player_match_stats.player_id
  AND pout.position IS NOT NULL
  AND pout.position NOT IN ('G', 'D', 'M', 'F', 'Unknown');

-- 3. Reconstruir position_role_map con PRIMARY KEY (code) sin position_group
DROP TABLE IF EXISTS position_role_map;

CREATE TABLE position_role_map (
    code TEXT PRIMARY KEY,
    role_group TEXT NOT NULL
);

INSERT INTO position_role_map (code, role_group) VALUES
    -- Centre Back
    ('CB', 'Centre Back'),
    ('LCB', 'Centre Back'),
    ('RCB', 'Centre Back'),
    -- Full Back
    ('LB', 'Full Back'),
    ('RB', 'Full Back'),
    ('LWB', 'Full Back'),
    ('RWB', 'Full Back'),
    -- Defensive Mid
    ('LDM', 'Defensive Mid'),
    ('RDM', 'Defensive Mid'),
    ('CDM', 'Defensive Mid'),
    ('LCDM', 'Defensive Mid'),
    ('RCDM', 'Defensive Mid'),
    -- Central Mid
    ('LCM', 'Central Mid'),
    ('RCM', 'Central Mid'),
    ('CM', 'Central Mid'),
    -- Attacking Mid
    ('CAM', 'Attacking Mid'),
    ('LCAM', 'Attacking Mid'),
    ('RCAM', 'Attacking Mid'),
    -- Winger (incluye LAM/RAM como valor base cuando total_spatial_events < 15)
    ('LW', 'Winger'),
    ('RW', 'Winger'),
    ('LM', 'Winger'),
    ('RM', 'Winger'),
    ('LWM', 'Winger'),
    ('RWM', 'Winger'),
    ('LAM', 'Winger'),
    ('RAM', 'Winger'),
    -- Striker
    ('ST', 'Striker'),
    ('CF', 'Striker'),
    ('SS', 'Striker'),
    ('RS', 'Striker'),
    ('LS', 'Striker');

-- 4. Vista player_role_groups (sin candado position_group y con regla R1_50 sobre huella global)
-- Umbrales de clasificación táctica de roles:
--   * Bandas laterales (flank): y_start <= 22.0 OR y_start >= 78.0
--   * Regla R1_50 en LAM/RAM: pct_flank >= 0.50 OR avg_abs_y_center >= 27.5 -> 'Winger', en caso contrario 'Attacking Mid'
--   * Muestra espacial mínima para desambiguar LAM/RAM: total_spatial_events >= 15 (si < 15 -> 'Winger')
--   * Mínimo de minutos clasificados para asignar rol de temporada: classified_minutes >= 180 (sin respaldo Nivel 2)
CREATE VIEW player_role_groups AS
WITH clean_passes AS (
    SELECT match_id, player_id, x_start, y_start
    FROM player_passes
    WHERE x_start IS NOT NULL AND y_start IS NOT NULL
      AND x_end IS NOT NULL AND y_end IS NOT NULL
      AND NOT (x_start = 0 AND y_start = 0 AND x_end = 0 AND y_end = 0)
      AND x_start BETWEEN 0 AND 100 AND y_start BETWEEN 0 AND 100
      AND x_end BETWEEN 0 AND 100 AND y_end BETWEEN 0 AND 100
),
clean_carries AS (
    SELECT match_id, player_id, x_start, y_start
    FROM player_ball_carries
    WHERE x_start IS NOT NULL AND y_start IS NOT NULL
      AND x_end IS NOT NULL AND y_end IS NOT NULL
      AND NOT (x_start = 0 AND y_start = 0 AND x_end = 0 AND y_end = 0)
      AND x_start BETWEEN 0 AND 100 AND y_start BETWEEN 0 AND 100
      AND x_end BETWEEN 0 AND 100 AND y_end BETWEEN 0 AND 100
    GROUP BY match_id, player_id, x_start, y_start, x_end, y_end
),
all_spatial_events AS (
    SELECT match_id, player_id, x_start, y_start FROM clean_passes
    UNION ALL
    SELECT match_id, player_id, x_start, y_start FROM clean_carries
),
player_spatial_footprint AS (
    SELECT
        player_id,
        COUNT(*) AS total_spatial_events,
        AVG(CASE WHEN y_start <= 22.0 OR y_start >= 78.0 THEN 1.0 ELSE 0.0 END) AS pct_flank,
        AVG(ABS(y_start - 50.0)) AS avg_abs_y_center
    FROM all_spatial_events
    GROUP BY player_id
),
match_effective_roles AS (
    SELECT
        p.player_id,
        CASE
            WHEN pms.position IN ('LAM', 'RAM') THEN
                CASE
                    WHEN COALESCE(psf.total_spatial_events, 0) < 15 THEN 'Winger'
                    WHEN psf.pct_flank >= 0.50 OR psf.avg_abs_y_center >= 27.5 THEN 'Winger'
                    ELSE 'Attacking Mid'
                END
            ELSE prm.role_group
        END AS effective_role_group,
        COALESCE(pms.minutes_played, 0) AS minutes_played
    FROM players p
    JOIN player_match_stats pms ON p.player_id = pms.player_id
    JOIN position_role_map prm ON pms.position = prm.code
    LEFT JOIN player_spatial_footprint psf ON p.player_id = psf.player_id
),
player_roles AS (
    SELECT
        player_id,
        effective_role_group AS role_group,
        SUM(minutes_played) AS role_minutes
    FROM match_effective_roles
    GROUP BY player_id, effective_role_group
),
player_totals AS (
    SELECT
        player_id,
        SUM(role_minutes) AS classified_minutes,
        MAX(role_minutes) AS max_minutes
    FROM player_roles
    GROUP BY player_id
),
top_roles AS (
    SELECT
        pr.player_id,
        pr.role_group,
        pt.classified_minutes,
        COUNT(*) OVER (PARTITION BY pr.player_id) AS top_role_count
    FROM player_roles pr
    JOIN player_totals pt
      ON pr.player_id = pt.player_id
     AND pr.role_minutes = pt.max_minutes
)
SELECT
    p.player_id,
    CASE
        WHEN tr.classified_minutes < 180 THEN NULL
        WHEN tr.top_role_count > 1 THEN NULL
        ELSE tr.role_group
    END AS role_group,
    COALESCE(tr.classified_minutes, 0) AS classified_minutes
FROM players p
LEFT JOIN top_roles tr ON p.player_id = tr.player_id
GROUP BY p.player_id;
