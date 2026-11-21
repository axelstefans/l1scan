import sqlite3
from typing import Optional, List, Dict, Any
from datetime import datetime, date
import numpy as np

from ..core.roles import get_cohort_role_group

SIMILARITY_METRICS = [
    'goals_pct', 'assists_pct', 'key_passes_pct', 'successful_dribbles_pct',
    'tackles_pct', 'interceptions_pct', 'rating_pct', 'accurate_passes_percentage_pct',
    'ground_duels_won_percentage_pct', 'expected_goals_pct', 'accurate_final_third_passes_pct',
    'clearances_pct', 'shots_on_target_pct', 'aerial_duels_won_pct'
]


def get_similar_players(
    db: sqlite3.Connection,
    player_id: int,
    limit: int = 10,
    min_minutes: int = 450,
    same_role: bool = False,
    percentile_basis: str = "group",
) -> Optional[List[Dict[str, Any]]]:
    """
    Find players with the most similar percentile performance profiles using Cosine Similarity.
    Supports same_role filtering when target player qualifies for a tactical cohort_role_group.
    Supports percentile_basis='group' (default) or 'role'.
    """
    if percentile_basis == "role":
        cols = ', '.join([f'COALESCE(psrp.{m}, psp.{m}) as {m}' for m in SIMILARITY_METRICS])
        target_query = f"""
            SELECT 
                p.player_id, p.name, p.position, p.position_group,
                prg.role_group,
                {cols}
            FROM players p
            LEFT JOIN player_season_role_percentiles psrp ON p.player_id = psrp.player_id
            LEFT JOIN player_season_percentiles psp ON p.player_id = psp.player_id
            LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
            WHERE p.player_id = ?
        """
    else:
        cols = ', '.join([f'psp.{m}' for m in SIMILARITY_METRICS])
        target_query = f"""
            SELECT 
                p.player_id, p.name, p.position, p.position_group,
                prg.role_group,
                {cols}
            FROM players p
            LEFT JOIN player_season_percentiles psp ON p.player_id = psp.player_id
            LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
            WHERE p.player_id = ?
        """
    target_row = db.execute(target_query, (player_id,)).fetchone()
    if not target_row:
        return None

    target = dict(target_row)
    pos_group = target.get('position_group')
    if not pos_group:
        return []

    u = np.array([target.get(m) or 0.0 for m in SIMILARITY_METRICS], dtype=float)
    norm_u = np.linalg.norm(u)
    if norm_u == 0:
        return []

    target_cohort_role = get_cohort_role_group(db, target.get('role_group'))

    cand_where = ["p.position_group = ?", "pss.minutes_played >= ?", "p.player_id != ?"]
    cand_params = [pos_group, min_minutes, player_id]

    if same_role and target_cohort_role:
        cand_where.append("prg.role_group = ?")
        cand_params.append(target_cohort_role)

    if percentile_basis == "role":
        cand_cols = ', '.join([f'COALESCE(psrp.{m}, psp.{m}) as {m}' for m in SIMILARITY_METRICS])
        cand_query = f"""
            SELECT 
                p.player_id, p.name, p.position, p.shirt_number, p.date_of_birth,
                t.team_id, t.name as team_name,
                pss.minutes_played,
                prg.role_group,
                {cand_cols}
            FROM players p
            JOIN player_season_stats pss ON p.player_id = pss.player_id
            LEFT JOIN player_season_role_percentiles psrp ON p.player_id = psrp.player_id
            LEFT JOIN player_season_percentiles psp ON p.player_id = psp.player_id
            LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
            LEFT JOIN teams t ON p.team_id = t.team_id
            WHERE {' AND '.join(cand_where)}
        """
    else:
        cand_cols = ', '.join([f'psp.{m}' for m in SIMILARITY_METRICS])
        cand_query = f"""
            SELECT 
                p.player_id, p.name, p.position, p.shirt_number, p.date_of_birth,
                t.team_id, t.name as team_name,
                pss.minutes_played,
                prg.role_group,
                {cand_cols}
            FROM player_season_percentiles psp
            JOIN players p ON psp.player_id = p.player_id
            JOIN player_season_stats pss ON psp.player_id = pss.player_id
            LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
            LEFT JOIN teams t ON p.team_id = t.team_id
            WHERE {' AND '.join(cand_where)}
        """
    candidates = db.execute(cand_query, tuple(cand_params)).fetchall()

    today = date.today()
    results = []
    for cand_row in candidates:
        c = dict(cand_row)
        v = np.array([c.get(m) or 0.0 for m in SIMILARITY_METRICS], dtype=float)
        norm_v = np.linalg.norm(v)
        sim = float(np.dot(u, v) / (norm_u * norm_v)) if norm_v > 0 else 0.0

        dob = c.get("date_of_birth")
        age = None
        if dob:
            try:
                b_date = datetime.strptime(str(dob)[:10], '%Y-%m-%d').date()
                age = today.year - b_date.year - ((today.month, today.day) < (b_date.month, b_date.day))
            except Exception:
                age = None

        results.append({
            "player_id": c["player_id"],
            "name": c["name"],
            "team_name": c["team_name"],
            "team_id": c["team_id"],
            "position": c["position"],
            "role_group": c.get("role_group"),
            "similarity_pct": round(sim * 100, 1),
            "minutes_played": c["minutes_played"],
            "shirt_number": c["shirt_number"],
            "date_of_birth": dob,
            "age": age,
        })

    results.sort(key=lambda x: x["similarity_pct"], reverse=True)
    return results[:limit]
