"""
Role-based Tactical Cohort Percentiles and Metric Quality Generator.
Calculates percentiles within tactical role groups without altering player_season_percentiles.
"""

import logging
import sqlite3
from typing import Any, Dict, List
import numpy as np
import pandas as pd
from scipy import stats

from api.core.roles import (
    MIN_COHORT_SIZE,
    MIN_QUALIFIED_MINUTES,
    init_roles_schema,
    refresh_player_role_groups,
)
from .gk_metrics import GK_PERCENTILE_COLUMNS, INVERTED_METRICS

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

# Total expected metrics per active role in role_metric_quality (17 base stats + 3 xT stats = 20)
EXPECTED_ROLE_QUALITY_METRICS = len(ALL_STATS) + 3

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


def compute_low_confidence_flag(zero_share: float, cohort_size: int) -> int:
    """Returns 1 if zero_share >= 0.30 or cohort_size < MIN_COHORT_SIZE (25), else 0."""
    return 1 if (zero_share >= 0.30 or cohort_size < MIN_COHORT_SIZE) else 0


def _ensure_role_gk_columns(conn: sqlite3.Connection) -> None:
    existing = {r[1] for r in conn.execute("PRAGMA table_info(player_season_role_percentiles)").fetchall()}
    for col in GK_PERCENTILE_COLUMNS:
        if col not in existing:
            conn.execute(f"ALTER TABLE player_season_role_percentiles ADD COLUMN {col} REAL DEFAULT NULL")


def _extract_optional_float(row_map: Any, col: str) -> Any:
    if row_map is None or col not in row_map:
        return None
    val = row_map[col]
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    return float(val)


def compute_and_store_role_percentiles(conn: sqlite3.Connection) -> None:
    """
    Compute percentiles within tactical role cohorts and populate:
    1. player_season_role_percentiles (copying GK columns for fallback Goalkeeper rows)
    2. role_metric_quality (bounded delete on ALL_STATS + cleanup of inactive roles)
    """
    if not isinstance(conn, sqlite3.Connection):
        return

    logger.info("Computing player season tactical role percentiles...")
    init_roles_schema(conn)
    _ensure_role_gk_columns(conn)
    refresh_player_role_groups(conn)

    query = """
        SELECT 
            pss.player_id, 
            p.position_group,
            prg.role_group,
            pss.minutes_played,
            pss.goals, pss.assists, pss.key_passes, pss.successful_dribbles,
            pss.tackles, pss.interceptions, pss.saves, pss.clean_sheets,
            pss.expected_goals, pss.accurate_final_third_passes, pss.clearances,
            pss.shots_on_target, pss.aerial_duels_won,
            pss.rating, pss.accurate_passes_percentage, pss.ground_duels_won_percentage
        FROM player_season_stats pss
        JOIN players p ON pss.player_id = p.player_id
        LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
    """
    df = pd.read_sql_query(query, conn)
    if df.empty:
        logger.info("No player season stats found. Skipping role percentiles.")
        return

    for stat in ALL_STATS:
        df[stat] = df[stat].fillna(0)

    df['minutes_denom'] = df['minutes_played'].clip(lower=90)
    for stat in VOLUME_STATS:
        df[f'{stat}_p90'] = (df[stat] / df['minutes_denom']) * 90

    cur_pcts_df = pd.read_sql_query("SELECT * FROM player_season_percentiles", conn)
    cur_pcts_map = {int(row['player_id']): row for _, row in cur_pcts_df.iterrows()}

    qual_df = df[df['minutes_played'] >= MIN_QUALIFIED_MINUTES].copy()
    unqual_df = df[df['minutes_played'] < MIN_QUALIFIED_MINUTES].copy()

    pos_cohort_sizes = qual_df.groupby('position_group').size().to_dict()

    role_counts = qual_df[qual_df['role_group'].notna()].groupby('role_group').size().to_dict()
    valid_roles = {r for r, count in role_counts.items() if count >= MIN_COHORT_SIZE and r not in ('Forward', 'Goalkeeper')}

    result_records: List[Dict[str, Any]] = []
    distributions: Dict[str, Dict[str, np.ndarray]] = {}

    # 1. Qualified players in valid tactical roles (outfield -> GK columns NULL)
    for role in sorted(valid_roles):
        role_qual = qual_df[qual_df['role_group'] == role].copy()
        c_size = len(role_qual)
        distributions[role] = {}

        for stat in VOLUME_STATS:
            col = f'{stat}_p90'
            target = -role_qual[col] if col in INVERTED_METRICS else role_qual[col]
            role_qual[f'{stat}_pct'] = target.rank(pct=True) * 100
            distributions[role][stat] = role_qual[col].values

        for stat in NON_VOLUME_STATS:
            target = -role_qual[stat] if stat in INVERTED_METRICS else role_qual[stat]
            role_qual[f'{stat}_pct'] = target.rank(pct=True) * 100
            distributions[role][stat] = role_qual[stat].values

        for _, row in role_qual.iterrows():
            rec: Dict[str, Any] = {
                'player_id': int(row['player_id']),
                'role_group': role,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                rec[f'{stat}_pct'] = float(row[f'{stat}_pct'])
            for gk_col in GK_PERCENTILE_COLUMNS:
                rec[gk_col] = None
            result_records.append(rec)

    # 2. Qualified fallback players (role is None, or Forward/Goalkeeper -> copy from psp incl. GK cols)
    fallback_qual = qual_df[~qual_df['role_group'].isin(valid_roles)].copy()
    for _, row in fallback_qual.iterrows():
        pid = int(row['player_id'])
        pos = row['position_group']
        c_size = pos_cohort_sizes.get(pos, 0)
        cur_pct = cur_pcts_map.get(pid)
        rec = {
            'player_id': pid,
            'role_group': None,
            'cohort_size': c_size,
        }
        for stat in ALL_STATS:
            rec[f'{stat}_pct'] = float(cur_pct[f'{stat}_pct']) if cur_pct is not None else 50.0
        for gk_col in GK_PERCENTILE_COLUMNS:
            rec[gk_col] = _extract_optional_float(cur_pct, gk_col) if pos == 'Goalkeeper' else None
        result_records.append(rec)

    # 3. Unqualified players (< 450 min)
    for _, row in unqual_df.iterrows():
        pid = int(row['player_id'])
        role = row['role_group']
        pos = row['position_group']
        cur_pct = cur_pcts_map.get(pid)

        if role in distributions:
            c_size = len(distributions[role][ALL_STATS[0]])
            rec = {
                'player_id': pid,
                'role_group': role,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                col = f'{stat}_p90' if stat in VOLUME_STATS else stat
                dist = distributions[role][stat]
                if col in INVERTED_METRICS:
                    pct = stats.percentileofscore(-dist, -float(row[col]), kind='weak')
                else:
                    pct = stats.percentileofscore(dist, float(row[col]), kind='weak')
                rec[f'{stat}_pct'] = float(pct)
            for gk_col in GK_PERCENTILE_COLUMNS:
                rec[gk_col] = None
        else:
            c_size = pos_cohort_sizes.get(pos, 0)
            rec = {
                'player_id': pid,
                'role_group': None,
                'cohort_size': c_size,
            }
            for stat in ALL_STATS:
                rec[f'{stat}_pct'] = float(cur_pct[f'{stat}_pct']) if cur_pct is not None else 50.0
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

    stat_placeholders = ", ".join(["?"] * len(ALL_STATS))
    cursor.execute(
        f"DELETE FROM role_metric_quality WHERE metric IN ({stat_placeholders})",
        tuple(ALL_STATS),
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
        c_size = len(sub)
        for stat in ALL_STATS:
            col = f'{stat}_p90' if stat in VOLUME_STATS else stat
            zero_share = float((sub[col] == 0).mean())
            tie_share = float(sub[col].duplicated(keep=False).mean())
            low_conf = compute_low_confidence_flag(zero_share, c_size)
            quality_records.append((role, stat, c_size, round(zero_share, 4), round(tie_share, 4), low_conf))

    for pos in sorted(pos_cohort_sizes.keys()):
        sub = qual_df[qual_df['position_group'] == pos]
        c_size = len(sub)
        for stat in ALL_STATS:
            col = f'{stat}_p90' if stat in VOLUME_STATS else stat
            zero_share = float((sub[col] == 0).mean())
            tie_share = float(sub[col].duplicated(keep=False).mean())
            low_conf = compute_low_confidence_flag(zero_share, c_size)
            quality_records.append((pos, stat, c_size, round(zero_share, 4), round(tie_share, 4), low_conf))

    upsert_quality_sql = """
        INSERT OR REPLACE INTO role_metric_quality (role_group, metric, cohort_size, zero_share, tie_share, low_confidence)
        VALUES (?, ?, ?, ?, ?, ?);
    """
    cursor.executemany(upsert_quality_sql, quality_records)

    conn.commit()
    logger.info(f"Stored role percentiles for {len(result_records)} players and {len(quality_records)} metric quality entries.")
