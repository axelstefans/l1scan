import math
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
# Formula: ROUND((CAST(stat_col AS FLOAT) / MAX(CAST(pss.minutes_played AS FLOAT), 90.0)) * 90.0, 2)
# Returns NULL when minutes_played IS NULL or <= 0 (aligned with S1D-2 and S2A-1).
VOLUME_STATS = {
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
    
    "big_chances_missed": "pss.big_chances_missed",
    "accurate_final_third_passes": "pss.accurate_final_third_passes",
    "accurate_long_balls": "pss.accurate_long_balls",
    "total_duels_won": "pss.total_duels_won",
    "big_chances_created": "pss.big_chances_created",
    "was_fouled": "pss.was_fouled",
    "fouls": "pss.fouls",
}

# Metrics that are percentages and must be qualified by a minimum sample volume
# of TOTAL ATTEMPTS (denominator) to eliminate survivorship bias and prevent
# small-sample 100% distortions.
# Where `attempt_expr` is specified, total attempts are aggregated from
# `player_match_stats` (scoped to the latest season and optional tournament).
# Where `pss_attempt_col` is specified, the denominator column is read directly
# from `player_season_stats` / `player_tournament_stats`.
PERCENTAGE_STATS = {
    "accurate_passes_percentage": {
        "col": "pss.accurate_passes_percentage",
        "attempt_expr": "pms.total_passes",
        "min_attempts": 150,
        "tournament_min_attempts": 75,
    },
    "ground_duels_won_percentage": {
        "col": "pss.ground_duels_won_percentage",
        "attempt_expr": "pms.ground_duels_won + pms.ground_duels_lost",
        "min_attempts": 40,
        "tournament_min_attempts": 20,
    },
    "aerial_duels_won_percentage": {
        "col": "pss.aerial_duels_won_percentage",
        "attempt_expr": "pms.aerial_duels_won + pms.aerial_duels_lost",
        "min_attempts": 20,
        "tournament_min_attempts": 10,
    },
    "successful_dribbles_percentage": {
        "col": "pss.successful_dribbles_percentage",
        "attempt_expr": "pms.total_dribbles",
        "min_attempts": 20,
        "tournament_min_attempts": 10,
    },
    "total_duels_won_percentage": {
        "col": "pss.total_duels_won_percentage",
        "attempt_expr": "pms.total_duels_won + pms.total_duels_lost",
        "min_attempts": 60,
        "tournament_min_attempts": 30,
    },
    "accurate_crosses_percentage": {
        "col": "pss.accurate_crosses_percentage",
        "attempt_expr": "pms.total_crosses",
        "min_attempts": 25,
        "tournament_min_attempts": 13,
    },
    "accurate_long_balls_percentage": {
        "col": "pss.accurate_long_balls_percentage",
        "attempt_expr": "pms.total_long_balls",
        "min_attempts": 30,
        "tournament_min_attempts": 15,
    },
    "goal_conversion_percentage": {
        "col": "pss.goal_conversion_percentage",
        "pss_attempt_col": "pss.total_shots",
        "min_attempts": 15,
        "tournament_min_attempts": 8,
    },
}

# Minimum shots faced required for GK save_pct rankings (15 full season, 8 single tournament;
# aligned with PERCENTAGE_STATS and S1D-2 to avoid small-sample percentage noise).
GK_SAVE_PCT_MIN_SHOTS_FACED = 15
GK_SAVE_PCT_TOURNAMENT_MIN_SHOTS_FACED = 8

# Metrics that are direct numbers without per-90 conversion:
DIRECT_STATS = {
    "rating": "ROUND(pss.rating, 2)",
    "minutes_played": "pss.minutes_played",
    "xt_total_pos_p90": "ROUND(psx.xt_total_pos_p90, 3)",
    "xt_pass_pos_p90": "ROUND(psx.xt_pass_pos_p90, 3)",
    "xt_carry_pos_p90": "ROUND(psx.xt_carry_pos_p90, 3)",
    "xt_total_net_p90": "ROUND(psx.xt_total_net_p90, 3)",
    "save_pct": (
        "ROUND(CASE WHEN pss.saves IS NOT NULL "
        "AND pss.goals_conceded_inside_box IS NOT NULL "
        "AND pss.goals_conceded_outside_box IS NOT NULL "
        "AND (pss.saves + pss.goals_conceded_inside_box + pss.goals_conceded_outside_box) > 0 "
        "THEN (CAST(pss.saves AS FLOAT) / "
        "(pss.saves + pss.goals_conceded_inside_box + pss.goals_conceded_outside_box)) * 100.0 "
        "ELSE NULL END, 1)"
    ),
    "goals_conceded_p90": (
        "ROUND(CASE WHEN pss.minutes_played IS NOT NULL AND pss.minutes_played > 0 "
        "AND pss.goals_conceded_inside_box IS NOT NULL "
        "AND pss.goals_conceded_outside_box IS NOT NULL "
        "THEN (CAST(pss.goals_conceded_inside_box + pss.goals_conceded_outside_box AS FLOAT) "
        "/ MAX(CAST(pss.minutes_played AS FLOAT), 90.0)) * 90.0 ELSE NULL END, 2)"
    ),
    "clean_sheets_rate": (
        "ROUND(CASE WHEN pss.clean_sheets IS NOT NULL "
        "AND pss.appearances IS NOT NULL AND pss.appearances > 0 "
        "THEN (CAST(pss.clean_sheets AS FLOAT) / pss.appearances) * 100.0 "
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
XT_RANKING_STATS = {
    "xt_total_pos_p90",
    "xt_pass_pos_p90",
    "xt_carry_pos_p90",
    "xt_total_net_p90",
}

# Inverted metrics where lower values rank better
INVERTED_RANKING_STATS = {"goals_conceded_p90"}


def _build_attempt_totals_cte(attempt_expr: str, single_t: bool) -> str:
    tourney_filter = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    return f"""
WITH attempt_totals AS (
    SELECT
        pms.player_id,
        SUM({attempt_expr}) AS total_attempts
    FROM player_match_stats pms
    JOIN matches m ON m.match_id = pms.match_id
    WHERE m.season_id = ?
      AND m.status = 'played'
      {tourney_filter}
    GROUP BY pms.player_id
)
"""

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
    exclude_goalkeepers: bool = False,
) -> List[Dict[str, Any]]:
    """
    Fetch top players for a specific stat.
    Supports `tournament` ('all', 'Apertura', 'Clausura') with proportional minute
    thresholds (450 / 225 / 225) when `min_minutes` is omitted.
    For `xt_*` metrics, qualification (`min_minutes`) and reported `minutes_played`
    are read from `psx.minutes_played` (`player_season_xt` / `player_tournament_xt`)
    to stay aligned with `/players/{id}/xt-zones`.
    """
    if stat not in ALLOWED_RANKING_STATS:
        raise ValueError(f"Stat '{stat}' is not allowed for ranking.")

    single_t = is_single_tournament(tournament)
    effective_min = resolve_min_minutes(tournament, min_minutes)
    uses_gk_xgot = stat in GK_XGOT_RANKING_STATS
    uses_xt = stat in XT_RANKING_STATS
    uses_pms_attempts = stat in PERCENTAGE_STATS and "attempt_expr" in PERCENTAGE_STATS[stat]
    season_id = resolve_latest_season_id(db) if (single_t or uses_gk_xgot or uses_pms_attempts) else None
    if (single_t or uses_gk_xgot or uses_pms_attempts) and season_id is None:
        return []

    cte_params: List[Any] = []
    if uses_gk_xgot or uses_pms_attempts:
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

    minutes_col = "psx.minutes_played" if uses_xt else "pss.minutes_played"
    if effective_min > 0:
        where_clauses.append(f"{minutes_col} >= ?")
        params.append(effective_min)

    if exclude_goalkeepers:
        where_clauses.append("COALESCE(p.position_group, '') != 'Goalkeeper'")
        where_clauses.append("UPPER(COALESCE(p.position, '')) NOT IN ('G', 'GK')")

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
        val_expr = (
            f"ROUND(CASE WHEN pss.minutes_played IS NOT NULL AND pss.minutes_played > 0 "
            f"AND {raw_col} IS NOT NULL "
            f"THEN (CAST({raw_col} AS FLOAT) / MAX(CAST(pss.minutes_played AS FLOAT), 90.0)) * 90.0 "
            f"ELSE NULL END, 2)"
        )
        where_clauses.append("pss.minutes_played > 0")
        where_clauses.append(f"{raw_col} IS NOT NULL")
        order_expr = val_expr
    elif stat in PERCENTAGE_STATS:
        info = PERCENTAGE_STATS[stat]
        col = info["col"]
        val_expr = f"ROUND({col}, 2)"
        where_clauses.append(f"{col} IS NOT NULL")
        min_attempts = info["tournament_min_attempts"] if single_t else info["min_attempts"]
        if uses_pms_attempts:
            where_clauses.append("att.total_attempts IS NOT NULL AND att.total_attempts >= ?")
            params.append(min_attempts)
        elif "pss_attempt_col" in info:
            attempt_col = info["pss_attempt_col"]
            where_clauses.append(f"{attempt_col} IS NOT NULL AND {attempt_col} >= ?")
            params.append(min_attempts)
        order_expr = val_expr
    else:
        col = DIRECT_STATS[stat]
        val_expr = col
        where_clauses.append(f"({val_expr}) IS NOT NULL")
        if stat == "save_pct":
            min_shots_faced = (
                GK_SAVE_PCT_TOURNAMENT_MIN_SHOTS_FACED
                if single_t
                else GK_SAVE_PCT_MIN_SHOTS_FACED
            )
            where_clauses.append(
                "(pss.saves + pss.goals_conceded_inside_box + pss.goals_conceded_outside_box) >= ?"
            )
            params.append(min_shots_faced)
        elif stat == "clean_sheets_rate":
            min_appearances = math.ceil(effective_min / 90.0) if effective_min > 0 else 1
            where_clauses.append("pss.appearances >= ?")
            params.append(min_appearances)
        elif stat in GK_XGOT_RANKING_STATS and effective_min > 0:
            where_clauses.append("gxa.xgot_minutes >= ?")
            params.append(effective_min)
        order_expr = val_expr

    where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
    params.append(limit)

    if uses_gk_xgot:
        cte_sql = build_gk_xgot_cte(tournament)
        extra_join_sql = "LEFT JOIN gk_xgot_agg gxa ON gxa.player_id = pss.player_id"
    elif uses_pms_attempts:
        cte_sql = _build_attempt_totals_cte(PERCENTAGE_STATS[stat]["attempt_expr"], single_t)
        extra_join_sql = "JOIN attempt_totals att ON att.player_id = pss.player_id"
    else:
        cte_sql = ""
        extra_join_sql = ""
    order_dir = "ASC" if stat in INVERTED_RANKING_STATS else "DESC"

    has_ptrg = bool(
        single_t
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'player_tournament_role_groups'"
        ).fetchone()
    )

    if single_t:
        stats_table = "player_tournament_stats"
        xt_join = (
            "LEFT JOIN player_tournament_xt psx "
            "ON pss.player_id = psx.player_id "
            "AND psx.season_id = pss.season_id "
            "AND psx.tournament = pss.tournament"
        )
        team_join = "LEFT JOIN teams t ON COALESCE(pss.team_id, p.team_id) = t.team_id"
        role_join = (
            "LEFT JOIN player_tournament_role_groups prg "
            "ON p.player_id = prg.player_id "
            "AND prg.season_id = pss.season_id "
            "AND prg.tournament = pss.tournament"
            if has_ptrg
            else "LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id"
        )
    else:
        stats_table = "player_season_stats"
        xt_join = (
            "LEFT JOIN player_season_xt psx "
            "ON pss.player_id = psx.player_id "
            "AND psx.season_id = (SELECT MAX(season_id) FROM player_season_xt)"
        )
        team_join = "LEFT JOIN teams t ON p.team_id = t.team_id"
        role_join = "LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id"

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
            {minutes_col} as minutes_played,
            ROUND(pss.accurate_passes_percentage, 2) as accurate_passes_percentage,
            {val_expr} as value
        FROM {stats_table} pss
        JOIN players p ON pss.player_id = p.player_id
        {xt_join}
        {extra_join_sql}
        {role_join}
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
