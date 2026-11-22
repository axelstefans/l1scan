import logging
import sqlite3
import numpy as np
import pandas as pd
from scipy import stats

from .gk_metrics import (
    GK_PERCENTILE_COLUMNS,
    INVERTED_METRICS,
    compute_and_store_gk_clean_sheets,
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


def _rank_series(series: pd.Series, inverted: bool = False) -> pd.Series:
    """Compute 0..100 percentile rank; negates values when lower is better."""
    target = -series if inverted else series
    return target.rank(pct=True) * 100.0


def _score_unqualified(dist: np.ndarray, value: float, inverted: bool = False) -> float:
    """Evaluate an unqualified player against the qualified cohort distribution."""
    if inverted:
        return float(stats.percentileofscore(-dist, -value, kind='weak'))
    return float(stats.percentileofscore(dist, value, kind='weak'))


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

    df = df.fillna(0)
    df['minutes_denom'] = df['minutes_played'].clip(lower=90)

    for stat in VOLUME_STATS:
        df[f'{stat}_p90'] = (df[stat] / df['minutes_denom']) * 90.0

    # Derived GK-specific inputs
    gc_total = df['goals_conceded_inside_box'] + df['goals_conceded_outside_box']
    save_denom = df['saves'] + gc_total
    df['save_pct'] = np.where(save_denom > 0, (df['saves'] / save_denom) * 100.0, 0.0)
    df['goals_conceded_p90'] = (gc_total / df['minutes_denom']) * 90.0
    df['clean_sheets_rate'] = np.where(df['appearances'] > 0, (df['clean_sheets'] / df['appearances']) * 100.0, 0.0)
    df['high_claims_p90'] = (df['high_claims'] / df['minutes_denom']) * 90.0
    df['successful_runs_out_p90'] = (df['successful_runs_out'] / df['minutes_denom']) * 90.0
    df['punches_p90'] = (df['punches'] / df['minutes_denom']) * 90.0

    metrics_to_rank = [f'{stat}_p90' for stat in VOLUME_STATS] + NON_VOLUME_STATS
    column_mapping = {f'{s}_p90_pct': f'{s}_pct' for s in VOLUME_STATS}
    for s in NON_VOLUME_STATS:
        column_mapping[f'{s}_pct'] = f'{s}_pct'

    qualified_df = df[df['minutes_played'] >= 450].copy()
    unqualified_df = df[df['minutes_played'] < 450].copy()

    result_records = []
    distributions = {}

    for pos_group in df['position_group'].unique():
        pos_qual = qualified_df[qualified_df['position_group'] == pos_group].copy()
        if len(pos_qual) == 0:
            continue

        distributions[pos_group] = {}
        is_gk = (pos_group == 'Goalkeeper')

        for metric in metrics_to_rank:
            src_col = 'clean_sheets_rate' if (is_gk and metric == 'clean_sheets_p90') else metric
            inv = src_col in INVERTED_METRICS
            pos_qual[f'{metric}_pct'] = _rank_series(pos_qual[src_col], inverted=inv)
            distributions[pos_group][metric] = (pos_qual[src_col].values, inv)

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                inv = src_col in INVERTED_METRICS
                pos_qual[out_col] = _rank_series(pos_qual[src_col], inverted=inv)
                distributions[pos_group][out_col] = (pos_qual[src_col].values, inv)
        else:
            for _, out_col in GK_EXTRA_METRICS:
                pos_qual[out_col] = None

        result_records.extend(pos_qual.to_dict('records'))

    for _, row in unqualified_df.iterrows():
        pos = row['position_group']
        is_gk = (pos == 'Goalkeeper')
        rec = row.to_dict()

        for metric in metrics_to_rank:
            src_col = 'clean_sheets_rate' if (is_gk and metric == 'clean_sheets_p90') else metric
            if pos in distributions and metric in distributions[pos] and len(distributions[pos][metric][0]) > 0:
                dist_vals, inv = distributions[pos][metric]
                pct = _score_unqualified(dist_vals, float(row[src_col]), inverted=inv)
            else:
                pct = 50.0
            rec[f'{metric}_pct'] = pct

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                if pos in distributions and out_col in distributions[pos] and len(distributions[pos][out_col][0]) > 0:
                    dist_vals, inv = distributions[pos][out_col]
                    rec[out_col] = _score_unqualified(dist_vals, float(row[src_col]), inverted=inv)
                else:
                    rec[out_col] = 50.0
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

    def _clean_val(val):
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return None
        return val

    data_tuples = [tuple(_clean_val(rec[col]) for col in cols_to_keep) for rec in records]
    cursor.executemany(sql, data_tuples)
    conn.commit()
    logger.info(f"Computed and stored percentiles for {len(records)} players.")
