"""
Role and Tactical Cohort Definitions for Liga 1 Scout Dashboard.
Single source of truth for mapping player_match_stats positions to tactical role groups
and materializing player_role_groups from player_role_groups_v.
"""

import sqlite3
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Configurable constants
MIN_CLASSIFIED_MINUTES = 180
MIN_COHORT_SIZE = 25
MIN_QUALIFIED_MINUTES = 450
MIN_SPATIAL_EVENTS = 15
FLANK_Y_LOW = 22.0
FLANK_Y_HIGH = 78.0
R1_PCT_FLANK_THRESHOLD = 0.50
R1_AVG_ABS_Y_THRESHOLD = 27.5

# Mapping: (code, role_group) — PRIMARY KEY (code) without position_group lock
ROLE_MAPPINGS = [
    # Centre Back
    ('CB', 'Centre Back'),
    ('LCB', 'Centre Back'),
    ('RCB', 'Centre Back'),
    # Full Back
    ('LB', 'Full Back'),
    ('RB', 'Full Back'),
    ('LWB', 'Full Back'),
    ('RWB', 'Full Back'),
    # Defensive Mid
    ('LDM', 'Defensive Mid'),
    ('RDM', 'Defensive Mid'),
    ('CDM', 'Defensive Mid'),
    ('LCDM', 'Defensive Mid'),
    ('RCDM', 'Defensive Mid'),
    # Central Mid
    ('LCM', 'Central Mid'),
    ('RCM', 'Central Mid'),
    ('CM', 'Central Mid'),
    # Attacking Mid
    ('CAM', 'Attacking Mid'),
    ('LCAM', 'Attacking Mid'),
    ('RCAM', 'Attacking Mid'),
    # Winger (includes LAM/RAM base fallback when total_spatial_events < 15)
    ('LW', 'Winger'),
    ('RW', 'Winger'),
    ('LM', 'Winger'),
    ('RM', 'Winger'),
    ('LWM', 'Winger'),
    ('RWM', 'Winger'),
    ('LAM', 'Winger'),
    ('RAM', 'Winger'),
    # Striker
    ('ST', 'Striker'),
    ('CF', 'Striker'),
    ('SS', 'Striker'),
    ('RS', 'Striker'),
    ('LS', 'Striker'),
]

INIT_ROLE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS position_role_map (
    code TEXT PRIMARY KEY,
    role_group TEXT NOT NULL
);
"""

INIT_SPATIAL_TABLES_IF_MISSING_SQL = """
CREATE TABLE IF NOT EXISTS player_passes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER,
    player_id INTEGER,
    x_start REAL,
    y_start REAL,
    x_end REAL,
    y_end REAL,
    is_successful BOOLEAN,
    created_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS player_ball_carries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER,
    player_id INTEGER,
    season_id INTEGER,
    x_start REAL,
    y_start REAL,
    x_end REAL,
    y_end REAL,
    is_home BOOLEAN,
    created_at TEXT NOT NULL DEFAULT ''
);
"""

# Vista fuente de verdad (player_role_groups_v); idempotente y sin DROP sobre player_role_groups
INIT_ROLE_VIEW_SQL = f"""
-- Umbrales de clasificación táctica de roles:
--   * Bandas laterales (flank): y_start <= {FLANK_Y_LOW} OR y_start >= {FLANK_Y_HIGH}
--   * Regla R1_50 en LAM/RAM: pct_flank >= {R1_PCT_FLANK_THRESHOLD:.2f} OR avg_abs_y_center >= {R1_AVG_ABS_Y_THRESHOLD} -> 'Winger', en caso contrario 'Attacking Mid'
--   * Muestra espacial mínima para desambiguar LAM/RAM: total_spatial_events >= {MIN_SPATIAL_EVENTS} (si < {MIN_SPATIAL_EVENTS} -> 'Winger')
--   * Mínimo de minutos clasificados para asignar rol de temporada: classified_minutes >= {MIN_CLASSIFIED_MINUTES} (sin respaldo Nivel 2)
CREATE VIEW IF NOT EXISTS player_role_groups_v AS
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
        AVG(CASE WHEN y_start <= {FLANK_Y_LOW} OR y_start >= {FLANK_Y_HIGH} THEN 1.0 ELSE 0.0 END) AS pct_flank,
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
                    WHEN COALESCE(psf.total_spatial_events, 0) < {MIN_SPATIAL_EVENTS} THEN 'Winger'
                    WHEN psf.pct_flank >= {R1_PCT_FLANK_THRESHOLD:.2f} OR psf.avg_abs_y_center >= {R1_AVG_ABS_Y_THRESHOLD} THEN 'Winger'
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
        WHEN tr.classified_minutes < {MIN_CLASSIFIED_MINUTES} THEN NULL
        WHEN tr.top_role_count > 1 THEN NULL
        ELSE tr.role_group
    END AS role_group,
    COALESCE(tr.classified_minutes, 0) AS classified_minutes
FROM players p
LEFT JOIN top_roles tr ON p.player_id = tr.player_id
GROUP BY p.player_id;
"""

# Tabla física materializada player_role_groups + índice en role_group (sin DROP)
INIT_MATERIALIZED_ROLE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS player_role_groups (
    player_id INTEGER PRIMARY KEY,
    role_group TEXT,
    classified_minutes INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_player_role_groups_role
    ON player_role_groups (role_group);
"""

INIT_ROLE_PERCENTILES_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS player_season_role_percentiles (
    player_id INTEGER PRIMARY KEY,
    role_group TEXT,
    cohort_size INTEGER,
    goals_pct REAL,
    assists_pct REAL,
    key_passes_pct REAL,
    successful_dribbles_pct REAL,
    tackles_pct REAL,
    interceptions_pct REAL,
    rating_pct REAL,
    minutes_played_pct REAL,
    accurate_passes_percentage_pct REAL,
    ground_duels_won_percentage_pct REAL,
    saves_pct REAL,
    clean_sheets_pct REAL,
    expected_goals_pct REAL,
    accurate_final_third_passes_pct REAL,
    clearances_pct REAL,
    shots_on_target_pct REAL,
    aerial_duels_won_pct REAL,
    xt_total_pos_pct REAL,
    xt_pass_pos_pct REAL,
    xt_carry_pos_pct REAL,
    save_pct_pct REAL,
    goals_conceded_p90_pct REAL,
    high_claims_pct REAL,
    successful_runs_out_pct REAL,
    punches_pct REAL,
    accurate_long_balls_percentage_pct REAL,
    FOREIGN KEY (player_id) REFERENCES players(player_id)
);

CREATE TABLE IF NOT EXISTS role_metric_quality (
    role_group TEXT NOT NULL,
    metric TEXT NOT NULL,
    cohort_size INTEGER NOT NULL,
    zero_share REAL NOT NULL,
    tie_share REAL NOT NULL,
    low_confidence INTEGER NOT NULL,
    PRIMARY KEY (role_group, metric)
);
"""


def refresh_player_role_groups(conn: sqlite3.Connection) -> int:
    """
    Refresca la tabla materializada player_role_groups desde la vista fuente
    player_role_groups_v dentro de una única transacción explícita (sin executescript).
    Retorna la cantidad de filas insertadas.

    Rutas de escritura que deben invocar refresh_player_role_groups(conn) tras modificar
    datos fuente (player_match_stats.position/minutes_played, player_passes, player_ball_carries):
      1. scraper/sources/role_percentiles.py (antes de calcular percentiles por rol).
      2. scraper/sources/xt_percentiles.py (antes de calcular percentiles xT por rol).
      3. scraper/run.py (tras --match-stats-only, --rematch-stats y --spatial-only).
      4. scraper/backfill_ball_carries.py (tras insertar conducciones históricas).
      5. scripts/backfill_positions_and_lineage.py (tras reparar sub_incident).
      6. scripts/reclassify_historical_positions.py (tras reclasificar posiciones).
    Motivo: al ser player_role_groups una tabla física para latencia < 1 ms en la API,
    cualquier mutación en sus tablas fuente deja los roles desactualizados hasta refrescar.
    """
    if not isinstance(conn, sqlite3.Connection):
        return 0
    cur = conn.cursor()
    started_tx = False
    if not conn.in_transaction:
        cur.execute("BEGIN IMMEDIATE")
        started_tx = True
    try:
        cur.execute("DELETE FROM player_role_groups")
        cur.execute(
            """
            INSERT INTO player_role_groups (player_id, role_group, classified_minutes)
            SELECT player_id, role_group, classified_minutes
            FROM player_role_groups_v
            """
        )
        inserted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
        if started_tx:
            cur.execute("COMMIT")
        return inserted
    except Exception:
        if started_tx and conn.in_transaction:
            cur.execute("ROLLBACK")
        raise


def init_roles_schema(conn: sqlite3.Connection) -> None:
    """
    Idempotent initialization of position_role_map table, player_role_groups_v view,
    materialized player_role_groups table, player_season_role_percentiles, and
    role_metric_quality. Never drops an existing player_role_groups table and only
    refreshes player_role_groups if the table is empty.
    """
    cursor = conn.cursor()

    # Ensure spatial tables exist in minimal test databases before creating the view
    for stmt in INIT_SPATIAL_TABLES_IF_MISSING_SQL.strip().split(";"):
        s = stmt.strip()
        if s:
            cursor.execute(s)

    # Ensure position_role_map exists with PRIMARY KEY (code) without dropping if already migrated
    cursor.execute(INIT_ROLE_TABLE_SQL)
    prm_cols = [r[1] for r in cursor.execute("PRAGMA table_info(position_role_map)").fetchall()]
    if "position_group" in prm_cols:
        cursor.execute("DROP TABLE position_role_map")
        cursor.execute(INIT_ROLE_TABLE_SQL)

    cursor.executemany(
        """
        INSERT OR REPLACE INTO position_role_map (code, role_group)
        VALUES (?, ?);
        """,
        ROLE_MAPPINGS,
    )

    # Create source-of-truth view player_role_groups_v (IF NOT EXISTS)
    cursor.execute(INIT_ROLE_VIEW_SQL)

    # Create materialized table + index (IF NOT EXISTS, never DROP on table player_role_groups)
    for stmt in INIT_MATERIALIZED_ROLE_TABLE_SQL.strip().split(";"):
        s = stmt.strip()
        if s:
            cursor.execute(s)

    # Create percentile/quality tables if missing
    for stmt in INIT_ROLE_PERCENTILES_TABLES_SQL.strip().split(";"):
        s = stmt.strip()
        if s:
            cursor.execute(s)

    if conn.in_transaction:
        conn.commit()

    # Populate materialized table ONLY if empty (avoid rewriting on every API startup)
    has_players = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'players'"
    ).fetchone()
    if has_players:
        row_count = cursor.execute("SELECT COUNT(*) FROM player_role_groups").fetchone()[0]
        if row_count == 0:
            refresh_player_role_groups(conn)

    logger.info("Position role map, player_role_groups_v view, materialized player_role_groups table, and role percentile tables initialized successfully.")


def get_cohort_role_group(db: sqlite3.Connection, role_group: Optional[str]) -> Optional[str]:
    """
    Helper to check if a player's role_group qualifies as a cohort_role_group.
    Returns role_group only if it is not None and has >= MIN_COHORT_SIZE qualified players (>= MIN_QUALIFIED_MINUTES).
    Otherwise returns None.
    """
    if not role_group:
        return None

    count_query = """
        SELECT COUNT(*)
        FROM player_season_stats pss
        JOIN player_role_groups prg ON pss.player_id = prg.player_id
        WHERE prg.role_group = ? AND pss.minutes_played >= ?
    """
    row = db.execute(count_query, (role_group, MIN_QUALIFIED_MINUTES)).fetchone()
    count = row[0] if row else 0
    return role_group if count >= MIN_COHORT_SIZE else None
