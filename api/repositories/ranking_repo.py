import sqlite3
from typing import List, Dict, Any, Optional
from datetime import datetime, date

from ..core.tournaments import (
    build_gk_xgot_cte,
    is_single_tournament,
    resolve_latest_season_id,
    resolve_min_minutes,
)

# Metrics that are counting / volume stats and should be normalized Per 90:
# Formula: ROUND((CAST(COALESCE(stat_col, 0) AS FLOAT) / pss.minutes_played) * 90.0, 2)
VOLUME_STATS = {
    # --- MÉTRICAS ORIGINALES ---
    "goals": "pss.goals",
    "assists": "pss.assists",
    "expected_goals": "pss.expected_goals",
    "xg": "pss.expected_goals",
    "expected_goals_p90": "pss.expected_goals",
    "expected_goals_per90": "pss.expected_goals",
    "shots_on_target": "pss.shots_on_target",
    "total_shots": "pss.total_shots",
    "successful_dribbles": "pss.successful_dribbles",
    "accurate_passes": "pss.accurate_passes",
    "ground_duels_won": "pss.ground_duels_won",
    "aerial_duels_won": "pss.aerial_duels_won",
    "key_passes": "pss.key_passes",
    "interceptions": "pss.interceptions",
    "clearances": "pss.clearances",
    "crosses": "pss.accurate_crosses",
    "total_crosses": "COALESCE(pss.total_crosses, pss.accurate_crosses)",
    "accurate_crosses": "pss.accurate_crosses",
    "tackles": "pss.tackles",
    "saves": "pss.saves",
    "clean_sheets": "pss.clean_sheets",
    "high_claims": "pss.high_claims",
    "punches": "pss.punches",
    "runs_out": "pss.runs_out",
    "successful_runs_out": "pss.successful_runs_out",
    
    # --- MÉTRICAS ADICIONALES ---
    "big_chances_missed": "pss.big_chances_missed",
    "accurate_final_third_passes": "pss.accurate_final_third_passes",
    "accurate_long_balls": "pss.accurate_long_balls",
    "total_duels_won": "pss.total_duels_won",
    "big_chances_created": "pss.big_chances_created",
    "was_fouled": "pss.was_fouled",
    "fouls": "pss.fouls",
}

# Metrics that are percentages and must be qualified by a minimum sample volume
# to prevent 1-attempt 100% distortions:
PERCENTAGE_STATS = {
    "accurate_passes_percentage": {
        "col": "pss.accurate_passes_percentage",
        "sample_filter": "pss.accurate_passes >= 100",
    },
    "ground_duels_won_percentage": {
        "col": "pss.ground_duels_won_percentage",
        "sample_filter": "pss.ground_duels_won >= 20",
    },
    "aerial_duels_won_percentage": {
        "col": "pss.aerial_duels_won_percentage",
        "sample_filter": "pss.aerial_duels_won >= 10",
    },
    "successful_dribbles_percentage": {
        "col": "pss.successful_dribbles_percentage",
        "sample_filter": "pss.successful_dribbles >= 10",
    },
    "total_duels_won_percentage": {
        "col": "pss.total_duels_won_percentage",
        "sample_filter": "pss.total_duels_won >= 30",
    },
    "accurate_crosses_percentage": {
        "col": "pss.accurate_crosses_percentage",
        "sample_filter": "pss.accurate_crosses >= 10",
    },
    "accurate_long_balls_percentage": {
        "col": "pss.accurate_long_balls_percentage",
        "sample_filter": "pss.accurate_long_balls >= 15",
    },
    "goal_conversion_percentage": {
        "col": "pss.goal_conversion_percentage",
        "sample_filter": "pss.total_shots >= 15",
    },
}

# Metrics that are direct numbers without per-90 conversion:
DIRECT_STATS = {
    "rating": "ROUND(pss.rating, 2)",
    "minutes_played": "pss.minutes_played",
    "xt_total_pos_p90": "ROUND(psx.xt_total_pos_p90, 3)",
    "xt_pass_pos_p90": "ROUND(psx.xt_pass_pos_p90, 3)",
    "xt_carry_pos_p90": "ROUND(psx.xt_carry_pos_p90, 3)",
    "xt_total_net_p90": "ROUND(psx.xt_total_net_p90, 3)",
    "save_pct": (
        "ROUND(CASE WHEN (COALESCE(pss.saves, 0) + COALESCE(pss.goals_conceded_inside_box, 0) "
        "+ COALESCE(pss.goals_conceded_outside_box, 0)) > 0 "
        "THEN (CAST(COALESCE(pss.saves, 0) AS FLOAT) / (COALESCE(pss.saves, 0) "
        "+ COALESCE(pss.goals_conceded_inside_box, 0) + COALESCE(pss.goals_conceded_outside_box, 0))) * 100.0 "
        "ELSE NULL END, 1)"
    ),
    "goals_conceded_p90": (
        "ROUND(CASE WHEN pss.minutes_played > 0 "
        "THEN (CAST(COALESCE(pss.goals_conceded_inside_box, 0) + COALESCE(pss.goals_conceded_outside_box, 0) AS FLOAT) "
        "/ pss.minutes_played) * 90.0 ELSE NULL END, 2)"
    ),
    "clean_sheets_rate": (
        "ROUND(CASE WHEN COALESCE(pss.appearances, 0) > 0 "
        "THEN (CAST(COALESCE(pss.clean_sheets, 0) AS FLOAT) / pss.appearances) * 100.0 "
        "ELSE NULL END, 1)"
    ),
    "goals_prevented_p90": (
        "ROUND(CASE WHEN COALESCE(gxa.xgot_minutes, 0) > 0 AND gxa.goals_prevented IS NOT NULL "
        "THEN (gxa.goals_prevented / CAST(gxa.xgot_minutes AS FLOAT)) * 90.0 "
        "ELSE NULL END, 2)"
    ),
    "xgot_faced_p90": (
        "ROUND(CASE WHEN COALESCE(gxa.xgot_minutes, 0) > 0 AND gxa.xgot_faced IS NOT NULL "
        "THEN (gxa.xgot_faced / CAST(gxa.xgot_minutes AS FLOAT)) * 90.0 "
        "ELSE NULL END, 2)"
    ),
}

GK_XGOT_RANKING_STATS = {"goals_prevented_p90", "xgot_faced_p90"}

# Inverted metrics where lower values rank better
INVERTED_RANKING_STATS = {"goals_conceded_p90"}

TOURNAMENT_SAMPLE_FILTERS = {
    "accurate_passes_percentage": "pss.accurate_passes >= 50",
    "ground_duels_won_percentage": "pss.ground_duels_won >= 10",
    "aerial_duels_won_percentage": "pss.aerial_duels_won >= 5",
    "successful_dribbles_percentage": "pss.successful_dribbles >= 5",
    "total_duels_won_percentage": "pss.total_duels_won >= 15",
    "accurate_crosses_percentage": "pss.accurate_crosses >= 5",
    "accurate_long_balls_percentage": "pss.accurate_long_balls >= 8",
    "goal_conversion_percentage": "pss.total_shots >= 8",
}

# Strict whitelist of allowed fields to sort by to prevent SQL injection
ALLOWED_RANKING_STATS = {
    **{k: v for k, v in VOLUME_STATS.items()},
    **{k: v["col"] for k, v in PERCENTAGE_STATS.items()},
    **DIRECT_STATS,
}

def get_player_rankings(
    db: sqlite3.Connection,
    stat: str,
    limit: int = 10,
    position_group: Optional[str] = None,
    min_minutes: Optional[int] = None,
    role_group: Optional[str] = None,
    tournament: str = "all",
) -> List[Dict[str, Any]]:
    """
    Fetch top players for a specific stat.
    Supports `tournament` ('all', 'Apertura', 'Clausura') with proportional minute
    thresholds (450 / 232 / 218) when `min_minutes` is omitted.
    """
    if stat not in ALLOWED_RANKING_STATS:
        raise ValueError(f"Stat '{stat}' is not allowed for ranking.")

    single_t = is_single_tournament(tournament)
    effective_min = resolve_min_minutes(tournament, min_minutes)
    uses_gk_xgot = stat in GK_XGOT_RANKING_STATS
    season_id = resolve_latest_season_id(db) if (single_t or uses_gk_xgot) else None
    if (single_t or uses_gk_xgot) and season_id is None:
        return []

    cte_params: List[Any] = []
    if uses_gk_xgot:
        if single_t:
            cte_params.extend([season_id, season_id, tournament])
        else:
            cte_params.append(season_id)

    params: List[Any] = []
    where_clauses: List[str] = []

    if single_t:
        where_clauses.append("pss.season_id = ?")
        where_clauses.append("pss.tournament = ?")
        params.extend([season_id, tournament])

    # 1. Base minutes threshold
    if effective_min > 0:
        where_clauses.append("pss.minutes_played >= ?")
        params.append(effective_min)

    # 2. Position group filter
    if position_group:
        normalized_pos = position_group.strip().lower()
        if normalized_pos in ("full back", "full backs", "full-back", "full-backs", "defender", "defenders"):
            where_clauses.append("p.position_group = 'Defender'")
        elif normalized_pos in ("midfielder", "midfielders"):
            where_clauses.append("p.position_group = 'Midfielder'")
        elif normalized_pos in ("forward", "forwards", "attacker", "attackers"):
            where_clauses.append("p.position_group = 'Forward'")
        elif normalized_pos in ("goalkeeper", "goalkeepers"):
            where_clauses.append("p.position_group = 'Goalkeeper'")
        else:
            where_clauses.append("p.position_group = ?")
            params.append(position_group)

    # 2b. Role group filter (optional tactical role)
    if role_group:
        where_clauses.append("prg.role_group = ?")
        params.append(role_group)

    # 3. Determine value expression, sort expression, and extra sample filters
    if stat in VOLUME_STATS:
        raw_col = VOLUME_STATS[stat]
        val_expr = f"ROUND((CAST(COALESCE({raw_col}, 0) AS FLOAT) / pss.minutes_played) * 90.0, 2)"
        where_clauses.append("pss.minutes_played > 0")
        where_clauses.append(f"{raw_col} IS NOT NULL")
        order_expr = val_expr
    elif stat in PERCENTAGE_STATS:
        info = PERCENTAGE_STATS[stat]
        col = info["col"]
        val_expr = f"ROUND({col}, 2)"
        where_clauses.append(f"{col} IS NOT NULL")
        sample_filter = TOURNAMENT_SAMPLE_FILTERS.get(stat) if single_t else info.get("sample_filter")
        if sample_filter:
            where_clauses.append(sample_filter)
        order_expr = val_expr
    else:
        col = DIRECT_STATS[stat]
        val_expr = col
        where_clauses.append(f"{ALLOWED_RANKING_STATS[stat]} IS NOT NULL")
        order_expr = val_expr

    where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
    params.append(limit)

    cte_sql = build_gk_xgot_cte(tournament) if uses_gk_xgot else ""
    gk_join_sql = "LEFT JOIN gk_xgot_agg gxa ON gxa.player_id = pss.player_id" if uses_gk_xgot else ""
    order_dir = "ASC" if stat in INVERTED_RANKING_STATS else "DESC"

    if single_t:
        stats_table = "player_tournament_stats"
        xt_join = (
            "LEFT JOIN player_tournament_xt psx "
            "ON pss.player_id = psx.player_id "
            "AND psx.season_id = pss.season_id "
            "AND psx.tournament = pss.tournament"
        )
        team_join = "LEFT JOIN teams t ON COALESCE(pss.team_id, p.team_id) = t.team_id"
    else:
        stats_table = "player_season_stats"
        xt_join = (
            "LEFT JOIN player_season_xt psx "
            "ON pss.player_id = psx.player_id "
            "AND psx.season_id = (SELECT MAX(season_id) FROM matches)"
        )
        team_join = "LEFT JOIN teams t ON p.team_id = t.team_id"

    query = f"""
        {cte_sql}
        SELECT 
            p.player_id,
            p.name,
            p.date_of_birth,
            t.name as team_name,
            t.logo_url as team_logo_url,
            p.position_group,
            p.position,
            prg.role_group,
            pss.minutes_played,
            ROUND(pss.accurate_passes_percentage, 2) as accurate_passes_percentage,
            {val_expr} as value
        FROM {stats_table} pss
        JOIN players p ON pss.player_id = p.player_id
        {xt_join}
        {gk_join_sql}
        LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
        {team_join}
        WHERE {where_sql}
        ORDER BY {order_expr} {order_dir}
        LIMIT ?
    """

    rows = db.execute(query, tuple(cte_params + params)).fetchall()

    today = date.today()
    results = []
    for idx, row in enumerate(rows):
        d = dict(row)
        d['rank'] = idx + 1
        dob = d.get('date_of_birth')
        if dob:
            try:
                b_date = datetime.strptime(str(dob)[:10], '%Y-%m-%d').date()
                d['age'] = today.year - b_date.year - ((today.month, today.day) < (b_date.month, b_date.day))
            except Exception:
                d['age'] = None
        else:
            d['age'] = None
        results.append(d)

    return results
