"""Tournament-level position-group and tactical role-group percentile computation.

Computes ``player_tournament_percentiles`` and ``player_tournament_role_percentiles``
for a given ``(season_id, tournament)`` using a proportionally scaled qualification
minute threshold:

    min_minutes = round(450 * tournament_matches / total_season_matches)
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats

from api.core.roles import MIN_COHORT_SIZE, MIN_QUALIFIED_MINUTES
from .gk_metrics import GK_PERCENTILE_COLUMNS, INVERTED_METRICS
from .percentiles import GK_EXTRA_METRICS, NON_VOLUME_STATS, VOLUME_STATS

XT_METRICS: Tuple[str, ...] = ("xt_total_pos", "xt_pass_pos", "xt_carry_pos")
EXCLUDED_ROLE_GROUPS: Tuple[str, ...] = ("Forward", "Goalkeeper")

PCT_METRIC_COLUMNS: List[str] = (
    [f"{s}_pct" for s in VOLUME_STATS + NON_VOLUME_STATS]
    + [f"{m}_pct" for m in XT_METRICS]
    + list(GK_PERCENTILE_COLUMNS)
)


def _rank_series(series: pd.Series, inverted: bool = False) -> pd.Series:
    target = -series if inverted else series
    return target.rank(pct=True) * 100.0


def _score_unqualified(dist: np.ndarray, value: float, inverted: bool = False) -> float:
    if inverted:
        return float(stats.percentileofscore(-dist, -value, kind="weak"))
    return float(stats.percentileofscore(dist, value, kind="weak"))


def compute_and_store_tournament_percentiles(
    conn: sqlite3.Connection,
    season_id: int,
    tournament: str,
    tourney_matches: int,
    total_season_matches: int,
) -> Dict[str, Any]:
    """Compute position-group & role-group percentiles for ``(season_id, tournament)``."""
    conn.execute(
        "DELETE FROM player_tournament_percentiles WHERE season_id = ? AND tournament = ?",
        (season_id, tournament),
    )
    conn.execute(
        "DELETE FROM player_tournament_role_percentiles WHERE season_id = ? AND tournament = ?",
        (season_id, tournament),
    )

    min_minutes = max(
        90,
        int(round(MIN_QUALIFIED_MINUTES * float(tourney_matches) / float(total_season_matches))),
    )

    query = """
        SELECT
            pts.player_id,
            p.position_group,
            prg.role_group,
            pts.appearances,
            pts.minutes_played,
            pts.goals, pts.assists, pts.key_passes, pts.successful_dribbles,
            pts.tackles, pts.interceptions, pts.saves, pts.clean_sheets,
            pts.expected_goals, pts.accurate_final_third_passes, pts.clearances,
            pts.shots_on_target, pts.aerial_duels_won,
            pts.rating, pts.accurate_passes_percentage, pts.ground_duels_won_percentage,
            pts.goals_conceded_inside_box, pts.goals_conceded_outside_box,
            pts.high_claims, pts.successful_runs_out, pts.punches,
            pts.accurate_long_balls_percentage,
            COALESCE(ptx.xt_total_pos, 0.0) AS xt_total_pos,
            COALESCE(ptx.xt_pass_pos, 0.0) AS xt_pass_pos,
            COALESCE(ptx.xt_carry_pos, 0.0) AS xt_carry_pos
        FROM player_tournament_stats pts
        JOIN players p ON p.player_id = pts.player_id
        LEFT JOIN player_role_groups prg ON prg.player_id = pts.player_id
        LEFT JOIN player_tournament_xt ptx
               ON ptx.player_id = pts.player_id
              AND ptx.season_id = pts.season_id
              AND ptx.tournament = pts.tournament
        WHERE pts.season_id = ? AND pts.tournament = ?
        ORDER BY pts.player_id ASC
    """
    df = pd.read_sql_query(query, conn, params=(season_id, tournament))
    if df.empty:
        return {"min_minutes": min_minutes, "total_players": 0}

    num_cols = [c for c in df.columns if c not in ("player_id", "position_group", "role_group")]
    for c in num_cols:
        df[c] = df[c].fillna(0.0)

    df["minutes_denom"] = df["minutes_played"].clip(lower=90.0)
    for stat in VOLUME_STATS:
        df[f"{stat}_p90"] = (df[stat] / df["minutes_denom"]) * 90.0
    for m in XT_METRICS:
        df[f"{m}_p90"] = (df[m] / df["minutes_denom"]) * 90.0

    gc_total = df["goals_conceded_inside_box"] + df["goals_conceded_outside_box"]
    save_denom = df["saves"] + gc_total
    df["save_pct"] = np.where(save_denom > 0, (df["saves"] / save_denom) * 100.0, 0.0)
    df["goals_conceded_p90"] = (gc_total / df["minutes_denom"]) * 90.0
    df["clean_sheets_rate"] = np.where(
        df["appearances"] > 0, (df["clean_sheets"] / df["appearances"]) * 100.0, 0.0
    )
    df["high_claims_p90"] = (df["high_claims"] / df["minutes_denom"]) * 90.0
    df["successful_runs_out_p90"] = (df["successful_runs_out"] / df["minutes_denom"]) * 90.0
    df["punches_p90"] = (df["punches"] / df["minutes_denom"]) * 90.0

    base_metrics = [(f"{s}_p90", f"{s}_pct") for s in VOLUME_STATS] + [
        (s, f"{s}_pct") for s in NON_VOLUME_STATS
    ]

    qual_df = df[df["minutes_played"] >= min_minutes].copy()
    unqual_df = df[df["minutes_played"] < min_minutes].copy()

    # A. Position-group percentiles (player_tournament_percentiles)
    pos_dists: Dict[str, Dict[str, Tuple[np.ndarray, bool]]] = {}
    pos_cohort_sizes: Dict[str, int] = {}
    pos_pct_by_pid: Dict[int, Dict[str, Optional[float]]] = {}

    for pos in sorted(df["position_group"].dropna().unique()):
        pos_qual = qual_df[qual_df["position_group"] == pos].copy()
        pos_cohort_sizes[pos] = len(pos_qual)
        if pos_qual.empty:
            continue
        is_gk = pos == "Goalkeeper"
        pos_dists[pos] = {}

        for src_col, out_col in base_metrics:
            actual_src = "clean_sheets_rate" if (is_gk and src_col == "clean_sheets_p90") else src_col
            inv = actual_src in INVERTED_METRICS
            pos_qual[out_col] = _rank_series(pos_qual[actual_src], inverted=inv)
            pos_dists[pos][out_col] = (pos_qual[actual_src].values.astype(float), inv)

        for m in XT_METRICS:
            arr = pos_qual[f"{m}_p90"].values.astype(float)
            pos_dists[pos][f"{m}_pct"] = (arr, False)
            pos_qual[f"{m}_pct"] = [
                float(stats.percentileofscore(arr, float(v), kind="weak")) for v in arr
            ]

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                inv = src_col in INVERTED_METRICS
                pos_qual[out_col] = _rank_series(pos_qual[src_col], inverted=inv)
                pos_dists[pos][out_col] = (pos_qual[src_col].values.astype(float), inv)
        else:
            for _, out_col in GK_EXTRA_METRICS:
                pos_qual[out_col] = None

        for _, row in pos_qual.iterrows():
            pid = int(row["player_id"])
            pos_pct_by_pid[pid] = {
                col: (None if pd.isna(row[col]) else float(row[col]))
                for col in PCT_METRIC_COLUMNS
            }

    for _, row in unqual_df.iterrows():
        pid = int(row["player_id"])
        pos = row["position_group"]
        is_gk = pos == "Goalkeeper"
        rec: Dict[str, Optional[float]] = {}
        dists = pos_dists.get(pos, {})

        for src_col, out_col in base_metrics:
            actual_src = "clean_sheets_rate" if (is_gk and src_col == "clean_sheets_p90") else src_col
            if out_col in dists and len(dists[out_col][0]) > 0:
                arr, inv = dists[out_col]
                rec[out_col] = _score_unqualified(arr, float(row[actual_src]), inverted=inv)
            else:
                rec[out_col] = 50.0

        for m in XT_METRICS:
            out_col = f"{m}_pct"
            if out_col in dists and len(dists[out_col][0]) > 0:
                rec[out_col] = float(
                    stats.percentileofscore(dists[out_col][0], float(row[f"{m}_p90"]), kind="weak")
                )
            else:
                rec[out_col] = 50.0

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                if out_col in dists and len(dists[out_col][0]) > 0:
                    arr, inv = dists[out_col]
                    rec[out_col] = _score_unqualified(arr, float(row[src_col]), inverted=inv)
                else:
                    rec[out_col] = 50.0
        else:
            for _, out_col in GK_EXTRA_METRICS:
                rec[out_col] = None

        pos_pct_by_pid[pid] = rec

    ptp_cols = ["player_id", "season_id", "tournament"] + PCT_METRIC_COLUMNS
    ptp_tuples = [
        (pid, season_id, tournament) + tuple(pos_pct_by_pid[pid][c] for c in PCT_METRIC_COLUMNS)
        for pid in sorted(pos_pct_by_pid.keys())
    ]
    conn.executemany(
        f"INSERT INTO player_tournament_percentiles ({', '.join(ptp_cols)}) "
        f"VALUES ({', '.join('?' for _ in ptp_cols)})",
        ptp_tuples,
    )

    # B. Tactical role-group percentiles (player_tournament_role_percentiles)
    role_counts = qual_df[qual_df["role_group"].notna()].groupby("role_group").size().to_dict()
    valid_roles = {
        r
        for r, cnt in role_counts.items()
        if cnt >= MIN_COHORT_SIZE and r not in EXCLUDED_ROLE_GROUPS
    }

    role_dists: Dict[str, Dict[str, Tuple[np.ndarray, bool]]] = {}
    role_rows_map: Dict[int, Tuple[Optional[str], int, Dict[str, Optional[float]]]] = {}

    for role in sorted(valid_roles):
        r_qual = qual_df[qual_df["role_group"] == role].copy()
        c_size = len(r_qual)
        role_dists[role] = {}

        for src_col, out_col in base_metrics:
            inv = src_col in INVERTED_METRICS
            r_qual[out_col] = _rank_series(r_qual[src_col], inverted=inv)
            role_dists[role][out_col] = (r_qual[src_col].values.astype(float), inv)

        for m in XT_METRICS:
            arr = r_qual[f"{m}_p90"].values.astype(float)
            role_dists[role][f"{m}_pct"] = (arr, False)
            r_qual[f"{m}_pct"] = [
                float(stats.percentileofscore(arr, float(v), kind="weak")) for v in arr
            ]

        for _, row in r_qual.iterrows():
            pid = int(row["player_id"])
            vals: Dict[str, Optional[float]] = {
                out_col: float(row[out_col]) for _, out_col in base_metrics
            }
            for m in XT_METRICS:
                vals[f"{m}_pct"] = float(row[f"{m}_pct"])
            for gk_col in GK_PERCENTILE_COLUMNS:
                vals[gk_col] = None
            role_rows_map[pid] = (role, c_size, vals)

    for _, row in df.iterrows():
        pid = int(row["player_id"])
        if pid in role_rows_map:
            continue
        role = row["role_group"]
        pos = row["position_group"]
        if role in role_dists:
            dists = role_dists[role]
            c_size = len(dists[base_metrics[0][1]][0])
            vals = {}
            for src_col, out_col in base_metrics:
                arr, inv = dists[out_col]
                vals[out_col] = _score_unqualified(arr, float(row[src_col]), inverted=inv)
            for m in XT_METRICS:
                arr, _ = dists[f"{m}_pct"]
                vals[f"{m}_pct"] = float(
                    stats.percentileofscore(arr, float(row[f"{m}_p90"]), kind="weak")
                )
            for gk_col in GK_PERCENTILE_COLUMNS:
                vals[gk_col] = None
            role_rows_map[pid] = (role, c_size, vals)
        else:
            c_size = int(pos_cohort_sizes.get(pos, 0))
            fallback_vals = dict(pos_pct_by_pid[pid])
            if pos != "Goalkeeper":
                for gk_col in GK_PERCENTILE_COLUMNS:
                    fallback_vals[gk_col] = None
            role_rows_map[pid] = (None, c_size, fallback_vals)

    ptrp_cols = ["player_id", "season_id", "tournament", "role_group", "cohort_size"] + PCT_METRIC_COLUMNS
    ptrp_tuples = [
        (pid, season_id, tournament, rg, csize) + tuple(vals[c] for c in PCT_METRIC_COLUMNS)
        for pid, (rg, csize, vals) in sorted(role_rows_map.items())
    ]
    conn.executemany(
        f"INSERT INTO player_tournament_role_percentiles ({', '.join(ptrp_cols)}) "
        f"VALUES ({', '.join('?' for _ in ptrp_cols)})",
        ptrp_tuples,
    )

    gk_total = int((df["position_group"] == "Goalkeeper").sum())
    gk_qual = int(pos_cohort_sizes.get("Goalkeeper", 0))
    of_total = int((df["position_group"] != "Goalkeeper").sum())
    of_qual = int(sum(v for k, v in pos_cohort_sizes.items() if k != "Goalkeeper"))

    return {
        "tournament": tournament,
        "matches": tourney_matches,
        "min_minutes": min_minutes,
        "gk_qualified": gk_qual,
        "gk_total": gk_total,
        "outfield_qualified": of_qual,
        "outfield_total": of_total,
        "position_cohorts": pos_cohort_sizes,
        "valid_role_cohorts": {r: int(role_counts[r]) for r in sorted(valid_roles)},
        "fallback_roles_below_25": {
            r: int(cnt)
            for r, cnt in sorted(role_counts.items())
            if r not in EXCLUDED_ROLE_GROUPS and cnt < MIN_COHORT_SIZE
        },
    }
