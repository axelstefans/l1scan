-- ============================================================================
-- Migration 027: Materialización de player_role_groups como tabla física
-- Fuente de verdad SQL preservada en la vista player_role_groups_v
-- ============================================================================

-- 1. Eliminar la vista actual player_role_groups (en schema_version = 26 es VIEW)
DROP VIEW IF EXISTS player_role_groups;

-- 2. Crear la vista fuente de verdad player_role_groups_v (idéntica a Migración 026)
-- Umbrales de clasificación táctica de roles:
--   * Bandas laterales (flank): y_start <= 22.0 OR y_start >= 78.0
--   * Regla R1_50 en LAM/RAM: pct_flank >= 0.50 OR avg_abs_y_center >= 27.5 -> 'Winger', en caso contrario 'Attacking Mid'
--   * Muestra espacial mínima para desambiguar LAM/RAM: total_spatial_events >= 15 (si < 15 -> 'Winger')
--   * Mínimo de minutos clasificados para asignar rol de temporada: classified_minutes >= 180 (sin respaldo Nivel 2)
DROP VIEW IF EXISTS player_role_groups_v;
CREATE VIEW player_role_groups_v AS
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

-- 3. Crear tabla física materializada player_role_groups e índice en role_group
CREATE TABLE IF NOT EXISTS player_role_groups (
    player_id INTEGER PRIMARY KEY,
    role_group TEXT,
    classified_minutes INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_player_role_groups_role
    ON player_role_groups (role_group);

-- 4. Poblar la tabla materializada desde player_role_groups_v
DELETE FROM player_role_groups;
INSERT INTO player_role_groups (player_id, role_group, classified_minutes)
SELECT player_id, role_group, classified_minutes
FROM player_role_groups_v;
