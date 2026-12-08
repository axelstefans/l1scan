"""
Role-based Tactical Cohort Percentiles and Metric Quality Generator.
Calculates percentiles within tactical role groups without altering player_season_percentiles.
"""

import logging
import sqlite3
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

from api.core.roles import (
    MIN_COHORT_SIZE,
    MIN_QUALIFIED_MINUTES,
    init_roles_schema,
    refresh_player_role_groups,
)
from .gk_metrics import GK_PERCENTILE_COLUMNS, INVERTED_METRICS
from .percentile_engine import (
    GK_CLEAN_SHEETS_MIN_APPS_SEASON,
    GK_SAVE_PCT_MIN_SHOTS_SEASON,
    apply_percentage_attempt_thresholds,
    clean_optional_float,
    coerce_numeric_columns,
    compute_gk_derived_columns,
    compute_low_confidence_flag,
    compute_metric_quality_stats,
    compute_minutes_denom,
    compute_percentile_mean,
    extract_valid_distribution,
    fetch_attempt_totals,
    resolve_active_season_id,
    score_series_against_dist,
)

logger = logging.getLogger(__name__)

VOLUME_STATS = [
    'goals', 'assists', 'key_passes', 'successful_dribbles',
    'tackles', 'interceptions', 'saves', 'clean_sheets',
    'expected_goals', 'accurate_final_third_passes', 'clearances',
    'shots_on_target', 'aerial_duels_won'
]

NON_VOLUME_STATS = [
    'rating', 'minutes_played', 'accurate_passes_percentage', 'ground_duels_won_percentage'
]

ALL_STATS = VOLUME_STATS + NON_VOLUME_STATS

# Additional GK metrics persisted in player_season_percentiles (evaluated for Goalkeeper in role_metric_quality)
GK_QUALITY_METRICS: List[Tuple[str, str]] = [
    ('save_pct', 'save_pct'),
    ('goals_conceded_p90', 'goals_conceded_p90'),
    ('high_claims', 'high_claims_p90'),
    ('successful_runs_out', 'successful_runs_out_p90'),
    ('punches', 'punches_p90'),
    ('accurate_long_balls_percentage', 'accurate_long_balls_percentage'),
]

# Total expected metrics per active outfield role in role_metric_quality (17 base stats + 3 xT stats = 20)
EXPECTED_ROLE_QUALITY_METRICS = len(ALL_STATS) + 3
# Total expected metrics for Goalkeeper in role_metric_quality (17 base + 3 xT + 6 GK extra = 26)
EXPECTED_GK_QUALITY_METRICS = EXPECTED_ROLE_QUALITY_METRICS + len(GK_QUALITY_METRICS)

ROLE_PERCENTILE_COLUMNS = [
    'player_id', 'role_group', 'cohort_size',
    'goals_pct', 'assists_pct', 'key_passes_pct', 'successful_dribbles_pct',
    'tackles_pct', 'interceptions_pct', 'rating_pct', 'minutes_played_pct',
    'accurate_passes_percentage_pct', 'ground_duels_won_percentage_pct',
    'saves_pct', 'clean_sheets_pct', 'expected_goals_pct',
    'accurate_final_third_passes_pct', 'clearances_pct',
    'shots_on_target_pct', 'aerial_duels_won_pct',
    *GK_PERCENTILE_COLUMNS,
]


def _ensure_role_gk_columns(conn: sqlite3.Connection) -> None:
    existing = {r[1] for r in conn.execute("PRAGMA table_info(player_season_role_percentiles)").fetchall()}
    for col in GK_PERCENTILE_COLUMNS:
        if col not in existing:
            conn.execute(f"ALTER TABLE player_season_role_percentiles ADD COLUMN {col} REAL DEFAULT NULL")


def _extract_optional_float(row_map: Any, col: str) -> Any:
    if row_map is None or col not in row_map:
        return None
    return clean_optional_float(row_map[col])


def compute_and_store_role_percentiles(conn: sqlite3.Connection) -> None:
    """
    Compute percentiles within tactical role cohorts and populate:
    1. player_season_role_percentiles (copying GK columns for fallback Goalkeeper rows)
    2. role_metric_quality (bounded delete on ALL_STATS + GK_QUALITY_METRICS + cleanup of inactive roles)
    """
    if not isinstance(conn, sqlite3.Connection):
        return

    logger.info("Computing player season tactical role percentiles...")
    init_roles_schema(conn)
    _ensure_role_gk_columns(conn)
    refresh_player_role_groups(conn)

    pss_cols = {r[1] for r in conn.execute("PRAGMA table_info(player_season_stats)").fetchall()}
    opt_cols = [
        'appearances', 'goals_conceded_inside_box', 'goals_conceded_outside_box',
        'high_claims', 'successful_runs_out', 'punches', 'accurate_long_balls_percentage',
    ]
    opt_select = ", ".join(
        f"pss.{c}" if c in pss_cols else f"NULL AS {c}"
        for c in opt_cols
    )

    query = f"""
        SELECT
            pss.player_id,
            p.position_group,
            prg.role_group,
            pss.minutes_played,
            pss.goals, pss.assists, pss.key_passes, pss.successful_dribbles,
            pss.tackles, pss.interceptions, pss.saves, pss.clean_sheets,
            pss.expected_goals, pss.accurate_final_third_passes, pss.clearances,
            pss.shots_on_target, pss.aerial_duels_won,
            pss.rating, pss.accurate_passes_percentage, pss.ground_duels_won_percentage,
            {opt_select}
        FROM player_season_stats pss
        JOIN players p ON pss.player_id = p.player_id
        LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
    """
    df = pd.read_sql_query(query, conn)
    if df.empty:
        logger.info("No player season stats found. Skipping role percentiles.")
        return

    numeric_cols = [c for c in df.columns if c not in ('player_id', 'position_group', 'role_group')]
    coerce_numeric_columns(df, numeric_cols)

    df['minutes_denom'] = compute_minutes_denom(df['minutes_played'])
    mins_denom_arr = df['minutes_denom'].to_numpy(dtype=np.float64, copy=False)
    for stat in VOLUME_STATS:
        stat_arr = df[stat].to_numpy(dtype=np.float64, copy=False)
        df[f'{stat}_p90'] = np.where(
            np.isfinite(stat_arr) & np.isfinite(mins_denom_arr),
            (stat_arr / mins_denom_arr) * 90.0,
            np.nan,
        )

    season_id = resolve_active_season_id(conn)
    attempts_df = fetch_attempt_totals(conn, season_id=season_id, tournament=None)
    apply_percentage_attempt_thresholds(df, attempts_df, is_tournament=False)

    compute_gk_derived_columns(
        df,
        min_shots_faced=GK_SAVE_PCT_MIN_SHOTS_SEASON,
        min_appearances=GK_CLEAN_SHEETS_MIN_APPS_SEASON,
    )

    cur_pcts_df = pd.read_sql_query("SELECT * FROM player_season_percentiles", conn)
    cur_pcts_map = {int(row['player_id']): row for _, row in cur_pcts_df.iterrows()}

    qual_mask = df['minutes_played'].notna() & (df['minutes_played'] >= float(MIN_QUALIFIED_MINUTES))
    qual_df = df[qual_mask].copy()
    unqual_df = df[~qual_mask].copy()

    pos_cohort_sizes = qual_df[qual_df['position_group'].notna()].groupby('position_group').size().to_dict()

    role_counts = qual_df[qual_df['role_group'].notna()].groupby('role_group').size().to_dict()
    valid_roles = {
        r for r, count in role_counts.items()
        if count >= MIN_COHORT_SIZE and r not in ('Forward', 'Goalkeeper')
    }

    result_records: List[Dict[str, Any]] = []
    distributions: Dict[str, Dict[str, Tuple[np.ndarray, bool]]] = {}
    role_cohort_sizes: Dict[str, int] = {}

    # 1. Qualified players in valid tactical roles (outfield -> GK columns NULL)
    for role in sorted(valid_roles):
        role_qual = qual_df[qual_df['role_group'] == role].copy()
        c_size = int(len(role_qual))
        role_cohort_sizes[role] = c_size
        distributions[role] = {}

        for stat in VOLUME_STATS:
            col = f'{stat}_p90'
            inv = col in INVERTED_METRICS
            dist_vals = extract_valid_distribution(role_qual[col])
            distributions[role][stat] = (dist_vals, inv)
            role_qual[f'{stat}_pct'] = score_series_against_dist(role_qual[col], dist_vals, inverted=inv)

        for stat in NON_VOLUME_STATS:
            inv = stat in INVERTED_METRICS
            dist_vals = extract_valid_distribution(role_qual[stat])
            distributions[role][stat] = (dist_vals, inv)
            role_qual[f'{stat}_pct'] = score_series_against_dist(role_qual[stat], dist_vals, inverted=inv)

        for _, row in role_qual.iterrows():
            rec: Dict[str, Any] = {
                'player_id': int(row['player_id']),
                'role_group': role,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                rec[f'{stat}_pct'] = clean_optional_float(row[f'{stat}_pct'])
            for gk_col in GK_PERCENTILE_COLUMNS:
                rec[gk_col] = None
            result_records.append(rec)

    # 2. Qualified fallback players (role is None, or Forward/Goalkeeper -> copy from psp incl. GK cols)
    fallback_qual = qual_df[~qual_df['role_group'].isin(valid_roles)].copy()
    for _, row in fallback_qual.iterrows():
        pid = int(row['player_id'])
        pos = row['position_group']
        c_size = int(pos_cohort_sizes.get(pos, 0)) if pd.notna(pos) else 0
        cur_pct = cur_pcts_map.get(pid)
        rec = {
            'player_id': pid,
            'role_group': None,
            'cohort_size': c_size,
        }
        for stat in ALL_STATS:
            rec[f'{stat}_pct'] = _extract_optional_float(cur_pct, f'{stat}_pct')
        for gk_col in GK_PERCENTILE_COLUMNS:
            rec[gk_col] = _extract_optional_float(cur_pct, gk_col) if pos == 'Goalkeeper' else None
        result_records.append(rec)

    # 3. Unqualified players (< 450 min or NULL minutes)
    for _, row in unqual_df.iterrows():
        pid = int(row['player_id'])
        role = row['role_group']
        pos = row['position_group']
        cur_pct = cur_pcts_map.get(pid)

        if pd.notna(role) and role in distributions:
            c_size = role_cohort_sizes[role]
            rec = {
                'player_id': pid,
                'role_group': role,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                col = f'{stat}_p90' if stat in VOLUME_STATS else stat
                dist_vals, inv = distributions[role][stat]
                rec[f'{stat}_pct'] = compute_percentile_mean(dist_vals, row[col], inverted=inv)
            for gk_col in GK_PERCENTILE_COLUMNS:
                rec[gk_col] = None
        else:
            c_size = int(pos_cohort_sizes.get(pos, 0)) if pd.notna(pos) else 0
            rec = {
                'player_id': pid,
                'role_group': None,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                rec[f'{stat}_pct'] = _extract_optional_float(cur_pct, f'{stat}_pct')
            for gk_col in GK_PERCENTILE_COLUMNS:
                rec[gk_col] = _extract_optional_float(cur_pct, gk_col) if pos == 'Goalkeeper' else None
        result_records.append(rec)

    cursor = conn.cursor()

    cols = ", ".join(ROLE_PERCENTILE_COLUMNS)
    placeholders = ", ".join(["?"] * len(ROLE_PERCENTILE_COLUMNS))
    updates = ", ".join([f"{c} = excluded.{c}" for c in ROLE_PERCENTILE_COLUMNS if c != 'player_id'])

    upsert_role_pct_sql = f"""
        INSERT INTO player_season_role_percentiles ({cols})
        VALUES ({placeholders})
        ON CONFLICT(player_id) DO UPDATE SET
        {updates};
    """
    tuples = [tuple(r.get(c) for c in ROLE_PERCENTILE_COLUMNS) for r in result_records]
    cursor.executemany(upsert_role_pct_sql, tuples)

    # 4. Compute role_metric_quality for active groups (valid tactical roles + fallback position groups)
    active_groups = sorted(set(valid_roles) | set(pos_cohort_sizes.keys()))
    managed_metrics = ALL_STATS + [m for m, _ in GK_QUALITY_METRICS]

    stat_placeholders = ", ".join(["?"] * len(managed_metrics))
    cursor.execute(
        f"DELETE FROM role_metric_quality WHERE metric IN ({stat_placeholders})",
        tuple(managed_metrics),
    )
    if active_groups:
        role_placeholders = ", ".join(["?"] * len(active_groups))
        cursor.execute(
            f"DELETE FROM role_metric_quality WHERE role_group NOT IN ({role_placeholders})",
            tuple(active_groups),
        )
    else:
        cursor.execute("DELETE FROM role_metric_quality")

    quality_records = []

    for role in sorted(valid_roles):
        sub = qual_df[qual_df['role_group'] == role]
        for stat in ALL_STATS:
            col = f'{stat}_p90' if stat in VOLUME_STATS else stat
            c_size, zero_share, tie_share, low_conf = compute_metric_quality_stats(sub[col])
            quality_records.append((role, stat, c_size, zero_share, tie_share, low_conf))

    for pos in sorted(pos_cohort_sizes.keys()):
        sub = qual_df[qual_df['position_group'] == pos]
        is_gk = (pos == 'Goalkeeper')
        for stat in ALL_STATS:
            if is_gk and stat == 'clean_sheets':
                col = 'clean_sheets_rate'
            else:
                col = f'{stat}_p90' if stat in VOLUME_STATS else stat
            c_size, zero_share, tie_share, low_conf = compute_metric_quality_stats(sub[col])
            quality_records.append((pos, stat, c_size, zero_share, tie_share, low_conf))

        if is_gk:
            for metric_name, src_col in GK_QUALITY_METRICS:
                c_size, zero_share, tie_share, low_conf = compute_metric_quality_stats(sub[src_col])
                quality_records.append((pos, metric_name, c_size, zero_share, tie_share, low_conf))

    upsert_quality_sql = """
        INSERT OR REPLACE INTO role_metric_quality (role_group, metric, cohort_size, zero_share, tie_share, low_confidence)
        VALUES (?, ?, ?, ?, ?, ?);
    """
    cursor.executemany(upsert_quality_sql, quality_records)

    conn.commit()
    logger.info(
        f"Stored role percentiles for {len(result_records)} players and {len(quality_records)} metric quality entries."
    )
