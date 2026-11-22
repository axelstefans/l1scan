import sqlite3
from datetime import date, datetime
from typing import Any, Dict, List, Optional
import numpy as np

from ..core.roles import get_cohort_role_group

SIMILARITY_METRICS = [
    'goals_pct', 'assists_pct', 'key_passes_pct', 'successful_dribbles_pct',
    'tackles_pct', 'interceptions_pct', 'rating_pct', 'accurate_passes_percentage_pct',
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


def _compute_age(dob: Any, today: date) -> Optional[int]:
    if not dob:
        return None
    try:
        birth_date = datetime.strptime(str(dob)[:10], '%Y-%m-%d').date()
        return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))
    except Exception:
        return None


def get_similar_players(
    db: sqlite3.Connection,
    player_id: int,
    limit: int = 10,
    min_minutes: int = 450,
    same_role: bool = False,
    percentile_basis: str = "group",
) -> Optional[List[Dict[str, Any]]]:
    """
    Find players with the most similar percentile performance profiles (Similarity v2 / M3b).
    - Outfield players: uniform 100 - RMSE across 15 metrics (SIMILARITY_METRICS), unlocked
      cross-position_group role filtering when same_role=True and tactical cohort qualifies,
      and homogeneous percentile basis alignment.
    - Goalkeepers: uniform 100 - RMSE across 10 GK-specific metrics (GK_SIMILARITY_METRICS)
      evaluated homogeneously on player_season_percentiles (position_group='Goalkeeper').
    """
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
    active_metrics = GK_SIMILARITY_METRICS if is_gk else SIMILARITY_METRICS

    if is_gk:
        target_cohort_role = None
        use_role_filter = False
        use_role_basis = False
    else:
        target_cohort_role = get_cohort_role_group(db, target_meta["role_group"])
        use_role_filter = bool(same_role and target_cohort_role)
        use_role_basis = (percentile_basis == "role") and (target_cohort_role is not None)

    if use_role_basis:
        metric_cols = ", ".join(f"COALESCE(psrp.{m}, psp.{m}) AS {m}" for m in active_metrics)
        role_join = "LEFT JOIN player_season_role_percentiles psrp ON p.player_id = psrp.player_id"
        cand_psp_join = "LEFT JOIN player_season_percentiles psp ON p.player_id = psp.player_id"
    else:
        metric_cols = ", ".join(f"psp.{m} AS {m}" for m in active_metrics)
        role_join = ""
        cand_psp_join = "JOIN player_season_percentiles psp ON p.player_id = psp.player_id"

    target_row = db.execute(
        f"""
        SELECT {metric_cols}
        FROM players p
        {role_join}
        LEFT JOIN player_season_percentiles psp ON p.player_id = psp.player_id
        WHERE p.player_id = ?
        """,
        (player_id,),
    ).fetchone()
    if not target_row:
        return []

    target = dict(target_row)
    if all(target.get(m) is None for m in active_metrics):
        return []

    u = np.array([target.get(m) or 0.0 for m in active_metrics], dtype=float)

    if use_role_filter:
        cand_where = ["prg.role_group = ?", "pss.minutes_played >= ?", "p.player_id != ?"]
        cand_params: List[Any] = [target_cohort_role, min_minutes, player_id]
    else:
        cand_where = ["p.position_group = ?", "pss.minutes_played >= ?", "p.player_id != ?"]
        cand_params = [pos_group, min_minutes, player_id]

    cand_query = f"""
        SELECT
            p.player_id, p.name, p.position, p.shirt_number, p.date_of_birth,
            t.team_id, t.name AS team_name,
            pss.minutes_played,
            prg.role_group,
            {metric_cols}
        FROM players p
        JOIN player_season_stats pss ON p.player_id = pss.player_id
        {role_join}
        {cand_psp_join}
        LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
        LEFT JOIN teams t ON p.team_id = t.team_id
        WHERE {' AND '.join(cand_where)}
    """
    candidates = db.execute(cand_query, tuple(cand_params)).fetchall()

    today = date.today()
    results: List[Dict[str, Any]] = []
    for cand_row in candidates:
        c = dict(cand_row)
        if all(c.get(m) is None for m in active_metrics):
            continue

        v = np.array([c.get(m) or 0.0 for m in active_metrics], dtype=float)
        rmse = float(np.sqrt(np.mean((u - v) ** 2)))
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
        })

    results.sort(key=lambda x: x["similarity_pct"], reverse=True)
    return results[:limit]
