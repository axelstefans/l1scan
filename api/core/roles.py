"""
Role and Tactical Cohort Definitions for Liga 1 Scout Dashboard.
Single source of truth for mapping player_match_stats positions to tactical role groups
and materializing player_role_groups / player_tournament_role_groups from their SQL views.
"""

import logging
import sqlite3
from typing import Optional

from .tournaments import (
    TOURNAMENT_MIN_MINUTES,
    is_single_tournament,
    resolve_latest_season_id,
)

logger = logging.getLogger(__name__)

# Configurable constants
MIN_CLASSIFIED_MINUTES = 180
TOURNAMENT_MIN_CLASSIFIED_MINUTES = 90
MIN_COHORT_SIZE = 25
MIN_QUALIFIED_MINUTES = 450
MIN_SPATIAL_EVENTS = 15
FLANK_Y_LOW = 22.0
FLANK_Y_HIGH = 78.0
R1_PCT_FLANK_THRESHOLD = 0.50
R1_AVG_ABS_Y_THRESHOLD = 27.5
CORNER_X_MIN = 95.0
CORNER_Y_LOW = 5.0
CORNER_Y_HIGH = 95.0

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
    ('DM', 'Defensive Mid'),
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
    ('AM', 'Attacking Mid'),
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

# Vista anual fuente de verdad (player_role_groups_v); sin DROP sobre tabla player_role_groups
INIT_ROLE_VIEW_SQL = f"""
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
      AND NOT (pp.x_start >= {CORNER_X_MIN} AND (pp.y_start <= {CORNER_Y_LOW} OR pp.y_start >= {CORNER_Y_HIGH}))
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
      AND NOT (pbc.x_start >= {CORNER_X_MIN} AND (pbc.y_start <= {CORNER_Y_LOW} OR pbc.y_start >= {CORNER_Y_HIGH}))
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
        AVG(CASE WHEN y_start <= {FLANK_Y_LOW} OR y_start >= {FLANK_Y_HIGH} THEN 1.0 ELSE 0.0 END) AS pct_flank,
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
                    WHEN COALESCE(psf.total_spatial_events, 0) < {MIN_SPATIAL_EVENTS} THEN 'Winger'
                    WHEN psf.pct_flank >= {R1_PCT_FLANK_THRESHOLD:.2f} OR psf.avg_abs_y_center >= {R1_AVG_ABS_Y_THRESHOLD} THEN 'Winger'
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
        WHEN rr.classified_minutes < {MIN_CLASSIFIED_MINUTES} THEN NULL
        ELSE rr.role_group
    END AS role_group,
    COALESCE(rr.classified_minutes, 0) AS classified_minutes
FROM players p
LEFT JOIN ranked_roles rr
  ON p.player_id = rr.player_id
 AND rr.rn = 1;
"""

# Vista por torneo fuente de verdad (player_tournament_role_groups_v)
INIT_TOURNAMENT_ROLE_VIEW_SQL = f"""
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
      AND NOT (pp.x_start >= {CORNER_X_MIN} AND (pp.y_start <= {CORNER_Y_LOW} OR pp.y_start >= {CORNER_Y_HIGH}))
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
      AND NOT (pbc.x_start >= {CORNER_X_MIN} AND (pbc.y_start <= {CORNER_Y_LOW} OR pbc.y_start >= {CORNER_Y_HIGH}))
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
        AVG(CASE WHEN y_start <= {FLANK_Y_LOW} OR y_start >= {FLANK_Y_HIGH} THEN 1.0 ELSE 0.0 END) AS pct_flank,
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
                    WHEN COALESCE(psf.total_spatial_events, 0) < {MIN_SPATIAL_EVENTS} THEN 'Winger'
                    WHEN psf.pct_flank >= {R1_PCT_FLANK_THRESHOLD:.2f} OR psf.avg_abs_y_center >= {R1_AVG_ABS_Y_THRESHOLD} THEN 'Winger'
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
        WHEN rr.classified_minutes < {TOURNAMENT_MIN_CLASSIFIED_MINUTES} THEN NULL
        ELSE rr.role_group
    END AS role_group,
    COALESCE(rr.classified_minutes, 0) AS classified_minutes
FROM tournament_players tp
LEFT JOIN ranked_roles rr
  ON tp.player_id = rr.player_id
 AND tp.season_id = rr.season_id
 AND tp.tournament = rr.tournament
 AND rr.rn = 1;
"""

# Tabla física materializada anual + índice en role_group (sin DROP)
INIT_MATERIALIZED_ROLE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS player_role_groups (
    player_id INTEGER PRIMARY KEY,
    role_group TEXT,
    classified_minutes INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_player_role_groups_role
    ON player_role_groups (role_group);
"""

# Tabla física materializada por torneo + índices de búsqueda por torneo y rol (sin DROP)
INIT_MATERIALIZED_TOURNAMENT_ROLE_TABLE_SQL = """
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


def refresh_player_tournament_role_groups(
    conn: sqlite3.Connection,
    season_id: Optional[int] = None,
) -> int:
    """
    Refresca la tabla materializada player_tournament_role_groups desde la vista fuente
    player_tournament_role_groups_v dentro de una única transacción explícita.
    Si season_id es provisto, reemplaza solo las filas de esa temporada; si es None,
    refresca todas las temporadas disponibles en la vista.
    Retorna la cantidad de filas insertadas.
    """
    if not isinstance(conn, sqlite3.Connection):
        return 0
    cur = conn.cursor()
    started_tx = False
    if not conn.in_transaction:
        cur.execute("BEGIN IMMEDIATE")
        started_tx = True
    try:
        if season_id is not None:
            cur.execute(
                "DELETE FROM player_tournament_role_groups WHERE season_id = ?",
                (int(season_id),),
            )
            cur.execute(
                """
                INSERT INTO player_tournament_role_groups (
                    player_id, season_id, tournament, role_group, classified_minutes
                )
                SELECT player_id, season_id, tournament, role_group, classified_minutes
                FROM player_tournament_role_groups_v
                WHERE season_id = ?
                """,
                (int(season_id),),
            )
        else:
            cur.execute("DELETE FROM player_tournament_role_groups")
            cur.execute(
                """
                INSERT INTO player_tournament_role_groups (
                    player_id, season_id, tournament, role_group, classified_minutes
                )
                SELECT player_id, season_id, tournament, role_group, classified_minutes
                FROM player_tournament_role_groups_v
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
    Batch-only idempotent initialization and synchronization of position_role_map,
    player_role_groups_v, player_tournament_role_groups_v, materialized tables
    player_role_groups & player_tournament_role_groups, and role percentile tables.
    Never drops existing materialized tables and only populates them when empty.
    """
    cursor = conn.cursor()

    # Ensure spatial tables exist in minimal test databases before creating the views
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

    # Sync source-of-truth SQL views (never dropping materialized tables)
    cursor.execute("DROP VIEW IF EXISTS player_role_groups_v")
    cursor.execute(INIT_ROLE_VIEW_SQL)
    cursor.execute("DROP VIEW IF EXISTS player_tournament_role_groups_v")
    cursor.execute(INIT_TOURNAMENT_ROLE_VIEW_SQL)

    # Create materialized tables + indexes (IF NOT EXISTS, never DROP on materialized tables)
    for block in (
        INIT_MATERIALIZED_ROLE_TABLE_SQL,
        INIT_MATERIALIZED_TOURNAMENT_ROLE_TABLE_SQL,
        INIT_ROLE_PERCENTILES_TABLES_SQL,
    ):
        for stmt in block.strip().split(";"):
            s = stmt.strip()
            if s:
                cursor.execute(s)

    if conn.in_transaction:
        conn.commit()

    existing_tables = {
        r[0]
        for r in cursor.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }

    # Populate materialized annual table ONLY if empty and source tables exist
    if {"players", "player_match_stats", "matches"}.issubset(existing_tables):
        row_count = cursor.execute("SELECT COUNT(*) FROM player_role_groups").fetchone()[0]
        if row_count == 0:
            refresh_player_role_groups(conn)

    # Populate materialized tournament table ONLY if empty and source tables exist
    if {"players", "player_match_stats", "matches", "team_match_metrics"}.issubset(existing_tables):
        t_row_count = cursor.execute(
            "SELECT COUNT(*) FROM player_tournament_role_groups"
        ).fetchone()[0]
        if t_row_count == 0:
            refresh_player_tournament_role_groups(conn)

    logger.info(
        "Position role map, role SQL views, materialized annual/tournament role tables, "
        "and role percentile tables initialized successfully."
    )


def _resolve_tournament_season_id(
    db: sqlite3.Connection,
    tournament: str,
    season_id: Optional[int],
) -> Optional[int]:
    if season_id is not None:
        return int(season_id)

    has_matches = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'matches'"
    ).fetchone()
    if has_matches:
        resolved = resolve_latest_season_id(db)
        if resolved is not None:
            return resolved

    row = db.execute(
        "SELECT MAX(season_id) FROM player_tournament_role_groups WHERE tournament = ?",
        (tournament,),
    ).fetchone()
    if row and row[0] is not None:
        return int(row[0])
    return None


def get_cohort_role_group(
    db: sqlite3.Connection,
    role_group: Optional[str],
    tournament: str = "all",
    season_id: Optional[int] = None,
) -> Optional[str]:
    """
    Check if a player's role_group qualifies as a cohort_role_group (N >= MIN_COHORT_SIZE).

    - When tournament == 'all': evaluates player_role_groups + player_season_stats with
      MIN_QUALIFIED_MINUTES (450).
    - When tournament in ('Apertura', 'Clausura'): evaluates player_tournament_role_groups +
      player_tournament_stats using the proportional tournament threshold (225 min).
    """
    if not role_group:
        return None

    if tournament == "all":
        count_query = """
            SELECT COUNT(*)
            FROM player_season_stats pss
            JOIN player_role_groups prg ON pss.player_id = prg.player_id
            WHERE prg.role_group = ? AND pss.minutes_played >= ?
        """
        row = db.execute(count_query, (role_group, MIN_QUALIFIED_MINUTES)).fetchone()
        count = row[0] if row else 0
        return role_group if count >= MIN_COHORT_SIZE else None

    if not is_single_tournament(tournament):
        return None

    effective_season_id = _resolve_tournament_season_id(db, tournament, season_id)
    if effective_season_id is None:
        return None

    min_minutes = TOURNAMENT_MIN_MINUTES.get(tournament, 225)
    count_query = """
        SELECT COUNT(*)
        FROM player_tournament_stats pts
        JOIN player_tournament_role_groups ptrg
          ON pts.player_id = ptrg.player_id
         AND pts.season_id = ptrg.season_id
         AND pts.tournament = ptrg.tournament
        WHERE ptrg.season_id = ?
          AND ptrg.tournament = ?
          AND ptrg.role_group = ?
          AND pts.minutes_played >= ?
    """
    row = db.execute(
        count_query,
        (effective_season_id, tournament, role_group, min_minutes),
    ).fetchone()
    count = row[0] if row else 0
    return role_group if count >= MIN_COHORT_SIZE else None
