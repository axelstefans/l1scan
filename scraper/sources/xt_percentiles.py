"""
Batch calculation of Expected Threat (xT) percentiles (v1.0-xt) for:
  - player_season_percentiles (position_group cohort, minutes_played >= 450)
  - player_season_role_percentiles (tactical role_group cohort, minutes_played >= 450,
    excluding Forward/Goalkeeper and requiring MIN_COHORT_SIZE = 25, with fallback to
    player_season_percentiles)
  - role_metric_quality (bounded update for xt_total_pos, xt_pass_pos, xt_carry_pos).
"""

import logging
import sqlite3
from typing import Any, Dict, List, Optional
import numpy as np
from scipy import stats

from api.core.roles import (
    MIN_QUALIFIED_MINUTES,
    MIN_COHORT_SIZE,
    refresh_player_role_groups,
)
from scraper.sources.xt_model import compute_p90

logger = logging.getLogger(__name__)

EXCLUDED_ROLE_GROUPS = ("Forward", "Goalkeeper")
XT_METRICS = ("xt_total_pos", "xt_pass_pos", "xt_carry_pos")


def _compute_quality_stats(arr: np.ndarray) -> tuple[int, float, float, int]:
    """Computes (cohort_size, zero_share, tie_share, low_confidence) for a 1D array."""
    c_size = int(len(arr))
    if c_size == 0:
        return 0, 1.0, 0.0, 1
    zero_share = float(np.mean(arr == 0))
    _, counts = np.unique(arr, return_counts=True)
    tie_count = int(np.sum(counts[counts > 1]))
    tie_share = float(tie_count / c_size)
    low_conf = 1 if (zero_share >= 0.30 or c_size < MIN_COHORT_SIZE) else 0
    return c_size, round(zero_share, 4), round(tie_share, 4), low_conf


def _resolve_active_and_target_season(
    conn: sqlite3.Connection, season_id: Optional[int]
) -> tuple[Optional[int], Optional[int]]:
    if not isinstance(conn, sqlite3.Connection):
        return None, None
    row = conn.execute("SELECT MAX(season_id) AS max_season FROM matches").fetchone()
    if not row or row[0] is None:
        return None, None
    active_season = int(row[0])
    target_season = int(season_id) if season_id is not None else active_season
    return active_season, target_season


def compute_and_store_xt_percentiles(
    conn: sqlite3.Connection,
    season_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Computes xt_total_pos_pct, xt_pass_pos_pct, and xt_carry_pos_pct using
    scipy.stats.percentileofscore(..., kind='weak'), updates existing rows in
    player_season_percentiles and player_season_role_percentiles, and populates
    role_metric_quality for the 3 xT metrics across active roles.
    """
    if not isinstance(conn, sqlite3.Connection):
        return {"season_id": None, "skipped": True, "updated_group": 0, "updated_role": 0}

    conn.row_factory = sqlite3.Row
    active_season, target_season = _resolve_active_and_target_season(conn, season_id)
    if active_season is None or target_season is None:
        logger.warning("No active season found in matches; skipping xT percentiles.")
        return {"season_id": None, "skipped": True, "updated_group": 0, "updated_role": 0}

    if target_season != active_season:
        logger.info(
            f"Target season {target_season} != active season {active_season}; skipping xT percentiles update."
        )
        return {
            "season_id": target_season,
            "skipped": True,
            "updated_group": 0,
            "updated_role": 0,
        }

    cursor = conn.cursor()

    # 0. Ensure materialized player_role_groups is up to date before reading roles
    has_view = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'view' AND name = 'player_role_groups_v'"
    ).fetchone()
    if has_view:
        refresh_player_role_groups(conn)

    # 1. Idempotent reset before computing new percentile values
    cursor.execute(
        """
        UPDATE player_season_percentiles
        SET xt_total_pos_pct = NULL,
            xt_pass_pos_pct = NULL,
            xt_carry_pos_pct = NULL
        """
    )
    cursor.execute(
        """
        UPDATE player_season_role_percentiles
        SET xt_total_pos_pct = NULL,
            xt_pass_pos_pct = NULL,
            xt_carry_pos_pct = NULL
        """
    )

    # 2. Extract universe from player_season_stats + players + player_season_xt + player_role_groups
    rows = cursor.execute(
        """
        SELECT
            pss.player_id,
            p.position_group,
            prg.role_group,
            COALESCE(pss.minutes_played, 0) AS minutes_played,
            COALESCE(psx.xt_total_pos, 0.0) AS xt_total_pos,
            COALESCE(psx.xt_pass_pos, 0.0) AS xt_pass_pos,
            COALESCE(psx.xt_carry_pos, 0.0) AS xt_carry_pos
        FROM player_season_stats pss
        JOIN players p ON pss.player_id = p.player_id
        LEFT JOIN player_season_xt psx
               ON pss.player_id = psx.player_id AND psx.season_id = ?
        LEFT JOIN player_role_groups prg
               ON pss.player_id = prg.player_id
        ORDER BY pss.player_id ASC
        """,
        (target_season,),
    ).fetchall()

    if not rows:
        conn.commit()
        return {
            "season_id": target_season,
            "skipped": False,
            "updated_group": 0,
            "updated_role": 0,
        }

    players_data: List[Dict[str, Any]] = []
    for r in rows:
        mins = int(r["minutes_played"] or 0)
        tot_pos = float(r["xt_total_pos"] or 0.0)
        pass_pos = float(r["xt_pass_pos"] or 0.0)
        carry_pos = float(r["xt_carry_pos"] or 0.0)
        players_data.append(
            {
                "player_id": int(r["player_id"]),
                "position_group": r["position_group"],
                "role_group": r["role_group"],
                "minutes_played": mins,
                "xt_total_pos": compute_p90(tot_pos, mins),
                "xt_pass_pos": compute_p90(pass_pos, mins),
                "xt_carry_pos": compute_p90(carry_pos, mins),
            }
        )

    # 3. Build qualified reference distributions (minutes_played >= 450)
    qualified = [p for p in players_data if p["minutes_played"] >= MIN_QUALIFIED_MINUTES]

    # Global cohorts by position_group (replicates scraper/sources/percentiles.py)
    pos_groups = {p["position_group"] for p in players_data if p["position_group"] is not None}
    pos_distributions: Dict[str, Dict[str, np.ndarray]] = {}
    for pos in sorted(pos_groups):
        pos_qual = [p for p in qualified if p["position_group"] == pos]
        if pos_qual:
            pos_distributions[pos] = {
                m: np.array([p[m] for p in pos_qual], dtype=float) for m in XT_METRICS
            }

    # Tactical role cohorts (replicates scraper/sources/role_percentiles.py)
    role_counts: Dict[str, int] = {}
    for p in qualified:
        rg = p["role_group"]
        if rg is not None and rg not in EXCLUDED_ROLE_GROUPS:
            role_counts[rg] = role_counts.get(rg, 0) + 1

    valid_roles = {
        rg for rg, cnt in role_counts.items() if cnt >= MIN_COHORT_SIZE
    }
    role_distributions: Dict[str, Dict[str, np.ndarray]] = {}
    for rg in sorted(valid_roles):
        role_qual = [p for p in qualified if p["role_group"] == rg]
        role_distributions[rg] = {
            m: np.array([p[m] for p in role_qual], dtype=float) for m in XT_METRICS
        }

    # 4. Compute weak percentiles and prepare UPDATE payloads
    group_updates = []
    role_updates = []

    for p in players_data:
        pid = p["player_id"]
        pos = p["position_group"]
        rg = p["role_group"]

        pos_dist = pos_distributions.get(pos)
        global_pcts: Dict[str, float] = {}
        for m in XT_METRICS:
            if pos_dist is not None and len(pos_dist[m]) > 0:
                global_pcts[m] = float(
                    stats.percentileofscore(pos_dist[m], p[m], kind="weak")
                )
            else:
                global_pcts[m] = 50.0

        group_updates.append(
            (
                global_pcts["xt_total_pos"],
                global_pcts["xt_pass_pos"],
                global_pcts["xt_carry_pos"],
                pid,
            )
        )

        if rg in role_distributions:
            r_dist = role_distributions[rg]
            role_pcts = {
                m: float(stats.percentileofscore(r_dist[m], p[m], kind="weak"))
                for m in XT_METRICS
            }
        else:
            role_pcts = global_pcts

        role_updates.append(
            (
                role_pcts["xt_total_pos"],
                role_pcts["xt_pass_pos"],
                role_pcts["xt_carry_pos"],
                pid,
            )
        )

    cursor.executemany(
        """
        UPDATE player_season_percentiles
        SET xt_total_pos_pct = ?,
            xt_pass_pos_pct = ?,
            xt_carry_pos_pct = ?
        WHERE player_id = ?
        """,
        group_updates,
    )
    cursor.executemany(
        """
        UPDATE player_season_role_percentiles
        SET xt_total_pos_pct = ?,
            xt_pass_pos_pct = ?,
            xt_carry_pos_pct = ?
        WHERE player_id = ?
        """,
        role_updates,
    )

    # 5. Bounded update of role_metric_quality for the 3 xT metrics across active groups
    active_groups = sorted(set(valid_roles) | set(pos_distributions.keys()))
    xt_placeholders = ", ".join(["?"] * len(XT_METRICS))
    cursor.execute(
        f"DELETE FROM role_metric_quality WHERE metric IN ({xt_placeholders})",
        tuple(XT_METRICS),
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
        for m in XT_METRICS:
            c_size, z_share, t_share, low_conf = _compute_quality_stats(role_distributions[role][m])
            quality_records.append((role, m, c_size, z_share, t_share, low_conf))

    for pos in sorted(pos_distributions.keys()):
        for m in XT_METRICS:
            c_size, z_share, t_share, low_conf = _compute_quality_stats(pos_distributions[pos][m])
            quality_records.append((pos, m, c_size, z_share, t_share, low_conf))

    if quality_records:
        cursor.executemany(
            """
            INSERT OR REPLACE INTO role_metric_quality (
                role_group, metric, cohort_size, zero_share, tie_share, low_confidence
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            quality_records,
        )

    conn.commit()
    updated_group = cursor.execute(
        "SELECT COUNT(*) FROM player_season_percentiles WHERE xt_total_pos_pct IS NOT NULL"
    ).fetchone()[0]
    updated_role = cursor.execute(
        "SELECT COUNT(*) FROM player_season_role_percentiles WHERE xt_total_pos_pct IS NOT NULL"
    ).fetchone()[0]

    logger.info(
        f"Updated xT percentiles for season {target_season}: "
        f"{updated_group} in player_season_percentiles, {updated_role} in player_season_role_percentiles, "
        f"{len(quality_records)} xT entries in role_metric_quality."
    )
    return {
        "season_id": target_season,
        "skipped": False,
        "updated_group": int(updated_group),
        "updated_role": int(updated_role),
    }
