"""Tournament-level position-group and tactical role-group percentile computation.

Computes ``player_tournament_percentiles`` and ``player_tournament_role_percentiles``
for a given ``(season_id, tournament)`` using:
  - Unified mid-rank ``kind='mean'`` percentiles without ``fillna(0)`` (ML-03, ML-17)
  - Direct ``ptx.xt_*_p90`` and ``ptx.minutes_played`` qualification for xT (ML-05)
  - Tournament-scoped tactical roles from ``player_tournament_role_groups`` with
    ``MIN_COHORT_SIZE = 25`` fallback to ``position_group`` (ML-10)
  - Proportional attempt & GK sample thresholds aligned with ``ranking_repo.py`` (ML-07)
"""

from __future__ import annotations

import math
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from api.core.roles import (
    MIN_COHORT_SIZE,
    MIN_QUALIFIED_MINUTES,
    refresh_player_tournament_role_groups,
)
from .gk_metrics import GK_PERCENTILE_COLUMNS, INVERTED_METRICS
from .percentile_engine import (
    GK_SAVE_PCT_MIN_SHOTS_TOURNAMENT,
    apply_percentage_attempt_thresholds,
    coerce_numeric_columns,
    compute_gk_derived_columns,
    compute_minutes_denom,
    compute_percentile_mean,
    extract_valid_distribution,
    fetch_attempt_totals,
)
from .percentiles import GK_EXTRA_METRICS, NON_VOLUME_STATS, VOLUME_STATS

XT_METRICS: Tuple[str, ...] = ("xt_total_pos", "xt_pass_pos", "xt_carry_pos")
EXCLUDED_ROLE_GROUPS: Tuple[str, ...] = ("Forward", "Goalkeeper")

PCT_METRIC_COLUMNS: List[str] = (
    [f"{s}_pct" for s in VOLUME_STATS + NON_VOLUME_STATS]
    + [f"{m}_pct" for m in XT_METRICS]
    + list(GK_PERCENTILE_COLUMNS)
)


def _ensure_tournament_roles_available(
    conn: sqlite3.Connection,
    season_id: int,
    tournament: str,
) -> None:
    """Populate player_tournament_role_groups if empty for (season_id, tournament) and view exists."""
    objs = {
        (r[0], r[1])
        for r in conn.execute(
            "SELECT type, name FROM sqlite_master WHERE name IN ('player_tournament_role_groups', 'player_tournament_role_groups_v')"
        ).fetchall()
    }
    if ("table", "player_tournament_role_groups") not in objs:
        return
    cnt = conn.execute(
        "SELECT COUNT(*) FROM player_tournament_role_groups WHERE season_id = ? AND tournament = ?",
        (season_id, tournament),
    ).fetchone()[0]
    if cnt == 0 and ("view", "player_tournament_role_groups_v") in objs:
        refresh_player_tournament_role_groups(conn, season_id=season_id)


def compute_and_store_tournament_percentiles(
    conn: sqlite3.Connection,
    season_id: int,
    tournament: str,
    tourney_matches: int,
    total_season_matches: int,
) -> Dict[str, Any]:
    """Compute position-group & role-group percentiles for ``(season_id, tournament)``."""
    _ensure_tournament_roles_available(conn, season_id, tournament)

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
    min_appearances = max(1, math.ceil(min_minutes / 90.0))

    has_ptrg = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'player_tournament_role_groups'"
    ).fetchone() is not None
    role_join = (
        """
        LEFT JOIN player_tournament_role_groups ptrg
               ON ptrg.player_id = pts.player_id
              AND ptrg.season_id = pts.season_id
              AND ptrg.tournament = pts.tournament
        """
        if has_ptrg
        else "LEFT JOIN player_role_groups ptrg ON ptrg.player_id = pts.player_id"
    )

    query = f"""
        SELECT
            pts.player_id,
            p.position_group,
            ptrg.role_group,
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
            ptx.minutes_played AS xt_minutes_played,
            ptx.xt_total_pos_p90,
            ptx.xt_pass_pos_p90,
            ptx.xt_carry_pos_p90
        FROM player_tournament_stats pts
        JOIN players p ON p.player_id = pts.player_id
        {role_join}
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
    coerce_numeric_columns(df, num_cols)

    df["minutes_denom"] = compute_minutes_denom(df["minutes_played"])
    mins_denom_arr = df["minutes_denom"].to_numpy(dtype=np.float64, copy=False)
    for stat in VOLUME_STATS:
        stat_arr = df[stat].to_numpy(dtype=np.float64, copy=False)
        df[f"{stat}_p90"] = np.where(
            np.isfinite(stat_arr) & np.isfinite(mins_denom_arr),
            (stat_arr / mins_denom_arr) * 90.0,
            np.nan,
        )

    attempts_df = fetch_attempt_totals(conn, season_id=season_id, tournament=tournament)
    apply_percentage_attempt_thresholds(df, attempts_df, is_tournament=True)

    compute_gk_derived_columns(
        df,
        min_shots_faced=GK_SAVE_PCT_MIN_SHOTS_TOURNAMENT,
        min_appearances=min_appearances,
    )

    base_metrics = [(f"{s}_p90", f"{s}_pct") for s in VOLUME_STATS] + [
        (s, f"{s}_pct") for s in NON_VOLUME_STATS
    ]

    qual_df = df[df["minutes_played"].notna() & (df["minutes_played"] >= float(min_minutes))].copy()
    xt_qual_df = df[
        df["xt_minutes_played"].notna() & (df["xt_minutes_played"] >= float(min_minutes))
    ].copy()

    # A. Position-group reference distributions and scoring (player_tournament_percentiles)
    pos_dists: Dict[str, Dict[str, Tuple[np.ndarray, bool]]] = {}
    pos_cohort_sizes: Dict[str, int] = {}

    for pos in sorted(df["position_group"].dropna().unique()):
        pos_qual = qual_df[qual_df["position_group"] == pos]
        pos_xt_qual = xt_qual_df[xt_qual_df["position_group"] == pos]
        pos_cohort_sizes[pos] = int(len(pos_qual))
        is_gk = pos == "Goalkeeper"
        pos_dists[pos] = {}

        if not pos_qual.empty:
            for src_col, out_col in base_metrics:
                actual_src = "clean_sheets_rate" if (is_gk and src_col == "clean_sheets_p90") else src_col
                inv = actual_src in INVERTED_METRICS
                pos_dists[pos][out_col] = (extract_valid_distribution(pos_qual[actual_src]), inv)

            if is_gk:
                for src_col, out_col in GK_EXTRA_METRICS:
                    inv = src_col in INVERTED_METRICS
                    pos_dists[pos][out_col] = (extract_valid_distribution(pos_qual[src_col]), inv)

        if not pos_xt_qual.empty:
            for m in XT_METRICS:
                pos_dists[pos][f"{m}_pct"] = (extract_valid_distribution(pos_xt_qual[f"{m}_p90"]), False)

    pos_pct_by_pid: Dict[int, Dict[str, Optional[float]]] = {}
    for _, row in df.iterrows():
        pid = int(row["player_id"])
        pos = row["position_group"]
        is_gk = pos == "Goalkeeper"
        dists = pos_dists.get(pos) if pd.notna(pos) else None
        rec: Dict[str, Optional[float]] = {}

        for src_col, out_col in base_metrics:
            actual_src = "clean_sheets_rate" if (is_gk and src_col == "clean_sheets_p90") else src_col
            if dists is not None and out_col in dists:
                arr, inv = dists[out_col]
                rec[out_col] = compute_percentile_mean(arr, row[actual_src], inverted=inv)
            else:
                rec[out_col] = None

        for m in XT_METRICS:
            out_col = f"{m}_pct"
            if dists is not None and out_col in dists:
                arr, _ = dists[out_col]
                rec[out_col] = compute_percentile_mean(arr, row[f"{m}_p90"], inverted=False)
            else:
                rec[out_col] = None

        if is_gk:
            for src_col, out_col in GK_EXTRA_METRICS:
                if dists is not None and out_col in dists:
                    arr, inv = dists[out_col]
                    rec[out_col] = compute_percentile_mean(arr, row[src_col], inverted=inv)
                else:
                    rec[out_col] = None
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
    role_xt_dists: Dict[str, Dict[str, np.ndarray]] = {}
    role_cohort_sizes: Dict[str, int] = {}

    for role in sorted(valid_roles):
        r_qual = qual_df[qual_df["role_group"] == role]
        role_cohort_sizes[role] = int(len(r_qual))
        role_dists[role] = {}

        for src_col, out_col in base_metrics:
            inv = src_col in INVERTED_METRICS
            role_dists[role][out_col] = (extract_valid_distribution(r_qual[src_col]), inv)

        r_xt_qual = xt_qual_df[xt_qual_df["role_group"] == role]
        if len(r_xt_qual) >= MIN_COHORT_SIZE:
            role_xt_dists[role] = {
                f"{m}_pct": extract_valid_distribution(r_xt_qual[f"{m}_p90"])
                for m in XT_METRICS
            }

    empty_pct_template: Dict[str, Optional[float]] = {c: None for c in PCT_METRIC_COLUMNS}
    role_rows_map: Dict[int, Tuple[Optional[str], int, Dict[str, Optional[float]]]] = {}

    for _, row in df.iterrows():
        pid = int(row["player_id"])
        role = row["role_group"]
        pos = row["position_group"]
        pos_fallback = pos_pct_by_pid.get(pid) or empty_pct_template

        if pd.notna(role) and role in role_dists:
            dists = role_dists[role]
            c_size = role_cohort_sizes[role]
            vals: Dict[str, Optional[float]] = {}
            for src_col, out_col in base_metrics:
                arr, inv = dists[out_col]
                vals[out_col] = compute_percentile_mean(arr, row[src_col], inverted=inv)

            xt_dists = role_xt_dists.get(role)
            for m in XT_METRICS:
                out_col = f"{m}_pct"
                if xt_dists is not None:
                    vals[out_col] = compute_percentile_mean(xt_dists[out_col], row[f"{m}_p90"], inverted=False)
                else:
                    vals[out_col] = pos_fallback.get(out_col)

            for gk_col in GK_PERCENTILE_COLUMNS:
                vals[gk_col] = None
            role_rows_map[pid] = (str(role), c_size, vals)
        else:
            c_size = int(pos_cohort_sizes.get(pos, 0)) if pd.notna(pos) else 0
            fallback_vals = dict(pos_fallback)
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
