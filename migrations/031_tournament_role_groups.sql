-- ============================================================================
-- Migration 031: Tournament-Scoped Tactical Role Groups & Sanitized R1_50 Rules
-- Scope: Sub-phase S1D-1 (AUDITORIA_MODELOS_Y_METRICAS.md: ML-10, ML-18, ML-23)
-- Strictly additive & idempotent; historical migrations 001-030 untouched.
-- ============================================================================

-- 1. Asegurar catálogo position_role_map e incorporar DM y AM (ML-23)
CREATE TABLE IF NOT EXISTS position_role_map (
    code TEXT PRIMARY KEY,
    role_group TEXT NOT NULL
);

INSERT OR REPLACE INTO position_role_map (code, role_group) VALUES
    ('DM', 'Defensive Mid'),
    ('AM', 'Attacking Mid');

-- 2. Actualizar vista anual fuente de verdad: player_role_groups_v (ML-10, ML-18)
-- Umbrales y reglas:
--   * Aislamiento estricto a la temporada activa más reciente con partidos jugados (m.status = 'played').
--   * Bandas laterales (flank): y_start <= 22.0 OR y_start >= 78.0.
--   * Regla R1_50 en LAM/RAM: restringida a eventos espaciales en partidos donde el jugador actuó
--     como LAM/RAM, excluyendo saques de esquina (x_start >= 95.0 AND (y_start <= 5.0 OR y_start >= 95.0)).
--     Si total_spatial_events < 15 -> 'Winger'; si pct_flank >= 0.50 OR avg_abs_y_center >= 27.5 -> 'Winger';
--     en caso contrario -> 'Attacking Mid'.
--   * Desempate determinista ante empate de minutos: mayor starts_count (was_substitute = 0),
--     luego rol más reciente (match_date DESC, match_id DESC), y role_group ASC como cierre determinista.
--   * Mínimo de minutos clasificados anual: classified_minutes >= 180 (40% de 450 min).
DROP VIEW IF EXISTS player_role_groups_v;
CREATE VIEW player_role_groups_v AS
WITH target_season AS (
    SELECT MAX(m.season_id) AS season_id
    FROM matches m
    JOIN player_match_stats pms ON pms.match_id = m.match_id
    WHERE m.status = 'played'
),
clean_passes AS (
    SELECT pp.match_id, pp.player_id, pp.x_start, pp.y_start
    FROM player_passes pp
    JOIN matches m ON m.match_id = pp.match_id
    JOIN target_season ts ON m.season_id = ts.season_id
    JOIN player_match_stats pms
      ON pms.match_id = pp.match_id
     AND pms.player_id = pp.player_id
    WHERE m.status = 'played'
      AND pms.position IN ('LAM', 'RAM')
      AND pp.x_start IS NOT NULL AND pp.y_start IS NOT NULL
      AND pp.x_end IS NOT NULL AND pp.y_end IS NOT NULL
      AND NOT (pp.x_start = 0 AND pp.y_start = 0 AND pp.x_end = 0 AND pp.y_end = 0)
      AND pp.x_start BETWEEN 0 AND 100 AND pp.y_start BETWEEN 0 AND 100
      AND pp.x_end BETWEEN 0 AND 100 AND pp.y_end BETWEEN 0 AND 100
      AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0))
),
clean_carries AS (
    SELECT pbc.match_id, pbc.player_id, pbc.x_start, pbc.y_start
    FROM player_ball_carries pbc
    JOIN matches m ON m.match_id = pbc.match_id
    JOIN target_season ts ON m.season_id = ts.season_id
    JOIN player_match_stats pms
      ON pms.match_id = pbc.match_id
     AND pms.player_id = pbc.player_id
    WHERE m.status = 'played'
      AND pms.position IN ('LAM', 'RAM')
      AND pbc.x_start IS NOT NULL AND pbc.y_start IS NOT NULL
      AND pbc.x_end IS NOT NULL AND pbc.y_end IS NOT NULL
      AND NOT (pbc.x_start = 0 AND pbc.y_start = 0 AND pbc.x_end = 0 AND pbc.y_end = 0)
      AND pbc.x_start BETWEEN 0 AND 100 AND pbc.y_start BETWEEN 0 AND 100
      AND pbc.x_end BETWEEN 0 AND 100 AND pbc.y_end BETWEEN 0 AND 100
      AND NOT (pbc.x_start >= 95.0 AND (pbc.y_start <= 5.0 OR pbc.y_start >= 95.0))
    GROUP BY pbc.match_id, pbc.player_id, pbc.x_start, pbc.y_start, pbc.x_end, pbc.y_end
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
        m.match_id,
        m.match_date,
        COALESCE(pms.was_substitute, 0) AS was_substitute,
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
    JOIN matches m ON m.match_id = pms.match_id
    JOIN target_season ts ON m.season_id = ts.season_id
    JOIN position_role_map prm ON pms.position = prm.code
    LEFT JOIN player_spatial_footprint psf ON p.player_id = psf.player_id
    WHERE m.status = 'played'
),
player_roles AS (
    SELECT
        player_id,
        effective_role_group AS role_group,
        SUM(minutes_played) AS role_minutes,
        SUM(CASE WHEN was_substitute = 0 AND minutes_played > 0 THEN 1 ELSE 0 END) AS starts_count,
        MAX(match_date) AS latest_match_date,
        MAX(match_id) AS latest_match_id
    FROM match_effective_roles
    GROUP BY player_id, effective_role_group
),
player_totals AS (
    SELECT
        player_id,
        SUM(role_minutes) AS classified_minutes
    FROM player_roles
    GROUP BY player_id
),
ranked_roles AS (
    SELECT
        pr.player_id,
        pr.role_group,
        pt.classified_minutes,
        ROW_NUMBER() OVER (
            PARTITION BY pr.player_id
            ORDER BY
                pr.role_minutes DESC,
                pr.starts_count DESC,
                COALESCE(pr.latest_match_date, '') DESC,
                pr.latest_match_id DESC,
                pr.role_group ASC
        ) AS rn
    FROM player_roles pr
    JOIN player_totals pt ON pr.player_id = pt.player_id
)
SELECT
    p.player_id,
    CASE
        WHEN rr.classified_minutes < 180 THEN NULL
        ELSE rr.role_group
    END AS role_group,
    COALESCE(rr.classified_minutes, 0) AS classified_minutes
FROM players p
LEFT JOIN ranked_roles rr
  ON p.player_id = rr.player_id
 AND rr.rn = 1;

-- 3. Crear vista fuente de verdad por torneo: player_tournament_role_groups_v (ML-10, ML-18)
-- Mínimo de minutos clasificados por torneo único: classified_minutes >= 90 (40% de 225 min).
DROP VIEW IF EXISTS player_tournament_role_groups_v;
CREATE VIEW player_tournament_role_groups_v AS
WITH match_tournaments AS (
    SELECT DISTINCT
        m.match_id,
        m.season_id,
        tmm.tournament,
        m.match_date
    FROM matches m
    JOIN team_match_metrics tmm
      ON tmm.match_id = m.match_id
     AND tmm.season_id = m.season_id
    WHERE m.status = 'played'
      AND tmm.tournament IN ('Apertura', 'Clausura')
),
tournament_players AS (
    SELECT DISTINCT
        p.player_id,
        mt.season_id,
        mt.tournament
    FROM players p
    JOIN player_match_stats pms ON p.player_id = pms.player_id
    JOIN match_tournaments mt ON mt.match_id = pms.match_id
    WHERE COALESCE(pms.minutes_played, 0) > 0
),
clean_passes AS (
    SELECT mt.season_id, mt.tournament, pp.match_id, pp.player_id, pp.x_start, pp.y_start
    FROM player_passes pp
    JOIN match_tournaments mt ON mt.match_id = pp.match_id
    JOIN player_match_stats pms
      ON pms.match_id = pp.match_id
     AND pms.player_id = pp.player_id
    WHERE pms.position IN ('LAM', 'RAM')
      AND pp.x_start IS NOT NULL AND pp.y_start IS NOT NULL
      AND pp.x_end IS NOT NULL AND pp.y_end IS NOT NULL
      AND NOT (pp.x_start = 0 AND pp.y_start = 0 AND pp.x_end = 0 AND pp.y_end = 0)
      AND pp.x_start BETWEEN 0 AND 100 AND pp.y_start BETWEEN 0 AND 100
      AND pp.x_end BETWEEN 0 AND 100 AND pp.y_end BETWEEN 0 AND 100
      AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0))
),
clean_carries AS (
    SELECT mt.season_id, mt.tournament, pbc.match_id, pbc.player_id, pbc.x_start, pbc.y_start
    FROM player_ball_carries pbc
    JOIN match_tournaments mt ON mt.match_id = pbc.match_id
    JOIN player_match_stats pms
      ON pms.match_id = pbc.match_id
     AND pms.player_id = pbc.player_id
    WHERE pms.position IN ('LAM', 'RAM')
      AND pbc.x_start IS NOT NULL AND pbc.y_start IS NOT NULL
      AND pbc.x_end IS NOT NULL AND pbc.y_end IS NOT NULL
      AND NOT (pbc.x_start = 0 AND pbc.y_start = 0 AND pbc.x_end = 0 AND pbc.y_end = 0)
      AND pbc.x_start BETWEEN 0 AND 100 AND pbc.y_start BETWEEN 0 AND 100
      AND pbc.x_end BETWEEN 0 AND 100 AND pbc.y_end BETWEEN 0 AND 100
      AND NOT (pbc.x_start >= 95.0 AND (pbc.y_start <= 5.0 OR pbc.y_start >= 95.0))
    GROUP BY mt.season_id, mt.tournament, pbc.match_id, pbc.player_id, pbc.x_start, pbc.y_start, pbc.x_end, pbc.y_end
),
all_spatial_events AS (
    SELECT season_id, tournament, match_id, player_id, x_start, y_start FROM clean_passes
    UNION ALL
    SELECT season_id, tournament, match_id, player_id, x_start, y_start FROM clean_carries
),
player_spatial_footprint AS (
    SELECT
        season_id,
        tournament,
        player_id,
        COUNT(*) AS total_spatial_events,
        AVG(CASE WHEN y_start <= 22.0 OR y_start >= 78.0 THEN 1.0 ELSE 0.0 END) AS pct_flank,
        AVG(ABS(y_start - 50.0)) AS avg_abs_y_center
    FROM all_spatial_events
    GROUP BY season_id, tournament, player_id
),
match_effective_roles AS (
    SELECT
        p.player_id,
        mt.season_id,
        mt.tournament,
        mt.match_id,
        mt.match_date,
        COALESCE(pms.was_substitute, 0) AS was_substitute,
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
    JOIN match_tournaments mt ON mt.match_id = pms.match_id
    JOIN position_role_map prm ON pms.position = prm.code
    LEFT JOIN player_spatial_footprint psf
      ON psf.player_id = p.player_id
     AND psf.season_id = mt.season_id
     AND psf.tournament = mt.tournament
),
player_roles AS (
    SELECT
        player_id,
        season_id,
        tournament,
        effective_role_group AS role_group,
        SUM(minutes_played) AS role_minutes,
        SUM(CASE WHEN was_substitute = 0 AND minutes_played > 0 THEN 1 ELSE 0 END) AS starts_count,
        MAX(match_date) AS latest_match_date,
        MAX(match_id) AS latest_match_id
    FROM match_effective_roles
    GROUP BY player_id, season_id, tournament, effective_role_group
),
player_totals AS (
    SELECT
        player_id,
        season_id,
        tournament,
        SUM(role_minutes) AS classified_minutes
    FROM player_roles
    GROUP BY player_id, season_id, tournament
),
ranked_roles AS (
    SELECT
        pr.player_id,
        pr.season_id,
        pr.tournament,
        pr.role_group,
        pt.classified_minutes,
        ROW_NUMBER() OVER (
            PARTITION BY pr.player_id, pr.season_id, pr.tournament
            ORDER BY
                pr.role_minutes DESC,
                pr.starts_count DESC,
                COALESCE(pr.latest_match_date, '') DESC,
                pr.latest_match_id DESC,
                pr.role_group ASC
        ) AS rn
    FROM player_roles pr
    JOIN player_totals pt
      ON pr.player_id = pt.player_id
     AND pr.season_id = pt.season_id
     AND pr.tournament = pt.tournament
)
SELECT
    tp.player_id,
    tp.season_id,
    tp.tournament,
    CASE
        WHEN rr.classified_minutes < 90 THEN NULL
        ELSE rr.role_group
    END AS role_group,
    COALESCE(rr.classified_minutes, 0) AS classified_minutes
FROM tournament_players tp
LEFT JOIN ranked_roles rr
  ON tp.player_id = rr.player_id
 AND tp.season_id = rr.season_id
 AND tp.tournament = rr.tournament
 AND rr.rn = 1;

-- 4. Asegurar tablas físicas materializadas e índices de consulta
CREATE TABLE IF NOT EXISTS player_role_groups (
    player_id INTEGER PRIMARY KEY,
    role_group TEXT,
    classified_minutes INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_player_role_groups_role
    ON player_role_groups (role_group);

CREATE TABLE IF NOT EXISTS player_tournament_role_groups (
    player_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    tournament TEXT NOT NULL CHECK (tournament IN ('Apertura', 'Clausura')),
    role_group TEXT,
    classified_minutes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (player_id, season_id, tournament),
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE INDEX IF NOT EXISTS idx_player_tournament_role_groups_lookup
    ON player_tournament_role_groups (season_id, tournament, role_group);

CREATE INDEX IF NOT EXISTS idx_player_tournament_role_groups_role
    ON player_tournament_role_groups (tournament, role_group);

-- 5. Materializar ambas tablas desde sus vistas fuente de verdad
DELETE FROM player_role_groups;
INSERT INTO player_role_groups (player_id, role_group, classified_minutes)
SELECT player_id, role_group, classified_minutes
FROM player_role_groups_v;

DELETE FROM player_tournament_role_groups;
INSERT INTO player_tournament_role_groups (
    player_id, season_id, tournament, role_group, classified_minutes
)
SELECT player_id, season_id, tournament, role_group, classified_minutes
FROM player_tournament_role_groups_v;
