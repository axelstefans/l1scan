import logging
import sqlite3
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from api.core.roles import MIN_QUALIFIED_MINUTES
from .gk_metrics import (
    GK_PERCENTILE_COLUMNS,
    INVERTED_METRICS,
    compute_and_store_gk_clean_sheets,
)
from .percentile_engine import (
    GK_CLEAN_SHEETS_MIN_APPS_SEASON,
    GK_SAVE_PCT_MIN_SHOTS_SEASON,
    apply_percentage_attempt_thresholds,
    clean_optional_float,
    coerce_numeric_columns,
    compute_gk_derived_columns,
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

# Mapping of (source column on df, output percentile column) for Goalkeepers only
GK_EXTRA_METRICS = [
    ('save_pct', 'save_pct_pct'),
    ('goals_conceded_p90', 'goals_conceded_p90_pct'),
    ('high_claims_p90', 'high_claims_pct'),
    ('successful_runs_out_p90', 'successful_runs_out_pct'),
    ('punches_p90', 'punches_pct'),
    ('accurate_long_balls_percentage', 'accurate_long_balls_percentage_pct'),
]


def _ensure_percentile_columns(conn: sqlite3.Connection, required_cols: list) -> None:
    """Ensure all expected percentile columns exist when invoked on fresh/test databases."""
    existing = {r[1] for r in conn.execute("PRAGMA table_info(player_season_percentiles)").fetchall()}
    for col in required_cols:
        if col != 'player_id' and col not in existing:
            conn.execute(f"ALTER TABLE player_season_percentiles ADD COLUMN {col} REAL DEFAULT NULL")


def compute_and_store_percentiles(conn: sqlite3.Connection):
    logger.info("Computing player season percentiles...")

    # Derive deterministic clean_sheets for goalkeepers before computing rates/percentiles
    compute_and_store_gk_clean_sheets(conn)
    _ensure_percentile_columns(
        conn,
        [f'{s}_pct' for s in VOLUME_STATS + NON_VOLUME_STATS] + GK_PERCENTILE_COLUMNS,
    )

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
            pss.minutes_played,
            pss.goals, pss.assists, pss.key_passes, pss.successful_dribbles,
            pss.tackles, pss.interceptions, pss.saves, pss.clean_sheets,
            pss.expected_goals, pss.accurate_final_third_passes, pss.clearances,
            pss.shots_on_target, pss.aerial_duels_won,
            pss.rating, pss.accurate_passes_percentage, pss.ground_duels_won_percentage,
            {opt_select}
        FROM player_season_stats pss
        JOIN players p ON pss.player_id = p.player_id
    """
    df = pd.read_sql_query(query, conn)

    if df.empty:
        logger.info("No player season stats found. Skipping percentiles.")
        return

    numeric_cols = [c for c in df.columns if c not in ('player_id', 'position_group')]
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

    # Enforce attempt minimums for percentage stats (aligned with ranking_repo.py)
    season_id = resolve_active_season_id(conn)
    attempts_df = fetch_attempt_totals(conn, season_id=season_id, tournament=None)
    apply_percentage_attempt_thresholds(df, attempts_df, is_tournament=False)

    # Derived GK-specific inputs preserving NULLs and enforcing sample minimums
    compute_gk_derived_columns(
        df,
        min_shots_faced=GK_SAVE_PCT_MIN_SHOTS_SEASON,
        min_appearances=GK_CLEAN_SHEETS_MIN_APPS_SEASON,
    )

    metrics_to_rank = [f'{stat}_p90' for stat in VOLUME_STATS] + NON_VOLUME_STATS
    column_mapping = {f'{s}_p90_pct': f'{s}_pct' for s in VOLUME_STATS}
    for s in NON_VOLUME_STATS:
        column_mapping[f'{s}_pct'] = f'{s}_pct'

    qual_mask = df['minutes_played'].notna() & (df['minutes_played'] >= float(MIN_QUALIFIED_MINUTES))
    qualified_df = df[qual_mask].copy()
    unqualified_df = df[~qual_mask].copy()

    result_records: List[Dict[str, Optional[float]]] = []
    distributions: Dict[str, Dict[str, Tuple[np.ndarray, bool]]] = {}

    for pos_group in sorted(df['position_group'].dropna().unique()):
        pos_qual = qualified_df[qualified_df['position_group'] == pos_group].copy()
        if pos_qual.empty:
            continue

        distributions[pos_group] = {}
        is_gk = (pos_group == 'Goalkeeper')

        for metric in metrics_to_rank:
            src_col = 'clean_sheets_rate' if (is_gk and metric == 'clean_sheets_p90') else metric
            inv = src_col in INVERTED_METRICS
            dist_vals = extract_valid_distribution(pos_qual[src_col])
            distributions[pos_group][metric] = (dist_vals, inv)
            pos_qual[f'{metric}_pct'] = score_series_against_dist(pos_qual[src_col], dist_vals, inverted=inv)

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                inv = src_col in INVERTED_METRICS
                dist_vals = extract_valid_distribution(pos_qual[src_col])
                distributions[pos_group][out_col] = (dist_vals, inv)
                pos_qual[out_col] = score_series_against_dist(pos_qual[src_col], dist_vals, inverted=inv)
        else:
            for _, out_col in GK_EXTRA_METRICS:
                pos_qual[out_col] = None

        result_records.extend(pos_qual.to_dict('records'))

    # Qualified players with NULL position_group -> emit NULL percentiles (never drop or coerce to 50.0)
    null_pos_qual = qualified_df[qualified_df['position_group'].isna()]
    for _, row in null_pos_qual.iterrows():
        rec = row.to_dict()
        for metric in metrics_to_rank:
            rec[f'{metric}_pct'] = None
        for _, out_col in GK_EXTRA_METRICS:
            rec[out_col] = None
        result_records.append(rec)

    for _, row in unqualified_df.iterrows():
        pos = row['position_group']
        is_gk = (pos == 'Goalkeeper')
        rec = row.to_dict()
        pos_dists = distributions.get(pos) if pd.notna(pos) else None

        for metric in metrics_to_rank:
            src_col = 'clean_sheets_rate' if (is_gk and metric == 'clean_sheets_p90') else metric
            if pos_dists is not None and metric in pos_dists:
                dist_vals, inv = pos_dists[metric]
                pct = compute_percentile_mean(dist_vals, row[src_col], inverted=inv)
            else:
                pct = None
            rec[f'{metric}_pct'] = pct

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                if pos_dists is not None and out_col in pos_dists:
                    dist_vals, inv = pos_dists[out_col]
                    rec[out_col] = compute_percentile_mean(dist_vals, row[src_col], inverted=inv)
                else:
                    rec[out_col] = None
        else:
            for _, out_col in GK_EXTRA_METRICS:
                rec[out_col] = None

        result_records.append(rec)

    if not result_records:
        return

    final_df = pd.DataFrame(result_records)
    final_df = final_df.rename(columns=column_mapping)
    cols_to_keep = ['player_id'] + list(column_mapping.values()) + GK_PERCENTILE_COLUMNS
    final_df = final_df[cols_to_keep]

    records = final_df.to_dict('records')
    cursor = conn.cursor()

    columns = ", ".join(cols_to_keep)
    placeholders = ", ".join(["?"] * len(cols_to_keep))
    updates = ", ".join([f"{col} = excluded.{col}" for col in cols_to_keep if col != 'player_id'])

    sql = f"""
        INSERT INTO player_season_percentiles ({columns})
        VALUES ({placeholders})
        ON CONFLICT(player_id) DO UPDATE SET
        {updates}
    """

    data_tuples = [
        (int(rec['player_id']),) + tuple(clean_optional_float(rec[col]) for col in cols_to_keep[1:])
        for rec in records
    ]
    cursor.executemany(sql, data_tuples)
    conn.commit()
    logger.info(f"Computed and stored percentiles for {len(records)} players.")
