"""Shared unified percentile engine (`kind='mean'`, strict NULL semantics, sample thresholds).

Centralizes percentile scoring, numeric coercion, per-90 denominator flooring,
minimum attempt / GK sample thresholds (aligned with ``api/repositories/ranking_repo.py``),
and ``role_metric_quality`` statistics across:
  - ``scraper/sources/percentiles.py``
  - ``scraper/sources/role_percentiles.py``
  - ``scraper/sources/tournament_percentiles.py``
  - ``scraper/sources/xt_percentiles.py``
"""

from __future__ import annotations

import math
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from api.core.roles import MIN_COHORT_SIZE

# Minimum sample thresholds aligned with api/repositories/ranking_repo.py
PERCENTAGE_ATTEMPT_SPECS: Dict[str, Dict[str, Any]] = {
    "accurate_passes_percentage": {
        "required_cols": ("total_passes",),
        "attempt_sql": "pms.total_passes",
        "min_attempts": 150,
        "tournament_min_attempts": 75,
    },
    "ground_duels_won_percentage": {
        "required_cols": ("ground_duels_won", "ground_duels_lost"),
        "attempt_sql": (
            "CASE WHEN pms.ground_duels_won IS NOT NULL OR pms.ground_duels_lost IS NOT NULL "
            "THEN COALESCE(pms.ground_duels_won, 0) + COALESCE(pms.ground_duels_lost, 0) "
            "ELSE NULL END"
        ),
        "min_attempts": 40,
        "tournament_min_attempts": 20,
    },
    "accurate_long_balls_percentage": {
        "required_cols": ("total_long_balls",),
        "attempt_sql": "pms.total_long_balls",
        "min_attempts": 30,
        "tournament_min_attempts": 15,
    },
}

GK_SAVE_PCT_MIN_SHOTS_SEASON = 15
GK_SAVE_PCT_MIN_SHOTS_TOURNAMENT = 8

GK_CLEAN_SHEETS_MIN_APPS_SEASON = 5
GK_CLEAN_SHEETS_MIN_APPS_TOURNAMENT = 3

# Quality thresholds for role_metric_quality
MAX_ZERO_SHARE = 0.30
MAX_TIE_SHARE = 0.90


def clean_optional_float(val: Any) -> Optional[float]:
    """Return finite Python float or None for NULL/NaN/inf/non-numeric values."""
    if val is None:
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fval):
        return None
    return fval


def extract_valid_distribution(values: Any) -> np.ndarray:
    """Coerce a sequence/Series/array to a 1D float64 array of finite values only."""
    if values is None:
        return np.empty(0, dtype=np.float64)
    if isinstance(values, pd.Series):
        arr = pd.to_numeric(values, errors="coerce").to_numpy(dtype=np.float64, copy=False)
    else:
        arr = pd.to_numeric(pd.Series(list(values), dtype="object"), errors="coerce").to_numpy(
            dtype=np.float64, copy=False
        )
    if arr.size == 0:
        return np.empty(0, dtype=np.float64)
    return arr[np.isfinite(arr)]


def compute_percentile_mean(
    dist: Any,
    value: Any,
    inverted: bool = False,
) -> Optional[float]:
    """Mid-rank ``kind='mean'`` percentile: ``(count_less + 0.5 * count_eq) / N * 100``.

    Returns ``None`` if ``value`` is NULL/non-finite or if the reference distribution
    has zero finite entries (never returns a synthetic ``50.0`` or ``0.0``).
    """
    val = clean_optional_float(value)
    if val is None:
        return None
    clean_dist = extract_valid_distribution(dist)
    n = int(clean_dist.size)
    if n == 0:
        return None
    if inverted:
        count_less = int(np.sum(clean_dist > val))
    else:
        count_less = int(np.sum(clean_dist < val))
    count_eq = int(np.sum(clean_dist == val))
    return float(((count_less + 0.5 * count_eq) / n) * 100.0)


def score_series_against_dist(
    values: Any,
    dist: Any,
    inverted: bool = False,
) -> List[Optional[float]]:
    """Vectorized ``kind='mean'`` scoring of ``values`` against reference ``dist``.

    Uses exact binary search (``np.searchsorted``) on the sorted finite reference
    distribution so qualified and unqualified players share the identical formula
    ``0.5 * (left + right) / N * 100.0`` with zero discontinuity at ties or at ``0``.
    """
    vals_arr = pd.to_numeric(
        values if isinstance(values, pd.Series) else pd.Series(list(values), dtype="object"),
        errors="coerce",
    ).to_numpy(dtype=np.float64, copy=False)

    clean_dist = extract_valid_distribution(dist)
    n = int(clean_dist.size)
    if n == 0:
        return [None] * int(vals_arr.size)

    ref = np.sort(-clean_dist if inverted else clean_dist)
    results: List[Optional[float]] = [None] * int(vals_arr.size)
    finite_mask = np.isfinite(vals_arr)
    if not np.any(finite_mask):
        return results

    targets = -vals_arr[finite_mask] if inverted else vals_arr[finite_mask]
    left = np.searchsorted(ref, targets, side="left")
    right = np.searchsorted(ref, targets, side="right")
    scores = ((0.5 * (left + right)) / n) * 100.0

    for idx, score in zip(np.flatnonzero(finite_mask), scores):
        results[int(idx)] = float(score)
    return results


def coerce_numeric_columns(df: pd.DataFrame, cols: Iterable[str]) -> None:
    """In-place conversion of columns to float64, turning None/empty object cols into NaN."""
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(np.float64)


def compute_minutes_denom(minutes_series: pd.Series) -> pd.Series:
    """Consistent /90 denominator floor: ``max(minutes, 90)`` for ``minutes > 0``, else ``NaN``."""
    mins = pd.to_numeric(minutes_series, errors="coerce").astype(np.float64)
    denom = np.where(mins.notna() & (mins > 0.0), np.maximum(mins, 90.0), np.nan)
    return pd.Series(denom, index=minutes_series.index, dtype=np.float64)


def resolve_active_season_id(conn: sqlite3.Connection) -> Optional[int]:
    """Return latest played season_id from ``matches`` (fallback to MAX(season_id))."""
    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "matches" not in tables:
        return None
    row = conn.execute("SELECT MAX(season_id) FROM matches WHERE status = 'played'").fetchone()
    if row and row[0] is not None:
        return int(row[0])
    row = conn.execute("SELECT MAX(season_id) FROM matches").fetchone()
    if row and row[0] is not None:
        return int(row[0])
    return None


def fetch_attempt_totals(
    conn: sqlite3.Connection,
    season_id: Optional[int],
    tournament: Optional[str] = None,
) -> pd.DataFrame:
    """Aggregate total attempts from ``player_match_stats`` for percentage metrics.

    Returns a DataFrame indexed by ``player_id`` with columns matching keys of
    ``PERCENTAGE_ATTEMPT_SPECS``. When required tables or columns are missing,
    returns an empty DataFrame (callers then mask affected percentages to NaN).
    """
    empty_cols = list(PERCENTAGE_ATTEMPT_SPECS.keys())
    if season_id is None:
        return pd.DataFrame(columns=empty_cols)

    tables = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if not {"player_match_stats", "matches"}.issubset(tables):
        return pd.DataFrame(columns=empty_cols)
    if tournament is not None and "team_match_metrics" not in tables:
        return pd.DataFrame(columns=empty_cols)

    pms_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(player_match_stats)").fetchall()
    }

    select_parts: List[str] = ["pms.player_id"]
    for metric, spec in PERCENTAGE_ATTEMPT_SPECS.items():
        if set(spec["required_cols"]).issubset(pms_cols):
            select_parts.append(f"SUM({spec['attempt_sql']}) AS {metric}")
        else:
            select_parts.append(f"NULL AS {metric}")

    params: List[Any] = [int(season_id)]
    tourney_clause = ""
    if tournament is not None:
        tourney_clause = (
            "AND m.match_id IN ("
            "SELECT DISTINCT match_id FROM team_match_metrics "
            "WHERE season_id = ? AND tournament = ?"
            ")"
        )
        params.extend([int(season_id), tournament])

    query = f"""
        SELECT {", ".join(select_parts)}
        FROM player_match_stats pms
        JOIN matches m ON m.match_id = pms.match_id
        WHERE m.season_id = ?
          AND m.status = 'played'
          {tourney_clause}
        GROUP BY pms.player_id
    """
    att_df = pd.read_sql_query(query, conn, params=tuple(params))
    if att_df.empty:
        return pd.DataFrame(columns=empty_cols)
    att_df["player_id"] = pd.to_numeric(att_df["player_id"], errors="coerce").astype("Int64")
    att_df = att_df.dropna(subset=["player_id"]).set_index("player_id")
    coerce_numeric_columns(att_df, empty_cols)
    return att_df


def apply_percentage_attempt_thresholds(
    df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    is_tournament: bool = False,
) -> None:
    """In-place masking to ``NaN`` of percentage stats whose attempt volume is below minimum."""
    threshold_key = "tournament_min_attempts" if is_tournament else "min_attempts"
    pids = pd.to_numeric(df["player_id"], errors="coerce")

    for metric, spec in PERCENTAGE_ATTEMPT_SPECS.items():
        if metric not in df.columns:
            continue
        min_attempts = float(spec[threshold_key])
        if attempts_df.empty or metric not in attempts_df.columns:
            df[metric] = np.nan
            continue
        mapped = pids.map(attempts_df[metric]).to_numpy(dtype=np.float64, copy=False)
        valid_mask = np.isfinite(mapped) & (mapped >= min_attempts)
        df[metric] = np.where(valid_mask, df[metric].to_numpy(dtype=np.float64, copy=False), np.nan)


def compute_gk_derived_columns(
    df: pd.DataFrame,
    min_shots_faced: int = GK_SAVE_PCT_MIN_SHOTS_SEASON,
    min_appearances: int = GK_CLEAN_SHEETS_MIN_APPS_SEASON,
) -> None:
    """Derive GK rate/per-90 columns in-place preserving NULLs and enforcing sample minimums."""
    gc_in = df["goals_conceded_inside_box"].to_numpy(dtype=np.float64, copy=False)
    gc_out = df["goals_conceded_outside_box"].to_numpy(dtype=np.float64, copy=False)
    saves = df["saves"].to_numpy(dtype=np.float64, copy=False)
    apps = df["appearances"].to_numpy(dtype=np.float64, copy=False)
    cs = df["clean_sheets"].to_numpy(dtype=np.float64, copy=False)
    mins_denom = df["minutes_denom"].to_numpy(dtype=np.float64, copy=False)

    gc_valid = np.isfinite(gc_in) & np.isfinite(gc_out)
    gc_total = np.where(gc_valid, gc_in + gc_out, np.nan)

    shots_faced = np.where(np.isfinite(saves) & np.isfinite(gc_total), saves + gc_total, np.nan)
    save_valid = np.isfinite(shots_faced) & (shots_faced >= float(min_shots_faced)) & (shots_faced > 0.0)
    safe_shots = np.where(save_valid, shots_faced, 1.0)
    df["save_pct"] = np.where(save_valid, (saves / safe_shots) * 100.0, np.nan)

    mins_valid = np.isfinite(mins_denom) & (mins_denom > 0.0)
    safe_mins = np.where(mins_valid, mins_denom, 1.0)
    df["goals_conceded_p90"] = np.where(
        np.isfinite(gc_total) & mins_valid,
        (gc_total / safe_mins) * 90.0,
        np.nan,
    )

    cs_valid = (
        np.isfinite(cs)
        & np.isfinite(apps)
        & (apps >= float(min_appearances))
        & (apps > 0.0)
    )
    safe_apps = np.where(cs_valid, apps, 1.0)
    df["clean_sheets_rate"] = np.where(cs_valid, (cs / safe_apps) * 100.0, np.nan)

    for src_col, out_col in (
        ("high_claims", "high_claims_p90"),
        ("successful_runs_out", "successful_runs_out_p90"),
        ("punches", "punches_p90"),
    ):
        vals = df[src_col].to_numpy(dtype=np.float64, copy=False)
        df[out_col] = np.where(
            np.isfinite(vals) & mins_valid,
            (vals / safe_mins) * 90.0,
            np.nan,
        )


def compute_low_confidence_flag(
    zero_share: float,
    cohort_size: int,
    tie_share: float = 0.0,
) -> int:
    """Return 1 when zero_share >= 0.30, cohort_size < 25, or tie_share >= 0.90."""
    return (
        1
        if (
            zero_share >= MAX_ZERO_SHARE
            or cohort_size < MIN_COHORT_SIZE
            or tie_share >= MAX_TIE_SHARE
        )
        else 0
    )


def compute_metric_quality_stats(values: Any) -> Tuple[int, float, float, int]:
    """Compute ``(cohort_size, zero_share, tie_share, low_confidence)`` on finite values only."""
    arr = extract_valid_distribution(values)
    c_size = int(arr.size)
    if c_size == 0:
        return 0, 1.0, 0.0, 1
    zero_share = float(np.mean(arr == 0.0))
    _, counts = np.unique(arr, return_counts=True)
    tie_count = int(np.sum(counts[counts > 1]))
    tie_share = float(tie_count / c_size)
    low_conf = compute_low_confidence_flag(zero_share, c_size, tie_share=tie_share)
    return c_size, round(zero_share, 4), round(tie_share, 4), low_conf
