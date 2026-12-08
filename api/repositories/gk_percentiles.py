"""Batch-aligned Goalkeeper percentile resolver for `api/repositories/gk_repo.py`.

Aligns goalkeeper profile percentiles with the unified S1D-2 batch engine
(`scraper/sources/percentile_engine.py`):
  - Prefers precalculated S1D-2 rows in `player_season_percentiles` /
    `player_tournament_percentiles` whenever available (0.00 divergence vs Radar/Similarity).
  - Falls back to pure-Python mid-rank `kind='mean'` scoring with strict NULL
    preservation (never returning synthetic `50.0` or `0.0`) and identical S1D-2
    minimum sample thresholds when batch percentile rows are absent.
"""

from __future__ import annotations

import math
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.tournaments import is_single_tournament

# Minimum sample thresholds aligned with scraper/sources/percentile_engine.py
GK_SAVE_PCT_MIN_SHOTS_SEASON = 15
GK_SAVE_PCT_MIN_SHOTS_TOURNAMENT = 8

GK_CLEAN_SHEETS_MIN_APPS_SEASON = 5
GK_CLEAN_SHEETS_MIN_APPS_TOURNAMENT = 3

GK_PASS_MIN_ATTEMPTS_SEASON = 150
GK_PASS_MIN_ATTEMPTS_TOURNAMENT = 75

GK_LONG_BALL_MIN_ATTEMPTS_SEASON = 30
GK_LONG_BALL_MIN_ATTEMPTS_TOURNAMENT = 15

GK_BATCH_PCT_COLS: Tuple[str, ...] = (
    "save_pct_pct",
    "goals_conceded_p90_pct",
    "clean_sheets_pct",
    "high_claims_pct",
    "punches_pct",
    "accurate_passes_percentage_pct",
    "accurate_long_balls_percentage_pct",
    "xt_pass_pos_pct",
    "successful_runs_out_pct",
)


def percentile_score_mean(
    value: Optional[float],
    cohort_values: Sequence[float],
    inverted: bool = False,
) -> Optional[float]:
    """Mid-rank ``kind='mean'`` percentile: ``(count_less + 0.5 * count_eq) / N * 100``.

    Returns ``None`` if ``value`` is ``None``/non-finite or if the qualified
    distribution has zero finite entries (never returns a synthetic ``50.0``).
    """
    if value is None:
        return None
    val = float(value)
    if not math.isfinite(val):
        return None
    dist = [float(v) for v in cohort_values if v is not None and math.isfinite(float(v))]
    n = len(dist)
    if n == 0:
        return None
    if inverted:
        count_less = sum(1 for v in dist if v > val)
    else:
        count_less = sum(1 for v in dist if v < val)
    count_eq = sum(1 for v in dist if v == val)
    score = ((count_less + 0.5 * count_eq) / n) * 100.0
    return max(0.0, min(100.0, score))


def fetch_gk_batch_percentiles(
    db: sqlite3.Connection,
    player_id: int,
    season_id: int,
    tournament: str,
    is_latest_season: bool,
) -> Optional[Dict[str, Optional[float]]]:
    """Read precalculated S1D-2 GK percentile row when available for the requested scope."""
    single_t = is_single_tournament(tournament)
    if not single_t and not is_latest_season:
        return None

    tbl = "player_tournament_percentiles" if single_t else "player_season_percentiles"
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (tbl,),
    ).fetchone()
    if not exists:
        return None

    tbl_cols = {r[1] for r in db.execute(f"PRAGMA table_info({tbl})").fetchall()}
    present = [c for c in GK_BATCH_PCT_COLS if c in tbl_cols]
    if not present:
        return None

    select_sql = ", ".join(present)
    if single_t:
        row = db.execute(
            f"SELECT {select_sql} FROM {tbl} WHERE player_id = ? AND season_id = ? AND tournament = ?",
            (player_id, season_id, tournament),
        ).fetchone()
    else:
        row = db.execute(
            f"SELECT {select_sql} FROM {tbl} WHERE player_id = ?",
            (player_id,),
        ).fetchone()

    if not row:
        return None

    out: Dict[str, Optional[float]] = {c: None for c in GK_BATCH_PCT_COLS}
    for c in present:
        v = row[c]
        if v is not None:
            fv = float(v)
            out[c] = fv if math.isfinite(fv) else None
    return out


def fetch_gk_attempt_totals(
    db: sqlite3.Connection,
    season_id: int,
    tournament: str = "all",
) -> Dict[int, Dict[str, Optional[float]]]:
    """Aggregate pass and long-ball attempt totals per GK for fallback threshold gating."""
    tables = {
        r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if not {"player_match_stats", "matches", "players"}.issubset(tables):
        return {}

    single_t = is_single_tournament(tournament)
    if single_t and "team_match_metrics" not in tables:
        return {}

    pms_cols = {r[1] for r in db.execute("PRAGMA table_info(player_match_stats)").fetchall()}
    pass_expr = "SUM(pms.total_passes)" if "total_passes" in pms_cols else "NULL"
    lb_expr = "SUM(pms.total_long_balls)" if "total_long_balls" in pms_cols else "NULL"

    t_clause = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    params: Tuple[Any, ...] = (season_id, season_id, tournament) if single_t else (season_id,)
    rows = db.execute(
        f"""
        SELECT pms.player_id, {pass_expr} AS total_passes, {lb_expr} AS total_long_balls
        FROM player_match_stats pms
        JOIN players p ON p.player_id = pms.player_id
        JOIN matches m ON m.match_id = pms.match_id
        WHERE p.position_group = 'Goalkeeper'
          AND m.season_id = ?
          AND m.status = 'played'
          {t_clause}
        GROUP BY pms.player_id
        """,
        params,
    ).fetchall()
    return {
        int(r["player_id"]): {
            "total_passes": float(r["total_passes"]) if r["total_passes"] is not None else None,
            "total_long_balls": float(r["total_long_balls"]) if r["total_long_balls"] is not None else None,
        }
        for r in rows
    }


def _eligible_metric_value(
    pid: int,
    metric_key: str,
    row: Dict[str, Any],
    metrics: Dict[str, Optional[float]],
    attempts: Dict[int, Dict[str, Optional[float]]],
    single_t: bool,
) -> Optional[float]:
    val = metrics.get(metric_key)
    if val is None:
        return None
    if metric_key == "save_pct":
        saves = row.get("saves")
        gc_in = row.get("goals_conceded_inside_box")
        gc_out = row.get("goals_conceded_outside_box")
        if saves is None or gc_in is None or gc_out is None:
            return None
        min_shots = GK_SAVE_PCT_MIN_SHOTS_TOURNAMENT if single_t else GK_SAVE_PCT_MIN_SHOTS_SEASON
        return val if (int(saves) + int(gc_in) + int(gc_out)) >= min_shots else None
    if metric_key == "clean_sheets_pct":
        apps = row.get("appearances")
        min_apps = GK_CLEAN_SHEETS_MIN_APPS_TOURNAMENT if single_t else GK_CLEAN_SHEETS_MIN_APPS_SEASON
        return val if (apps is not None and int(apps) >= min_apps) else None
    if metric_key == "pass_accuracy_pct":
        tot = attempts.get(pid, {}).get("total_passes")
        min_att = GK_PASS_MIN_ATTEMPTS_TOURNAMENT if single_t else GK_PASS_MIN_ATTEMPTS_SEASON
        return val if (tot is not None and tot >= min_att) else None
    if metric_key == "long_balls_pct":
        tot = attempts.get(pid, {}).get("total_long_balls")
        min_att = GK_LONG_BALL_MIN_ATTEMPTS_TOURNAMENT if single_t else GK_LONG_BALL_MIN_ATTEMPTS_SEASON
        return val if (tot is not None and tot >= min_att) else None
    return val


def resolve_gk_profile_percentiles(
    db: sqlite3.Connection,
    player_id: int,
    season_id: int,
    tournament: str,
    is_latest_season: bool,
    all_gks: Dict[int, Dict[str, Any]],
    metrics_by_gk: Dict[int, Dict[str, Optional[float]]],
    qualified_ids: Sequence[int],
) -> Dict[str, Optional[float]]:
    """Resolve all 10 GK profile percentiles aligned with S1D-2 batch rules."""
    sweep_dist: List[float] = [
        metrics_by_gk[pid]["sweeper_actions_p90"]  # type: ignore[misc]
        for pid in qualified_ids
        if metrics_by_gk[pid]["sweeper_actions_p90"] is not None
    ]
    p_sweep = percentile_score_mean(metrics_by_gk[player_id]["sweeper_actions_p90"], sweep_dist)

    batch = fetch_gk_batch_percentiles(db, player_id, season_id, tournament, is_latest_season)
    if batch is not None:
        return {
            "save_pct": batch["save_pct_pct"],
            "goals_conceded_p90": batch["goals_conceded_p90_pct"],
            "clean_sheets_pct": batch["clean_sheets_pct"],
            "high_claims_p90": batch["high_claims_pct"],
            "punches_p90": batch["punches_pct"],
            "pass_accuracy_pct": batch["accurate_passes_percentage_pct"],
            "long_balls_pct": batch["accurate_long_balls_percentage_pct"],
            "xt_pass_p90": batch["xt_pass_pos_pct"],
            "runs_out_p90": batch["successful_runs_out_pct"],
            "sweeper_actions_p90": p_sweep,
        }

    single_t = is_single_tournament(tournament)
    attempts = fetch_gk_attempt_totals(db, season_id, tournament)

    fallback_specs: Tuple[Tuple[str, str, bool], ...] = (
        ("save_pct", "save_pct", False),
        ("goals_conceded_p90", "goals_conceded_p90", True),
        ("clean_sheets_pct", "clean_sheets_pct", False),
        ("high_claims_p90", "high_claims_p90", False),
        ("punches_p90", "punches_p90", False),
        ("pass_accuracy_pct", "pass_accuracy_pct", False),
        ("long_balls_pct", "long_balls_pct", False),
        ("xt_pass_p90", "xt_pass_p90", False),
        ("runs_out_p90", "successful_runs_out_p90", False),
    )

    resolved: Dict[str, Optional[float]] = {"sweeper_actions_p90": p_sweep}
    target_row = all_gks[player_id]
    target_metrics = metrics_by_gk[player_id]

    for out_key, src_key, inv in fallback_specs:
        cohort_vals: List[float] = []
        for pid in qualified_ids:
            v = _eligible_metric_value(pid, src_key, all_gks[pid], metrics_by_gk[pid], attempts, single_t)
            if v is not None:
                cohort_vals.append(v)
        target_val = _eligible_metric_value(player_id, src_key, target_row, target_metrics, attempts, single_t)
        resolved[out_key] = percentile_score_mean(target_val, cohort_vals, inverted=inv)

    return resolved
