import sqlite3
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set
import numpy as np

from ..core.roles import get_cohort_role_group
from ..core.tournaments import (
    is_single_tournament,
    resolve_latest_season_id,
    resolve_min_minutes,
)

SIMILARITY_METRICS = [
    'goals_pct', 'assists_pct', 'key_passes_pct', 'successful_dribbles_pct',
    'tackles_pct', 'interceptions_pct', 'xt_pass_pos_pct', 'accurate_passes_percentage_pct',
    'ground_duels_won_percentage_pct', 'expected_goals_pct', 'accurate_final_third_passes_pct',
    'clearances_pct', 'shots_on_target_pct', 'aerial_duels_won_pct',
    'xt_carry_pos_pct',
]

GK_SIMILARITY_METRICS = [
    'saves_pct',
    'save_pct_pct',
    'goals_conceded_p90_pct',
    'clean_sheets_pct',
    'high_claims_pct',
    'successful_runs_out_pct',
    'punches_pct',
    'accurate_passes_percentage_pct',
    'accurate_long_balls_percentage_pct',
    'xt_pass_pos_pct',
]

# Minimum non-null shared metrics required (60%) before computing RMSE similarity
MIN_SHARED_OUTFIELD_METRICS = 9  # 9 of 15 SIMILARITY_METRICS (13-15 active after low_confidence filter)
MIN_SHARED_GK_METRICS = 6        # 6 of 10 GK_SIMILARITY_METRICS


def _compute_age(dob: Any, today: date) -> Optional[int]:
    if not dob:
        return None
    try:
        birth_date = datetime.strptime(str(dob)[:10], '%Y-%m-%d').date()
        return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))
    except Exception:
        return None


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _get_low_confidence_pct_metrics(
    db: sqlite3.Connection,
    role_group: Optional[str],
) -> Set[str]:
    if not role_group or not _table_exists(db, "role_metric_quality"):
        return set()
    rows = db.execute(
        "SELECT metric FROM role_metric_quality WHERE role_group = ? AND low_confidence = 1",
        (role_group,),
    ).fetchall()
    return {
        m if m.endswith("_pct") else f"{m}_pct"
        for (m,) in rows
        if m
    }


def get_similar_players(
    db: sqlite3.Connection,
    player_id: int,
    limit: int = 10,
    min_minutes: Optional[int] = None,
    same_role: bool = False,
    percentile_basis: str = "group",
    tournament: str = "all",
) -> Optional[List[Dict[str, Any]]]:
    """
    Find players with the most similar percentile performance profiles (Similarity v2 / M3b).
    Supports `tournament` ('all', 'Apertura', 'Clausura').
    """
    effective_min = resolve_min_minutes(tournament, min_minutes)
    single_t = is_single_tournament(tournament)
    season_id = resolve_latest_season_id(db) if single_t else None
    if single_t and season_id is None:
        return []

    has_ptrg = single_t and _table_exists(db, "player_tournament_role_groups")

    if has_ptrg:
        target_meta = db.execute(
            """
            SELECT p.player_id, p.position_group, prg.role_group
            FROM players p
            LEFT JOIN player_tournament_role_groups prg
              ON p.player_id = prg.player_id
             AND prg.season_id = ?
             AND prg.tournament = ?
            WHERE p.player_id = ?
            """,
            (season_id, tournament, player_id),
        ).fetchone()
    else:
        target_meta = db.execute(
            """
            SELECT p.player_id, p.position_group, prg.role_group
            FROM players p
            LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
            WHERE p.player_id = ?
            """,
            (player_id,),
        ).fetchone()
    if not target_meta:
        return None

    pos_group = target_meta["position_group"]
    if not pos_group:
        return []

    is_gk = (pos_group == "Goalkeeper")
    min_shared_metrics = MIN_SHARED_GK_METRICS if is_gk else MIN_SHARED_OUTFIELD_METRICS

    if is_gk:
        target_cohort_role = None
        use_role_filter = False
        use_role_basis = False
    else:
        target_cohort_role = get_cohort_role_group(
            db,
            target_meta["role_group"],
            tournament=tournament,
            season_id=season_id,
        )
        use_role_filter = bool(same_role and target_cohort_role)
        # ML-11: force homogeneous position_group percentiles whenever same_role=False
        # (or target lacks a qualified cohort role) so distinct role spaces are never mixed.
        use_role_basis = bool(use_role_filter and percentile_basis == "role")

    effective_cohort = target_cohort_role if use_role_filter else pos_group

    if is_gk:
        active_metrics = list(GK_SIMILARITY_METRICS)
    else:
        active_metrics = list(SIMILARITY_METRICS)
        if use_role_filter:
            low_conf_cols = _get_low_confidence_pct_metrics(db, target_cohort_role)
            active_metrics = [m for m in active_metrics if m not in low_conf_cols]

    if len(active_metrics) < min_shared_metrics:
        return []

    if single_t:
        stats_table = "player_tournament_stats"
        pct_table = "player_tournament_percentiles"
        role_pct_table = "player_tournament_role_percentiles"
        src_on = "AND src.season_id = ? AND src.tournament = ?"
        stats_on = "AND pss.season_id = ? AND pss.tournament = ?"
    else:
        stats_table = "player_season_stats"
        pct_table = "player_season_percentiles"
        role_pct_table = "player_season_role_percentiles"
        src_on = ""
        stats_on = ""

    src_table = role_pct_table if use_role_basis else pct_table
    metric_cols = ", ".join(f"src.{m} AS {m}" for m in active_metrics)

    target_params: List[Any] = [season_id, tournament, player_id] if single_t else [player_id]
    target_row = db.execute(
        f"""
        SELECT {metric_cols}
        FROM players p
        JOIN {src_table} src ON p.player_id = src.player_id {src_on}
        WHERE p.player_id = ?
        """,
        tuple(target_params),
    ).fetchone()
    if not target_row:
        return []

    target = dict(target_row)
    target_valid = {m: float(target[m]) for m in active_metrics if target.get(m) is not None}
    if len(target_valid) < min_shared_metrics:
        return []

    cand_join_params: List[Any] = [season_id, tournament, season_id, tournament] if single_t else []

    if use_role_filter:
        cand_where = ["prg.role_group = ?", "pss.minutes_played >= ?", "p.player_id != ?"]
        cand_where_params: List[Any] = [target_cohort_role, effective_min, player_id]
    else:
        cand_where = ["p.position_group = ?", "pss.minutes_played >= ?", "p.player_id != ?"]
        cand_where_params = [pos_group, effective_min, player_id]

    role_group_join = (
        "LEFT JOIN player_tournament_role_groups prg "
        "ON p.player_id = prg.player_id "
        "AND prg.season_id = pss.season_id "
        "AND prg.tournament = pss.tournament"
        if has_ptrg
        else "LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id"
    )
    team_join_expr = "COALESCE(pss.team_id, p.team_id)" if single_t else "p.team_id"

    cand_query = f"""
        SELECT
            p.player_id, p.name, p.position, p.shirt_number, p.date_of_birth,
            t.team_id, t.name AS team_name,
            pss.minutes_played,
            prg.role_group,
            {metric_cols}
        FROM players p
        JOIN {stats_table} pss ON p.player_id = pss.player_id {stats_on}
        JOIN {src_table} src ON p.player_id = src.player_id {src_on}
        {role_group_join}
        LEFT JOIN teams t ON {team_join_expr} = t.team_id
        WHERE {' AND '.join(cand_where)}
    """
    candidates = db.execute(cand_query, tuple(cand_join_params + cand_where_params)).fetchall()

    today = date.today()
    results: List[Dict[str, Any]] = []
    for cand_row in candidates:
        c = dict(cand_row)
        diffs = [
            target_valid[m] - float(c[m])
            for m in target_valid
            if c.get(m) is not None
        ]
        if len(diffs) < min_shared_metrics:
            continue

        rmse = float(np.sqrt(np.mean(np.square(diffs))))
        similarity_pct = round(max(0.0, 100.0 - rmse), 1)
        dob = c.get("date_of_birth")

        results.append({
            "player_id": c["player_id"],
            "name": c["name"],
            "team_name": c["team_name"],
            "team_id": c["team_id"],
            "position": c["position"],
            "role_group": c.get("role_group"),
            "similarity_pct": similarity_pct,
            "minutes_played": c["minutes_played"],
            "shirt_number": c["shirt_number"],
            "date_of_birth": dob,
            "age": _compute_age(dob, today),
            "shared_metrics_count": len(diffs),
            "effective_cohort": effective_cohort,
        })

    results.sort(
        key=lambda x: (
            -x["similarity_pct"],
            -(x["minutes_played"] or 0),
            x["player_id"],
        )
    )
    return results[:limit]
