import sqlite3
from typing import Optional, List, Dict, Any, Tuple
from collections import defaultdict

# Empirical average coordinates (x: 0-100 pitch length, y: 0-100 pitch width) by tactical position / position group
# Derived from Liga 1 pass event averages, avoiding clustering into flat midfielder lines
POSITION_FALLBACK_COORDS: Dict[str, Tuple[float, float]] = {
    # Goalkeepers
    "GK": (10.5, 49.0),
    "G": (10.5, 49.0),
    "Goalkeeper": (10.5, 49.0),

    # Defenders
    "CB": (33.2, 45.6),
    "LCB": (35.0, 69.2),
    "RCB": (35.3, 30.8),
    "LB": (49.0, 81.5),
    "RB": (48.2, 17.9),
    "LWB": (53.2, 84.4),
    "RWB": (54.9, 16.8),
    "D": (43.4, 50.0),
    "Defender": (43.4, 50.0),

    # Midfielders
    "CDM": (46.2, 50.0),
    "LDM": (49.5, 54.1),
    "RDM": (49.1, 43.9),
    "LCM": (53.2, 57.2),
    "RCM": (52.7, 41.6),
    "LM": (60.8, 72.4),
    "RM": (60.7, 29.2),
    "CAM": (59.5, 48.6),
    "LAM": (61.5, 66.2),
    "RAM": (62.6, 31.4),
    "M": (54.5, 50.0),
    "Midfielder": (54.5, 50.0),

    # Forwards
    "ST": (63.0, 50.0),
    "LS": (63.2, 52.6),
    "RS": (63.1, 47.9),
    "LW": (62.6, 65.7),
    "RW": (61.7, 34.4),
    "F": (63.0, 50.0),
    "Forward": (63.0, 50.0),
}

def get_position_fallback_coords(position_key: Optional[str]) -> Tuple[float, float]:
    """Return standard formation coordinates for a given position string or group."""
    if not position_key:
        return (50.0, 50.0)
    cleaned = str(position_key).strip()
    if cleaned in POSITION_FALLBACK_COORDS:
        return POSITION_FALLBACK_COORDS[cleaned]
    upper = cleaned.upper()
    if upper in POSITION_FALLBACK_COORDS:
        return POSITION_FALLBACK_COORDS[upper]
    return (50.0, 50.0)

ELITE_TEAM_IDS = (2311, 2305, 2302, 2308)
ALTITUDE_TEAM_IDS = (2301, 2308, 33895, 63760, 87854, 213609, 252254, 335557, 458584, 1082002)
ACTIVE_SEASON_ID = 88529
SET_PIECE_SITUATIONS = ("corner", "set-piece", "free-kick", "throw-in-set-piece")
MAX_PASS_RECEIVER_DISTANCE = 25.0
PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
PENALTY_BOX_LENGTH_M = 16.5
PENALTY_BOX_HALF_WIDTH_M = 20.16
FINAL_THIRD_X = 66.67
HIGH_RECOVERY_X = 60.0
PENALTY_BOX_X_MIN = 83.5
PENALTY_BOX_Y_MIN = 21.1
PENALTY_BOX_Y_MAX = 78.9


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_has_columns(db: sqlite3.Connection, table_name: str, columns: Tuple[str, ...]) -> bool:
    if not _table_exists(db, table_name):
        return False
    existing = {r["name"] for r in db.execute(f"PRAGMA table_info({table_name})").fetchall()}
    return all(col in existing for col in columns)


def _build_tournament_expr(db: sqlite3.Connection, match_alias: str = "m") -> str:
    """Resolve tournament preferring team_match_metrics.tournament with match_date month fallback."""
    date_fallback = (
        f"CASE WHEN strftime('%m', {match_alias}.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END"
    )
    if _table_has_columns(db, "team_match_metrics", ("match_id", "tournament")):
        return (
            f"COALESCE("
            f"(SELECT tmm.tournament FROM team_match_metrics tmm WHERE tmm.match_id = {match_alias}.match_id LIMIT 1), "
            f"{date_fallback})"
        )
    return date_fallback


def _build_flashscore_valid_row_clause(
    db: sqlite3.Connection,
    alias: str = "t",
    match_alias: str = "m",
) -> str:
    """Data-driven SQL predicate excluding corrupt all-zeros / zero-coverage Flashscore rows."""
    if not _table_exists(db, "flashscore_match_team_stats"):
        return ""
    existing = {
        r["name"]
        for r in db.execute("PRAGMA table_info(flashscore_match_team_stats)").fetchall()
    }
    zero_cols = [
        col
        for col in (
            "xg",
            "xgot",
            "xgot_faced",
            "goals_prevented",
            "shots_total",
            "fouls",
            "possession",
            "passes_completed",
            "crosses_total",
            "corner_kicks",
        )
        if col in existing
    ]
    if not zero_cols or ("shots_total" not in existing and "possession" not in existing):
        return ""
    zero_checks = " AND ".join(f"COALESCE({alias}.{c}, 0.0) = 0.0" for c in zero_cols)
    score_check = (
        f"(COALESCE({match_alias}.home_score, 0) + COALESCE({match_alias}.away_score, 0)) > 0"
    )
    explicit_zero_parts = []
    if "possession" in existing and "shots_total" in existing:
        explicit_zero_parts.append(f"({alias}.possession = 0.0 AND {alias}.shots_total = 0)")
    corrupt_trigger = (
        f"({score_check} OR {' OR '.join(explicit_zero_parts)})"
        if explicit_zero_parts
        else score_check
    )
    return f"AND NOT ({zero_checks} AND {corrupt_trigger})"

def _build_context_clause(
    context_filter: Optional[str],
    team_id: Optional[int] = None,
    table_alias: str = "m"
) -> Tuple[str, List[Any]]:
    """
    Build SQL WHERE clause snippet and params for contextual filtering:
    - all: no filter
    - vs_elite: matches against Alianza Lima, Universitario, Cristal, Melgar
    - vs_rest: matches against the other 14 clubs
    - altitude: matches played at home grounds >2000m altitude
    - sea_level: matches played at home grounds at sea level / low altitude
    """
    cf = (context_filter or "all").strip().lower()
    if cf not in ("vs_elite", "vs_rest", "altitude", "sea_level"):
        return "", []

    elite_placeholders = ",".join("?" for _ in ELITE_TEAM_IDS)
    altitude_placeholders = ",".join("?" for _ in ALTITUDE_TEAM_IDS)

    if table_alias == "tmm":
        if cf == "vs_elite":
            return f"AND {table_alias}.opponent_team_id IN ({elite_placeholders})", list(ELITE_TEAM_IDS)
        elif cf == "vs_rest":
            return f"AND {table_alias}.opponent_team_id NOT IN ({elite_placeholders})", list(ELITE_TEAM_IDS)
        elif cf == "altitude":
            return f"AND (CASE WHEN {table_alias}.is_home = 1 THEN {table_alias}.team_id ELSE {table_alias}.opponent_team_id END) IN ({altitude_placeholders})", list(ALTITUDE_TEAM_IDS)
        elif cf == "sea_level":
            return f"AND (CASE WHEN {table_alias}.is_home = 1 THEN {table_alias}.team_id ELSE {table_alias}.opponent_team_id END) NOT IN ({altitude_placeholders})", list(ALTITUDE_TEAM_IDS)
    else:
        # Match table
        if cf in ("vs_elite", "vs_rest"):
            if team_id is not None:
                opp_expr = f"(CASE WHEN {table_alias}.home_team_id = ? THEN {table_alias}.away_team_id ELSE {table_alias}.home_team_id END)"
                if cf == "vs_elite":
                    return f"AND {opp_expr} IN ({elite_placeholders})", [team_id] + list(ELITE_TEAM_IDS)
                else:
                    return f"AND {opp_expr} NOT IN ({elite_placeholders})", [team_id] + list(ELITE_TEAM_IDS)
            else:
                return "", []
        elif cf == "altitude":
            return f"AND {table_alias}.home_team_id IN ({altitude_placeholders})", list(ALTITUDE_TEAM_IDS)
        elif cf == "sea_level":
            return f"AND {table_alias}.home_team_id NOT IN ({altitude_placeholders})", list(ALTITUDE_TEAM_IDS)

    return "", []

def get_team_profile(db: sqlite3.Connection, team_id: int) -> Optional[Dict[str, Any]]:
    """Fetch basic team information."""
    query = "SELECT team_id, name, short_name, country, logo_url, primary_color FROM teams WHERE team_id = ?"
    row = db.execute(query, (team_id,)).fetchone()
    return dict(row) if row else None

def get_all_teams(db: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Fetch all active teams for the current season."""
    query = "SELECT * FROM teams WHERE is_active = 1 ORDER BY name ASC"
    rows = db.execute(query).fetchall()
    return [dict(row) for row in rows]

def get_team_roster(db: sqlite3.Connection, team_id: int) -> List[Dict[str, Any]]:
    """Fetch all players currently assigned to the team."""
    query = """
        SELECT 
            p.player_id, 
            p.name, 
            p.position_group, 
            p.shirt_number, 
            p.nationality,
            pmv.market_value_str
        FROM players p
        LEFT JOIN player_market_values pmv ON p.player_id = pmv.player_id
        WHERE p.team_id = ?
        ORDER BY 
            -- Order by position generally (G, D, M, F)
            CASE p.position_group 
                WHEN 'Goalkeeper' THEN 1
                WHEN 'Defender' THEN 2
                WHEN 'Midfielder' THEN 3
                WHEN 'Forward' THEN 4
                ELSE 5
            END,
            p.shirt_number
    """
    rows = db.execute(query, (team_id,)).fetchall()
    return [dict(row) for row in rows]

def get_team_next_match(db: sqlite3.Connection, team_id: int) -> Optional[Dict[str, Any]]:
    """Fetch the next scheduled match for a team."""
    query = """
        SELECT 
            m.match_date,
            m.match_id,
            CASE WHEN m.home_team_id = ? THEN 'H' ELSE 'A' END as home_away,
            CASE WHEN m.home_team_id = ? THEN away_t.name ELSE home_t.name END as opponent_name,
            CASE WHEN m.home_team_id = ? THEN away_t.logo_url ELSE home_t.logo_url END as opponent_logo_url
        FROM matches m
        JOIN teams home_t ON m.home_team_id = home_t.team_id
        JOIN teams away_t ON m.away_team_id = away_t.team_id
        WHERE (m.home_team_id = ? OR m.away_team_id = ?)
          AND m.status = 'scheduled'
          AND m.season_id = ?
        ORDER BY m.match_date ASC
        LIMIT 1
    """
    row = db.execute(query, (team_id, team_id, team_id, team_id, team_id, ACTIVE_SEASON_ID)).fetchone()
    return dict(row) if row else None

def get_team_metrics(
    db: sqlite3.Connection,
    tournament: Optional[str] = None,
    venue: str = "all",
    context_filter: str = "all"
) -> List[Dict[str, Any]]:
    """
    Fetch aggregate metrics for all 18 active Liga 1 teams, optionally filtered by tournament (Apertura | Clausura),
    venue (all | home | away), and context_filter (all | vs_elite | vs_rest | altitude | sea_level).
    Returns metrics calculated from pre-aggregated team_match_metrics table under 10ms.
    """
    where_clauses = ["tmm.season_id = ?", "m.season_id = ?", "m.status = 'played'"]
    params: List[Any] = [ACTIVE_SEASON_ID, ACTIVE_SEASON_ID]

    if tournament and tournament.strip().lower() in ('apertura', 'clausura'):
        normalized_tourn = 'Apertura' if tournament.strip().lower() == 'apertura' else 'Clausura'
        where_clauses.append("tmm.tournament = ?")
        params.append(normalized_tourn)

    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue == "home":
        where_clauses.append("tmm.is_home = 1")
    elif norm_venue == "away":
        where_clauses.append("tmm.is_home = 0")

    ctx_clause, ctx_params = _build_context_clause(context_filter, table_alias="tmm")
    if ctx_clause:
        where_clauses.append(ctx_clause.lstrip("AND "))
        params.extend(ctx_params)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    query = f"""
        SELECT 
            t.team_id,
            t.name,
            t.short_name,
            t.primary_color,
            t.logo_url,
            COUNT(tmm.match_id) as matches_played,
            SUM(CASE WHEN tmm.result = 'W' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN tmm.result = 'D' THEN 1 ELSE 0 END) as draws,
            SUM(CASE WHEN tmm.result = 'L' THEN 1 ELSE 0 END) as losses,
            COALESCE(SUM(tmm.points), 0) as points,
            ROUND(CAST(COALESCE(SUM(tmm.points), 0) AS FLOAT) / NULLIF(COUNT(tmm.match_id), 0), 2) as points_per_match,
            COALESCE(SUM(tmm.goals_for), 0) as goals_scored,
            COALESCE(SUM(tmm.goals_against), 0) as goals_conceded,
            COALESCE(SUM(tmm.goals_for), 0) - COALESCE(SUM(tmm.goals_against), 0) as goal_difference,

            -- A. Ofensivas / Tiro
            COALESCE(SUM(tmm.shots_for), 0) as total_shots,
            COALESCE(SUM(tmm.shots_on_target_for), 0) as shots_on_target,
            COALESCE(SUM(tmm.shots_inside_box_for), 0) as shots_inside_box,
            COALESCE(SUM(tmm.shots_outside_box_for), 0) as shots_outside_box,
            ROUND(COALESCE(SUM(tmm.xg_for), 0.0), 2) as xg,
            ROUND(COALESCE(SUM(tmm.npxg_for), 0.0), 2) as npxg,
            ROUND(COALESCE(SUM(tmm.xg_for), 0.0) / NULLIF(CAST(SUM(tmm.shots_for) AS FLOAT), 0), 2) as xg_per_shot,
            ROUND(COALESCE(SUM(tmm.goals_for), 0) - COALESCE(SUM(tmm.xg_for), 0.0), 2) as goals_minus_xg,
            ROUND((CAST(COALESCE(SUM(tmm.goals_for), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.shots_for), 0), 1) as conversion_rate_pct,

            -- B. Circulación y Progresión
            ROUND((CAST(COALESCE(SUM(tmm.passes_completed), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.passes_completed) + SUM(tmm.opp_passes_completed), 0), 1) as possession_pct,
            COALESCE(SUM(tmm.passes_completed), 0) as passes_completed,
            COALESCE(SUM(tmm.passes_total), 0) as passes_total,
            ROUND((CAST(COALESCE(SUM(tmm.passes_completed), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.passes_total), 0), 1) as pass_accuracy_pct,
            COALESCE(SUM(tmm.progressive_passes), 0) as progressive_passes,
            COALESCE(SUM(tmm.final_third_passes_for), 0) as passes_into_final_third,
            COALESCE(SUM(tmm.passes_into_box), 0) as passes_into_box,
            COALESCE(SUM(tmm.crosses_completed), 0) as crosses_completed,
            COALESCE(SUM(tmm.progressive_carries), 0) as progressive_carries,
            COALESCE(SUM(tmm.successful_dribbles), 0) as successful_dribbles,

            -- C. Dominio Territorial y Estilo
            ROUND((CAST(COALESCE(SUM(tmm.final_third_passes_for), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.final_third_passes_for) + SUM(tmm.final_third_passes_against), 0), 1) as field_tilt,
            ROUND((CAST(COALESCE(SUM(tmm.final_third_passes_for), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.final_third_passes_for) + SUM(tmm.final_third_passes_against), 0), 1) as field_tilt_pct,
            ROUND((CAST(COALESCE(SUM(tmm.forward_passes), 0) AS FLOAT) * 100.0) / NULLIF(SUM(tmm.passes_total), 0), 1) as verticality_ratio_pct,
            ROUND(CAST(COALESCE(SUM(tmm.shot_dist_sum_for), 0) AS FLOAT) / NULLIF(SUM(tmm.shot_dist_count_for), 0), 1) as avg_shot_distance,

            -- D. Presión y Fase Defensiva
            ROUND(CAST(COALESCE(SUM(tmm.opp_passes_own_half), 0) AS FLOAT) / NULLIF(SUM(tmm.defensive_actions_high), 0), 2) as ppda,
            COALESCE(SUM(tmm.high_recoveries), 0) as high_recoveries,
            COALESCE(SUM(tmm.defensive_actions), 0) as defensive_actions,
            COALESCE(SUM(tmm.tackles), 0) as tackles,
            COALESCE(SUM(tmm.interceptions), 0) as interceptions,
            COALESCE(SUM(tmm.clearances), 0) as clearances,

            -- E. Concesión / Rival
            COALESCE(SUM(tmm.shots_against), 0) as shots_conceded,
            COALESCE(SUM(tmm.shots_on_target_against), 0) as shots_on_target_conceded,
            COALESCE(SUM(tmm.shots_inside_box_against), 0) as shots_conceded_inside_box,
            ROUND(COALESCE(SUM(tmm.xg_against), 0.0), 2) as xga,
            ROUND(COALESCE(SUM(tmm.xg_for), 0.0) - COALESCE(SUM(tmm.xg_against), 0.0), 2) as xgd,
            ROUND(CAST(SUM(tmm.shots_against) AS FLOAT) / NULLIF(SUM(tmm.goals_against), 0), 1) as defensive_resistance_ratio,

            -- Compatibility & normalized per-match metrics (strict NULL preservation)
            ROUND(SUM(tmm.xg_for) / NULLIF(COUNT(tmm.xg_for), 0), 2) as xg_per_match,
            ROUND(SUM(tmm.xg_against) / NULLIF(COUNT(tmm.xg_against), 0), 2) as xga_per_match,
            ROUND(CAST(SUM(tmm.shots_for) AS FLOAT) / NULLIF(COUNT(tmm.shots_for), 0), 2) as shots_per_match,
            ROUND(CAST(SUM(tmm.shots_against) AS FLOAT) / NULLIF(COUNT(tmm.shots_against), 0), 2) as shots_conceded_per_match,
            ROUND(SUM(tmm.npxg_for) / NULLIF(COUNT(tmm.npxg_for), 0), 2) as npxg_per_match,
            ROUND(
                SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN tmm.npxg_for ELSE NULL END) /
                NULLIF(SUM(CASE WHEN (tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0) AND tmm.npxg_for IS NOT NULL THEN 1 ELSE 0 END), 0),
                3
            ) as npxg_xt_pg,
            ROUND(CAST(SUM(tmm.high_recoveries) AS FLOAT) / NULLIF(COUNT(tmm.high_recoveries), 0), 2) as high_recoveries_per_match,
            ROUND(CAST(SUM(tmm.defensive_actions) AS FLOAT) / NULLIF(COUNT(tmm.defensive_actions), 0), 2) as defensive_actions_per_match,
            ROUND(CAST(SUM(tmm.passes_into_box) AS FLOAT) / NULLIF(COUNT(tmm.passes_into_box), 0), 2) as passes_into_box_per_match,
            ROUND(CAST(COALESCE(SUM(tmm.shots_for), 0) AS FLOAT) / NULLIF(SUM(tmm.goals_for), 0), 2) as conversion_ratio,
            SUM(tmm.shots_for) as _raw_shots_for,
            SUM(tmm.npxg_for) as _raw_npxg_for,

            -- Expected Threat (xT v1.1-xt, strict NULL preservation when xt_matches_played == 0)
            SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) as xt_matches_played,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_pass_pos), 3) ELSE NULL END as xt_pass_pos,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_carry_pos), 3) ELSE NULL END as xt_carry_pos,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_total_pos), 3) ELSE NULL END as xt_total_pos,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_total_net), 3) ELSE NULL END as xt_total_net,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_against_pos), 3) ELSE NULL END as xt_against_pos,
            CASE WHEN SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END) > 0
                THEN ROUND(SUM(tmm.xt_against_net), 3) ELSE NULL END as xt_against_net,
            ROUND(
                SUM(tmm.xt_pass_pos) /
                NULLIF(SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END), 0),
                3
            ) as xt_pass_pos_pg,
            ROUND(
                SUM(tmm.xt_carry_pos) /
                NULLIF(SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END), 0),
                3
            ) as xt_carry_pos_pg,
            ROUND(
                SUM(tmm.xt_total_pos) /
                NULLIF(SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END), 0),
                3
            ) as xt_total_pos_pg,
            ROUND(
                SUM(tmm.xt_total_net) /
                NULLIF(SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END), 0),
                3
            ) as xt_total_net_pg,
            ROUND(
                SUM(tmm.xt_against_pos) /
                NULLIF(SUM(CASE WHEN tmm.xt_total_pos > 0 OR tmm.xt_against_pos > 0 THEN 1 ELSE 0 END), 0),
                3
            ) as xt_against_pos_pg

        FROM teams t
        JOIN team_match_metrics tmm ON t.team_id = tmm.team_id
        JOIN matches m ON tmm.match_id = m.match_id
        {where_sql}
        GROUP BY t.team_id, t.name, t.short_name, t.primary_color, t.logo_url
        ORDER BY points DESC, goal_difference DESC, goals_scored DESC
    """
    rows = db.execute(query, tuple(params)).fetchall()

    # Set-piece xG and penalty-shot aggregation per team for the filtered cohort
    sp_placeholders = ",".join("?" for _ in SET_PIECE_SITUATIONS)
    sp_where = [
        "m.status = 'played'",
        "m.season_id = ?",
    ]
    sp_params: List[Any] = list(SET_PIECE_SITUATIONS) + [ACTIVE_SEASON_ID]
    tourn_expr = _build_tournament_expr(db, match_alias="m")
    if tournament and tournament.strip().lower() in ('apertura', 'clausura'):
        target_tourn = 'Apertura' if tournament.strip().lower() == 'apertura' else 'Clausura'
        sp_where.append(f"{tourn_expr} = ?")
        sp_params.append(target_tourn)
    if norm_venue == "home":
        sp_where.append("ps.is_home = 1")
    elif norm_venue == "away":
        sp_where.append("ps.is_home = 0")

    cf = (context_filter or "all").strip().lower()
    elite_placeholders = ",".join("?" for _ in ELITE_TEAM_IDS)
    altitude_placeholders = ",".join("?" for _ in ALTITUDE_TEAM_IDS)
    if cf == "vs_elite":
        sp_where.append(f"(CASE WHEN ps.is_home = 1 THEN m.away_team_id ELSE m.home_team_id END) IN ({elite_placeholders})")
        sp_params.extend(list(ELITE_TEAM_IDS))
    elif cf == "vs_rest":
        sp_where.append(f"(CASE WHEN ps.is_home = 1 THEN m.away_team_id ELSE m.home_team_id END) NOT IN ({elite_placeholders})")
        sp_params.extend(list(ELITE_TEAM_IDS))
    elif cf == "altitude":
        sp_where.append(f"m.home_team_id IN ({altitude_placeholders})")
        sp_params.extend(list(ALTITUDE_TEAM_IDS))
    elif cf == "sea_level":
        sp_where.append(f"m.home_team_id NOT IN ({altitude_placeholders})")
        sp_params.extend(list(ALTITUDE_TEAM_IDS))

    sp_sql = f"""
        SELECT 
            (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) as team_id,
            ROUND(
                SUM(
                    CASE WHEN LOWER(COALESCE(ps.situation, '')) IN ({sp_placeholders})
                    THEN COALESCE(psx.calculated_xg, 0.0) ELSE 0.0 END
                ),
                2
            ) as set_piece_xg,
            SUM(CASE WHEN LOWER(COALESCE(ps.situation, '')) = 'penalty' THEN 1 ELSE 0 END) as penalty_shots
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE {' AND '.join(sp_where)}
        GROUP BY team_id
    """
    sp_rows = db.execute(sp_sql, tuple(sp_params)).fetchall()
    shot_meta_map = {
        r["team_id"]: {
            "set_piece_xg": float(r["set_piece_xg"] or 0.0),
            "penalty_shots": int(r["penalty_shots"] or 0),
        }
        for r in sp_rows
    }

    results = []
    for row in rows:
        d = dict(row)
        tid = d["team_id"]
        raw_shots = d.pop("_raw_shots_for", None)
        raw_npxg = d.pop("_raw_npxg_for", None)
        mp = int(d.get("matches_played") or 0)
        shot_meta = shot_meta_map.get(tid)
        sp_xg = shot_meta["set_piece_xg"] if shot_meta is not None else 0.0
        pen_shots = shot_meta["penalty_shots"] if shot_meta is not None else 0
        d["set_piece_xg"] = sp_xg
        d["set_piece_xg_p90"] = round(sp_xg / mp, 2) if mp > 0 else None
        d["set_piece_xg_per_match"] = round(sp_xg / mp, 2) if mp > 0 else None
        prog_per_match = round(float(d.get("progressive_passes") or 0) / mp, 1) if mp > 0 else None
        f3_per_match = round(float(d.get("passes_into_final_third") or 0) / mp, 1) if mp > 0 else None
        d["progressive_passes_p90"] = prog_per_match
        d["progressive_passes_per_match"] = prog_per_match
        d["final_third_passes_p90"] = f3_per_match
        d["final_third_passes_per_match"] = f3_per_match
        if raw_npxg is not None and raw_shots is not None:
            np_shots = int(raw_shots) - pen_shots
            d["npxg_per_shot"] = round(float(raw_npxg) / np_shots, 3) if np_shots > 0 else None
        else:
            d["npxg_per_shot"] = None
        results.append(d)

    return results

def get_team_shot_zones(
    db: sqlite3.Connection,
    team_id: int,
    tournament: Optional[str] = None,
    include_penalties: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Fetch spatial shot distribution for a team across a 5x6 pitch grid (rows x cols)
    for both shots taken (attacking) and shots conceded (defending).
    Depth bins are classified in real meters (x_m = coord_x * 1.05) and inside-box
    classification uses FIFA rectangular penalty-area geometry (x_m <= 16.5 and
    abs(y_m - 34.0) <= 20.16). Penalties are excluded by default.
    """
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None
    team_name = team_row["name"]

    params: List[Any] = [ACTIVE_SEASON_ID, team_id, team_id]
    tourn_clause = ""
    if tournament and tournament.strip().lower() in ('apertura', 'clausura'):
        normalized_tourn = 'Apertura' if tournament.strip().lower() == 'apertura' else 'Clausura'
        tourn_expr = _build_tournament_expr(db, match_alias="m")
        tourn_clause = f"AND {tourn_expr} = ?"
        params.append(normalized_tourn)

    penalty_clause = "" if include_penalties else "AND LOWER(COALESCE(ps.situation, '')) != 'penalty'"

    query = f"""
        SELECT 
            ps.coord_x,
            ps.coord_y,
            ps.distance_m,
            ps.situation,
            ps.shot_type,
            COALESCE(psx.calculated_xg, 0.0) as xg,
            CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END as shooting_team_id,
            CASE WHEN ps.is_home = 1 THEN m.away_team_id ELSE m.home_team_id END as defending_team_id
        FROM matches m
        JOIN player_shots ps ON m.match_id = ps.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE m.season_id = ?
          AND m.status = 'played'
          AND (m.home_team_id = ? OR m.away_team_id = ?)
          {tourn_clause}
          {penalty_clause}
    """
    rows = db.execute(query, tuple(params)).fetchall()

    shots_taken_raw = []
    shots_conceded_raw = []
    for r in rows:
        d = dict(r)
        if d["shooting_team_id"] == team_id:
            shots_taken_raw.append(d)
        if d["defending_team_id"] == team_id:
            shots_conceded_raw.append(d)

    # 5 width columns (0-100%) x 6 depth rows in real meters (x_m = coord_x * 1.05)
    x_bins = [0.0, 6.0, 12.0, 18.0, 25.0, 35.0, 120.0]
    y_bins = [0.0, 20.0, 40.0, 60.0, 80.0, 100.1]

    def _to_x_m(coord_x: float) -> float:
        return float(coord_x) * (PITCH_LENGTH_M / 100.0)

    def _to_y_m(coord_y: float) -> float:
        return float(coord_y) * (PITCH_WIDTH_M / 100.0)

    def bin_shots(shot_list: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], int, float]:
        total_shots = len(shot_list)
        total_xg = sum(s["xg"] for s in shot_list)
        cells = []
        for r_idx in range(6):
            x_min, x_max = x_bins[r_idx], x_bins[r_idx + 1]
            for c_idx in range(5):
                y_min, y_max = y_bins[c_idx], y_bins[c_idx + 1]
                zone_shots = [
                    s for s in shot_list
                    if (s["coord_x"] is not None and s["coord_y"] is not None)
                    and x_min <= _to_x_m(s["coord_x"]) < x_max
                    and y_min <= float(s["coord_y"]) < y_max
                ]
                count = len(zone_shots)
                c_xg = sum(s["xg"] for s in zone_shots)
                c_goals = sum(1 for s in zone_shots if str(s["shot_type"]).lower() == 'goal')
                cells.append({
                    "zone_id": r_idx * 5 + c_idx,
                    "row": r_idx,
                    "col": c_idx,
                    "x_min": x_min,
                    "x_max": x_max,
                    "y_min": y_min,
                    "y_max": y_max,
                    "count": count,
                    "xg": round(c_xg, 3),
                    "xg_per_shot": round(c_xg / count, 3) if count > 0 else 0.0,
                    "pct_of_total": round((count / total_shots * 100), 2) if total_shots > 0 else 0.0,
                    "goals": c_goals
                })
        return cells, total_shots, round(total_xg, 2)

    def compute_tactics(shot_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        total = len(shot_list)
        if total == 0:
            return {
                "total_shots": 0,
                "non_penalty_shots": 0,
                "avg_distance_m": None,
                "pct_inside_box": None,
                "pct_set_piece": None,
                "pct_fast_break": None,
            }
        non_penalty = sum(1 for s in shot_list if str(s.get("situation") or "").lower() != "penalty")
        valid_dists = [s["distance_m"] for s in shot_list if s.get("distance_m") is not None]
        avg_dist: Optional[float] = round(sum(valid_dists) / len(valid_dists), 1) if valid_dists else None
        valid_coord_shots = [
            s for s in shot_list
            if s.get("coord_x") is not None and s.get("coord_y") is not None
        ]
        inside_box = sum(
            1
            for s in valid_coord_shots
            if _to_x_m(s["coord_x"]) <= PENALTY_BOX_LENGTH_M
            and abs(_to_y_m(s["coord_y"]) - (PITCH_WIDTH_M / 2.0)) <= PENALTY_BOX_HALF_WIDTH_M
        )
        pct_inside_box: Optional[float] = (
            round((inside_box * 100.0) / len(valid_coord_shots), 1) if valid_coord_shots else None
        )
        set_piece_situations = set(SET_PIECE_SITUATIONS)
        set_pieces = sum(1 for s in shot_list if str(s.get("situation") or "").lower() in set_piece_situations)
        fast_breaks = sum(1 for s in shot_list if str(s.get("situation") or "").lower() == "fast-break")

        return {
            "total_shots": total,
            "non_penalty_shots": non_penalty,
            "avg_distance_m": avg_dist,
            "pct_inside_box": pct_inside_box,
            "pct_set_piece": round((set_pieces * 100.0) / total, 1),
            "pct_fast_break": round((fast_breaks * 100.0) / total, 1),
        }

    taken_cells, t_count, t_xg = bin_shots(shots_taken_raw)
    conceded_cells, c_count, c_xg = bin_shots(shots_conceded_raw)

    return {
        "team_id": team_id,
        "team_name": team_name,
        "tournament": tournament or "All",
        "include_penalties": bool(include_penalties),
        "total_shots_taken": t_count,
        "total_xg_taken": t_xg,
        "total_shots_conceded": c_count,
        "total_xg_conceded": c_xg,
        "grid": {"rows": 6, "cols": 5},
        "shots_taken": taken_cells,
        "shots_conceded": conceded_cells,
        "tactics_taken": compute_tactics(shots_taken_raw),
        "tactics_conceded": compute_tactics(shots_conceded_raw)
    }

TEAM_TRICODES: Dict[int, str] = {
    2311: "ALI",
    2305: "UNI",
    2302: "CRI",
    2308: "MEL",
    63760: "CUS",
    2301: "CIE",
    335557: "ADT",
    282538: "GRA",
    2307: "AAT",
    2312: "SBO",
    33895: "SHU",
    252254: "CHA",
    458584: "GAR",
    87854: "UTC",
    213609: "COM",
    511206: "JPA",
    1082002: "CAJ",
    492848: "MOQ",
}

def get_team_tricode(team_id: Optional[int], team_name: Optional[str]) -> str:
    """Resolve 3-letter uppercase tricode for a team."""
    if team_id and team_id in TEAM_TRICODES:
        return TEAM_TRICODES[team_id]
    if not team_name:
        return "L1"
    name = team_name.lower()
    if "alianza lima" in name: return "ALI"
    if "universitario" in name: return "UNI"
    if "cristal" in name: return "CRI"
    if "melgar" in name: return "MEL"
    if "cusco" in name: return "CUS"
    if "cienciano" in name: return "CIE"
    if "adt" in name or "tarma" in name: return "ADT"
    if "grau" in name: return "GRA"
    if "sullana" in name or "atlético" in name or "atletico" in name: return "AAT"
    if "boys" in name: return "SBO"
    if "huancayo" in name: return "SHU"
    if "chankas" in name: return "CHA"
    if "garcilaso" in name: return "GAR"
    if "utc" in name: return "UTC"
    if "comerciantes" in name: return "COM"
    if "juan pablo" in name: return "JPA"
    if "cajamarca" in name: return "CAJ"
    if "moquegua" in name: return "MOQ"
    return team_name[:3].upper()

def get_team_matches(
    db: sqlite3.Connection,
    team_id: int,
    tournament: Optional[str] = "all",
    venue: str = "all",
    context_filter: str = "all",
) -> Optional[List[Dict[str, Any]]]:
    """Fetch all played matches for a team with scores, opponent info, and formatted labels."""
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None

    tourn_expr = _build_tournament_expr(db, match_alias="m")
    tourn_clause = ""
    params: List[Any] = [team_id, team_id, ACTIVE_SEASON_ID]
    if tournament and tournament.strip().lower() in ("apertura", "clausura"):
        norm_tourn = "Apertura" if tournament.strip().lower() == "apertura" else "Clausura"
        tourn_clause = f"AND {tourn_expr} = ?"
        params.append(norm_tourn)

    venue_clause = ""
    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue == "home":
        venue_clause = "AND m.home_team_id = ?"
        params.append(team_id)
    elif norm_venue == "away":
        venue_clause = "AND m.away_team_id = ?"
        params.append(team_id)

    ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
    params.extend(ctx_params)

    query = f"""
        SELECT 
            m.match_id,
            m.round,
            m.match_date,
            m.home_team_id,
            m.away_team_id,
            m.home_score,
            m.away_score,
            {tourn_expr} as tournament,
            ht.name as ht_name,
            ht.short_name as ht_short_name,
            at.name as at_name,
            at.short_name as at_short_name
        FROM matches m
        JOIN teams ht ON m.home_team_id = ht.team_id
        JOIN teams at ON m.away_team_id = at.team_id
        WHERE (m.home_team_id = ? OR m.away_team_id = ?) 
          AND m.status = 'played'
          AND m.season_id = ?
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        ORDER BY m.match_date DESC, m.round DESC
    """
    rows = db.execute(query, params).fetchall()

    results = []
    for r in rows:
        is_home = (r["home_team_id"] == team_id)
        opp_id = r["away_team_id"] if is_home else r["home_team_id"]
        opp_name = (r["at_short_name"] or r["at_name"]) if is_home else (r["ht_short_name"] or r["ht_name"])
        opp_tri = get_team_tricode(opp_id, opp_name)
        team_score = r["home_score"] if is_home else r["away_score"]
        opp_score = r["away_score"] if is_home else r["home_score"]

        rnd = r["round"]
        prefix = f"F{rnd}: " if rnd is not None else ""
        score_str = f" ({team_score}-{opp_score})" if team_score is not None and opp_score is not None else ""
        label = f"{prefix}vs {opp_name}{score_str}"

        date_str = r["match_date"][:10] if r["match_date"] else ""

        results.append({
            "match_id": r["match_id"],
            "round": rnd,
            "tournament": r["tournament"],
            "date": date_str,
            "opponent_id": opp_id,
            "opponent_name": opp_name,
            "opponent_tricode": opp_tri,
            "is_home": is_home,
            "team_score": team_score,
            "opponent_score": opp_score,
            "label": label
        })

    return results

def get_team_pass_network(
    db: sqlite3.Connection,
    team_id: int,
    tournament: Optional[str] = "all",
    match_id: Optional[int] = None,
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """
    Compute pass network for a team's Base XI (cumulative tournament scope)
    or for a single match (exact 11 starters of that fixture).
    Calculates average (x, y) coordinates for nodes, successful pass volume between pairs,
    and identifies defensive pivot nodes with transition exposure warning (< 2.0 def actions/90).
    """
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None

    tourn_expr = _build_tournament_expr(db, match_alias="m")

    # Case A: Single match pass network
    if match_id is not None:
        match_row = db.execute(f"""
            SELECT m.match_id, m.match_date, m.home_team_id, m.away_team_id,
                   {tourn_expr} as tournament
            FROM matches m
            WHERE m.match_id = ? AND (m.home_team_id = ? OR m.away_team_id = ?) AND m.status = 'played'
              AND m.season_id = ?
        """, (match_id, team_id, team_id, ACTIVE_SEASON_ID)).fetchone()
        if not match_row:
            return None
        match_tourn = match_row["tournament"]

        # Select exact 11 starters of that specific fixture (strictly scoped to pms.team_id = ?)
        # Prioritize confirmed starters (was_substitute = 0), then detailed tactical starters,
        # then minutes_played DESC, then pass volume.
        xi_query = """
            SELECT 
                pms.player_id,
                p.name,
                p.shirt_number,
                pms.minutes_played,
                pms.position as match_position,
                p.position as player_position,
                p.position_group
            FROM player_match_stats pms
            JOIN players p ON pms.player_id = p.player_id
            WHERE pms.match_id = ? AND pms.team_id = ?
            ORDER BY 
                CASE 
                    WHEN pms.was_substitute = 0 THEN 0
                    WHEN pms.was_substitute = 1 THEN 2
                    ELSE 1
                END ASC,
                COALESCE(pms.minutes_played, 0) DESC,
                (SELECT COUNT(*) FROM player_passes pp WHERE pp.match_id = pms.match_id AND pp.player_id = pms.player_id) DESC,
                pms.player_id ASC
            LIMIT 11
        """
        xi_rows = db.execute(xi_query, (match_id, team_id)).fetchall()
        if not xi_rows:
            return {
                "team_id": team_id,
                "tournament": match_tourn,
                "match_id": match_id,
                "nodes": [],
                "edges": [],
                "edges_methodology": "spatial_proximity_proxy",
                "avg_position_source": "successful_pass_starts",
                "max_receiver_distance": MAX_PASS_RECEIVER_DISTANCE,
                "matches_count": 1,
            }

        xi_ids = [r["player_id"] for r in xi_rows]
        placeholders = ",".join("?" * len(xi_ids))

        # Query spatial pass statistics ONLY for those 11 players in this match.
        # Node centroids use successful open-play pass starts (excluding corner flags).
        stats_query = f"""
            SELECT 
                pp.player_id,
                COUNT(pp.id) as total_passes_attempted,
                SUM(CASE WHEN pp.is_successful = 1 THEN 1 ELSE 0 END) as successful_passes,
                ROUND(AVG(CASE WHEN pp.is_successful = 1 AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)) THEN pp.x_start END), 1) as x,
                ROUND(AVG(CASE WHEN pp.is_successful = 1 AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)) THEN pp.y_start END), 1) as y,
                ROUND(AVG(pp.x_start), 1) as fallback_all_x,
                ROUND(AVG(pp.y_start), 1) as fallback_all_y
            FROM player_passes pp
            WHERE pp.match_id = ? AND pp.player_id IN ({placeholders})
            GROUP BY pp.player_id
        """
        stats_rows = db.execute(stats_query, [match_id] + xi_ids).fetchall()
        stats_map = {r["player_id"]: dict(r) for r in stats_rows}

        # Query defensive actions for exposed pivot detection in this match
        def_query_a = f"""
            SELECT 
                pms.player_id,
                pms.minutes_played,
                COALESCE(pms.tackles, 0) as tackles,
                COALESCE(pms.interceptions, 0) as interceptions
            FROM player_match_stats pms
            WHERE pms.match_id = ? AND pms.team_id = ? AND pms.player_id IN ({placeholders})
        """
        def_rows_a = db.execute(def_query_a, [match_id, team_id] + xi_ids).fetchall()
        def_stats_map_a = {r["player_id"]: dict(r) for r in def_rows_a}

        # Identify pivots in this single match
        pivot_ids_a = set()
        for r in xi_rows:
            pos_cand = r["match_position"] or r["player_position"] or ""
            if pos_cand in ('CDM', 'DM', 'LDM', 'RDM'):
                pivot_ids_a.add(r["player_id"])

        nodes = []
        coords = {}
        for r in xi_rows:
            pid = r["player_id"]
            st = stats_map.get(pid, {})
            succ_passes = int(st.get("successful_passes") or 0)

            # Determine fallback coordinates based on tactical position or position_group
            pos_key = r["match_position"] or r["player_position"] or r["position_group"]
            fallback_x, fallback_y = get_position_fallback_coords(pos_key)

            raw_x = st.get("x") if st.get("x") is not None else st.get("fallback_all_x")
            raw_y = st.get("y") if st.get("y") is not None else st.get("fallback_all_y")
            node_x = float(raw_x) if raw_x is not None else fallback_x
            node_y = float(raw_y) if raw_y is not None else fallback_y

            nodes.append({
                "player_id": pid,
                "name": r["name"],
                "jersey": int(r["shirt_number"]) if r["shirt_number"] is not None and r["shirt_number"] > 0 else None,
                "x": node_x,
                "y": node_y,
                "total_passes": succ_passes
            })
            coords[pid] = (node_x, node_y)

        # Fallback pivot if none found with explicit CDM labels
        if not pivot_ids_a:
            midfielders_a = [r for r in xi_rows if (r["position_group"] == "Midfielder" or r["player_position"] == "M")]
            if midfielders_a:
                lowest_mid_a = min(midfielders_a, key=lambda m_p: coords.get(m_p["player_id"], (50.0, 50.0))[0])
                pivot_ids_a.add(lowest_mid_a["player_id"])

        for n in nodes:
            pid = n["player_id"]
            is_p = pid in pivot_ids_a
            ds = def_stats_map_a.get(pid, {})
            mins = int(ds.get("minutes_played") or 0)
            actions = int(ds.get("tackles") or 0) + int(ds.get("interceptions") or 0)
            def_p90 = round((actions * 90.0) / mins, 2) if mins > 0 else None
            n["is_pivot"] = is_p
            n["defensive_actions_p90"] = def_p90 if is_p else None
            n["is_exposed_pivot"] = bool(is_p and def_p90 is not None and def_p90 < 2.0)

        # Successful passes made ONLY by those 11 players in this match
        passes_query = f"""
            SELECT pp.player_id, pp.x_end, pp.y_end
            FROM player_passes pp
            WHERE pp.match_id = ? AND pp.is_successful = 1
              AND pp.player_id IN ({placeholders})
        """
        passes_rows = db.execute(passes_query, [match_id] + xi_ids).fetchall()

        max_dist_sq = MAX_PASS_RECEIVER_DISTANCE ** 2
        edges_dict = defaultdict(int)
        for p in passes_rows:
            passer_id = p["player_id"]
            x_end = p["x_end"]
            y_end = p["y_end"]
            if x_end is None or y_end is None:
                continue

            candidates = [pid for pid in xi_ids if pid != passer_id]
            best_cand = None
            min_d = float("inf")
            for cand in candidates:
                cx, cy = coords[cand]
                d = (cx - x_end) ** 2 + (cy - y_end) ** 2
                if d < min_d:
                    min_d = d
                    best_cand = cand
            if best_cand is not None and min_d <= max_dist_sq:
                edges_dict[(passer_id, best_cand)] += 1

        edges = [
            {
                "passer_id": k[0],
                "receiver_id": k[1],
                "pass_count": v,
                "passes_per_match": float(v),
            }
            for k, v in edges_dict.items()
            if v >= 1
        ]
        edges.sort(key=lambda x: x["pass_count"], reverse=True)

        return {
            "team_id": team_id,
            "tournament": match_tourn,
            "match_id": match_id,
            "nodes": nodes,
            "edges": edges,
            "edges_methodology": "spatial_proximity_proxy",
            "avg_position_source": "successful_pass_starts",
            "max_receiver_distance": MAX_PASS_RECEIVER_DISTANCE,
            "matches_count": 1,
        }

    # Case B: Cumulative tournament scope (default)
    tourn_clause = ""
    tourn_param: List[Any] = []
    normalized_tourn = "all"
    if tournament and tournament.strip().lower() in ("apertura", "clausura"):
        normalized_tourn = "Apertura" if tournament.strip().lower() == "apertura" else "Clausura"
        tourn_clause = f"AND {tourn_expr} = ?"
        tourn_param = [normalized_tourn]

    venue_clause = ""
    venue_param: List[Any] = []
    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue == "home":
        venue_clause = "AND m.home_team_id = ?"
        venue_param = [team_id]
    elif norm_venue == "away":
        venue_clause = "AND m.away_team_id = ?"
        venue_param = [team_id]

    ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
    params: List[Any] = [team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    mc_query = f"""
        SELECT COUNT(DISTINCT m.match_id) as matches_count
        FROM matches m
        WHERE (m.home_team_id = ? OR m.away_team_id = ?)
          AND m.status = 'played'
          AND m.season_id = ?
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    mc_row = db.execute(mc_query, [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params).fetchone()
    cohort_matches_count = int(mc_row["matches_count"] or 0) if mc_row else 0

    # 1. Strictly query Top 11 starters (was_substitute = 0) by total minutes played
    xi_query = f"""
        SELECT 
            pms.player_id,
            p.name,
            p.shirt_number,
            p.position,
            p.position_group,
            SUM(pms.minutes_played) as total_minutes
        FROM player_match_stats pms
        JOIN players p ON pms.player_id = p.player_id
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY pms.player_id, p.name, p.shirt_number, p.position, p.position_group
        HAVING SUM(pms.minutes_played) > 0
        ORDER BY total_minutes DESC
        LIMIT 11
    """
    xi_rows = db.execute(xi_query, params).fetchall()
    if not xi_rows:
        return {
            "team_id": team_id,
            "tournament": normalized_tourn,
            "match_id": None,
            "nodes": [],
            "edges": [],
            "edges_methodology": "spatial_proximity_proxy",
            "avg_position_source": "successful_pass_starts",
            "max_receiver_distance": MAX_PASS_RECEIVER_DISTANCE,
            "matches_count": cohort_matches_count,
        }

    xi_ids = [r["player_id"] for r in xi_rows]
    placeholders = ",".join("?" * len(xi_ids))

    # Base params for match-filtered queries 2, 3, 4
    filter_params = [team_id, ACTIVE_SEASON_ID] + xi_ids + tourn_param + venue_param + ctx_params

    # 2. Query spatial pass statistics ONLY for those 11 starters
    stats_query = f"""
        SELECT 
            pp.player_id,
            COUNT(pp.id) as total_passes_attempted,
            SUM(CASE WHEN pp.is_successful = 1 THEN 1 ELSE 0 END) as successful_passes,
            ROUND(AVG(CASE WHEN pp.is_successful = 1 AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)) THEN pp.x_start END), 1) as x,
            ROUND(AVG(CASE WHEN pp.is_successful = 1 AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)) THEN pp.y_start END), 1) as y,
            ROUND(AVG(pp.x_start), 1) as fallback_all_x,
            ROUND(AVG(pp.y_start), 1) as fallback_all_y
        FROM player_passes pp
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        JOIN matches m ON pp.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          AND pp.player_id IN ({placeholders})
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY pp.player_id
    """
    stats_rows = db.execute(stats_query, filter_params).fetchall()
    stats_map = {r["player_id"]: dict(r) for r in stats_rows}

    # Query defensive actions for exposed pivot detection across the cohort
    def_query_b = f"""
        SELECT 
            pms.player_id,
            SUM(pms.minutes_played) as total_minutes,
            SUM(COALESCE(pms.tackles, 0)) as total_tackles,
            SUM(COALESCE(pms.interceptions, 0)) as total_interceptions
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          AND pms.player_id IN ({placeholders})
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY pms.player_id
    """
    def_rows_b = db.execute(def_query_b, filter_params).fetchall()
    def_stats_map_b = {r["player_id"]: dict(r) for r in def_rows_b}

    # Query granular tactical positions in match stats to find pivots
    gran_pos_query = f"""
        SELECT pms.player_id, pms.position, COUNT(*) as cnt
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          AND pms.player_id IN ({placeholders})
          AND pms.position NOT IN ('G', 'D', 'M', 'F')
          AND pms.position IS NOT NULL
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY pms.player_id, pms.position
        ORDER BY pms.player_id, cnt DESC
    """
    gran_rows = db.execute(gran_pos_query, filter_params).fetchall()
    player_gran_pos = {}
    for gr in gran_rows:
        if gr["player_id"] not in player_gran_pos:
            player_gran_pos[gr["player_id"]] = gr["position"]

    nodes = []
    coords = {}
    for r in xi_rows:
        pid = r["player_id"]
        st = stats_map.get(pid, {})
        succ_passes = int(st.get("successful_passes") or 0)

        fallback_x, fallback_y = get_position_fallback_coords(r["position"] or r["position_group"])
        raw_x = st.get("x") if st.get("x") is not None else st.get("fallback_all_x")
        raw_y = st.get("y") if st.get("y") is not None else st.get("fallback_all_y")
        node_x = float(raw_x) if raw_x is not None else fallback_x
        node_y = float(raw_y) if raw_y is not None else fallback_y

        nodes.append({
            "player_id": pid,
            "name": r["name"],
            "jersey": int(r["shirt_number"]) if r["shirt_number"] is not None and r["shirt_number"] > 0 else None,
            "x": node_x,
            "y": node_y,
            "total_passes": succ_passes
        })
        coords[pid] = (node_x, node_y)

    pivot_ids_b = set()
    for r in xi_rows:
        pid = r["player_id"]
        g_pos = player_gran_pos.get(pid) or r["position"] or ""
        if g_pos in ('CDM', 'DM', 'LDM', 'RDM'):
            pivot_ids_b.add(pid)

    if not pivot_ids_b:
        midfielders_b = [r for r in xi_rows if (r["position_group"] == "Midfielder" or r["position"] == "M")]
        if midfielders_b:
            lowest_mid_b = min(midfielders_b, key=lambda m_p: coords.get(m_p["player_id"], (50.0, 50.0))[0])
            pivot_ids_b.add(lowest_mid_b["player_id"])

    for node in nodes:
        pid = node["player_id"]
        is_p = pid in pivot_ids_b
        ds = def_stats_map_b.get(pid, {})
        mins = int(ds.get("total_minutes") or 0)
        actions = int(ds.get("total_tackles") or 0) + int(ds.get("total_interceptions") or 0)
        def_p90 = round((actions * 90.0) / mins, 2) if mins > 0 else None
        node["is_pivot"] = is_p
        node["defensive_actions_p90"] = def_p90 if is_p else None
        node["is_exposed_pivot"] = bool(is_p and def_p90 is not None and def_p90 < 2.0)

    mp_query = f"""
        SELECT pms.match_id, pms.player_id
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          AND pms.player_id IN ({placeholders})
          AND pms.minutes_played > 0
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    mp_rows = db.execute(mp_query, filter_params).fetchall()
    match_players = defaultdict(set)
    for r in mp_rows:
        match_players[r["match_id"]].add(r["player_id"])

    # 4. Successful passes made ONLY by the 11 starters
    passes_query = f"""
        SELECT pp.match_id, pp.player_id, pp.x_end, pp.y_end
        FROM player_passes pp
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        JOIN matches m ON pp.match_id = m.match_id
        WHERE pms.team_id = ?
          AND m.status = 'played'
          AND m.season_id = ?
          AND COALESCE(pms.was_substitute, 0) = 0
          AND pp.is_successful = 1
          AND pp.player_id IN ({placeholders})
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    passes_rows = db.execute(passes_query, filter_params).fetchall()

    max_dist_sq = MAX_PASS_RECEIVER_DISTANCE ** 2
    edges_dict = defaultdict(int)
    for p in passes_rows:
        passer_id = p["player_id"]
        m_id = p["match_id"]
        x_end = p["x_end"]
        y_end = p["y_end"]
        if x_end is None or y_end is None:
            continue

        # Candidates are strictly other XI starters who were active in that same match_id
        candidates = [pid for pid in match_players.get(m_id, set()) if pid != passer_id]
        if not candidates:
            continue

        best_cand = None
        min_d = float("inf")
        for cand in candidates:
            cx, cy = coords[cand]
            d = (cx - x_end) ** 2 + (cy - y_end) ** 2
            if d < min_d:
                min_d = d
                best_cand = cand
        if best_cand is not None and min_d <= max_dist_sq:
            edges_dict[(passer_id, best_cand)] += 1

    edges = [
        {
            "passer_id": k[0],
            "receiver_id": k[1],
            "pass_count": v,
            "passes_per_match": round(v / cohort_matches_count, 2) if cohort_matches_count > 0 else None,
        }
        for k, v in edges_dict.items()
        if v >= 1
    ]
    edges.sort(key=lambda x: x["pass_count"], reverse=True)

    return {
        "team_id": team_id,
        "tournament": normalized_tourn,
        "match_id": None,
        "nodes": nodes,
        "edges": edges,
        "edges_methodology": "spatial_proximity_proxy",
        "avg_position_source": "successful_pass_starts",
        "max_receiver_distance": MAX_PASS_RECEIVER_DISTANCE,
        "matches_count": cohort_matches_count,
    }


def _get_team_defensive_actions_impl(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    match_id: Optional[int] = None,
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """Internal implementation for defensive data retrieval and block height calculations."""
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None

    tourn_expr = _build_tournament_expr(db, match_alias="m")

    # Case A: Single match defensive actions
    if match_id is not None:
        match_row = db.execute(f"""
            SELECT m.match_id, m.match_date, m.home_team_id, m.away_team_id,
                   {tourn_expr} as tournament
            FROM matches m
            WHERE m.match_id = ? AND (m.home_team_id = ? OR m.away_team_id = ?) AND m.status = 'played'
              AND m.season_id = ?
        """, (match_id, team_id, team_id, ACTIVE_SEASON_ID)).fetchone()
        if not match_row:
            return None
        scope_tournament = match_row["tournament"]
        scope_match_id = match_id
        matches_count = 1

        query = """
            SELECT 
                pda.id as event_id,
                pda.action_type,
                pda.x,
                pda.y,
                p.name as player_name,
                p.shirt_number as jersey,
                p.position_group
            FROM player_defensive_actions pda
            JOIN player_match_stats pms ON pda.match_id = pms.match_id AND pda.player_id = pms.player_id
            JOIN players p ON pda.player_id = p.player_id
            JOIN matches m ON pda.match_id = m.match_id
            WHERE pms.team_id = ? AND pda.match_id = ?
              AND m.status = 'played'
              AND LOWER(pda.action_type) IN (
                  'tackle', 'won_tackle', 'lost_tackle', 'interception', 'clearance',
                  'block', 'blocked_pass', 'ball-recovery', 'recovery', 'foul', 'foul-committed', 'foul_committed'
              )
            ORDER BY pda.id ASC
        """
        rows = db.execute(query, (team_id, match_id)).fetchall()

    # Case B: Cumulative tournament scope
    else:
        tourn_clause = ""
        tourn_param: List[Any] = []
        normalized_tourn = "all"
        if tournament and tournament.strip().lower() in ("apertura", "clausura"):
            normalized_tourn = "Apertura" if tournament.strip().lower() == "apertura" else "Clausura"
            tourn_clause = f"AND {tourn_expr} = ?"
            tourn_param = [normalized_tourn]

        venue_clause = ""
        venue_param: List[Any] = []
        norm_venue = venue.strip().lower() if venue else "all"
        if norm_venue == "home":
            venue_clause = "AND m.home_team_id = ?"
            venue_param = [team_id]
        elif norm_venue == "away":
            venue_clause = "AND m.away_team_id = ?"
            venue_param = [team_id]

        ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")

        scope_tournament = normalized_tourn
        scope_match_id = None

        mc_row = db.execute(
            f"""
            SELECT COUNT(DISTINCT m.match_id) as cnt
            FROM matches m
            WHERE (m.home_team_id = ? OR m.away_team_id = ?)
              AND m.status = 'played'
              AND m.season_id = ?
              {tourn_clause}
              {venue_clause}
              {ctx_clause}
            """,
            [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params,
        ).fetchone()
        matches_count = int(mc_row["cnt"] or 0) if mc_row else 0

        params: List[Any] = [team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params
        query = f"""
            SELECT 
                pda.id as event_id,
                pda.action_type,
                pda.x,
                pda.y,
                p.name as player_name,
                p.shirt_number as jersey,
                p.position_group
            FROM player_defensive_actions pda
            JOIN player_match_stats pms ON pda.match_id = pms.match_id AND pda.player_id = pms.player_id
            JOIN players p ON pda.player_id = p.player_id
            JOIN matches m ON pda.match_id = m.match_id
            WHERE pms.team_id = ?
              AND m.status = 'played'
              AND m.season_id = ?
              AND LOWER(pda.action_type) IN (
                  'tackle', 'won_tackle', 'lost_tackle', 'interception', 'clearance',
                  'block', 'blocked_pass', 'ball-recovery', 'recovery', 'foul', 'foul-committed', 'foul_committed'
              )
              {tourn_clause}
              {venue_clause}
              {ctx_clause}
            ORDER BY pda.id ASC
        """
        rows = db.execute(query, params).fetchall()

    events = []
    gk_flags = []
    for r in rows:
        if r["x"] is None or r["y"] is None:
            continue
        raw_action = (r["action_type"] or "").strip().lower()
        is_gk = (r["position_group"] or "").strip().lower() == "goalkeeper"
        is_success = True

        if raw_action in ("won_tackle", "tackle"):
            ev_type = "won_tackle"
            is_success = True
        elif raw_action == "lost_tackle":
            ev_type = "lost_tackle"
            is_success = False
        elif raw_action == "interception":
            ev_type = "interception"
            is_success = True
        elif raw_action == "clearance":
            ev_type = "clearance"
            is_success = True
        elif raw_action in ("block", "blocked_pass"):
            ev_type = "blocked_pass"
            is_success = True
        elif "recovery" in raw_action:
            ev_type = "recovery"
            is_success = True
        elif "foul" in raw_action:
            ev_type = "foul"
            is_success = False
        else:
            continue

        norm_x = round(max(0.0, min(100.0, float(r["x"]))), 1)
        norm_y = round(max(0.0, min(100.0, float(r["y"]))), 1)
        jersey = int(r["jersey"]) if r["jersey"] is not None and r["jersey"] > 0 else None

        events.append({
            "event_id": r["event_id"],
            "type": ev_type,
            "x": norm_x,
            "y": norm_y,
            "is_success": is_success,
            "player_name": r["player_name"],
            "jersey": jersey
        })
        gk_flags.append(is_gk)

    # Opta Line of Engagement / Block Height methodology:
    # 1. Exclude clearances (type != 'clearance')
    # 2. Exclude passive goalkeeper recoveries deep in the 6-yard box (x <= 6.0)
    engagement_x = []
    engagement_x_excl_deep = []
    deep_recoveries_excluded_count = 0
    for ev, is_gk_flag in zip(events, gk_flags):
        if ev["type"] == "recovery" and ev["x"] <= 25.0:
            deep_recoveries_excluded_count += 1
        if ev["type"] == "clearance":
            continue
        if ev["type"] == "recovery" and is_gk_flag and ev["x"] <= 6.0:
            continue
        engagement_x.append(ev["x"])
        if not (ev["type"] == "recovery" and ev["x"] <= 25.0):
            engagement_x_excl_deep.append(ev["x"])

    avg_x: Optional[float]
    if engagement_x:
        avg_x = round(sum(engagement_x) / len(engagement_x), 1)
    elif events:
        non_clearances = [e["x"] for e in events if e["type"] != "clearance"]
        avg_x = round(sum(non_clearances) / len(non_clearances), 1) if non_clearances else round(sum(e["x"] for e in events) / len(events), 1)
    else:
        avg_x = None

    block_height_m: Optional[float] = round((avg_x / 100.0) * PITCH_LENGTH_M, 1) if avg_x is not None else None
    block_height_excl_deep_pct: Optional[float] = (
        round(sum(engagement_x_excl_deep) / len(engagement_x_excl_deep), 1)
        if engagement_x_excl_deep
        else None
    )
    block_height_excl_deep_m: Optional[float] = (
        round((block_height_excl_deep_pct / 100.0) * PITCH_LENGTH_M, 1)
        if block_height_excl_deep_pct is not None
        else None
    )

    classification_x = block_height_excl_deep_pct if block_height_excl_deep_pct is not None else avg_x
    if classification_x is None:
        block_classification: Optional[str] = None
    elif classification_x >= 46.0:
        block_classification = "Presión Alta / Bloque Alto"
    elif classification_x >= 38.0:
        block_classification = "Bloque Medio"
    else:
        block_classification = "Bloque Bajo / Repliegue"

    total_events = len(events)
    won_tackles = sum(1 for e in events if e["type"] == "won_tackle")
    lost_tackles = sum(1 for e in events if e["type"] == "lost_tackle")
    interceptions = sum(1 for e in events if e["type"] == "interception")
    clearances = sum(1 for e in events if e["type"] == "clearance")
    blocked_passes = sum(1 for e in events if e["type"] == "blocked_pass")
    recoveries = sum(1 for e in events if e["type"] == "recovery")
    high_recoveries = sum(1 for e in events if e["type"] == "recovery" and e["x"] >= HIGH_RECOVERY_X)
    fouls_count = sum(1 for e in events if e["type"] == "foul")

    total_tackles = won_tackles + lost_tackles
    tackles_won_pct: Optional[float] = round((won_tackles / total_tackles) * 100.0, 1) if total_tackles > 0 else None

    # Lightweight 6x5 spatial density grid (6 length cols x 5 width rows in Opta 0-100 coords)
    n_cols, n_rows = 6, 5
    col_step = 100.0 / n_cols
    row_step = 100.0 / n_rows
    grid_buckets: Dict[Tuple[int, int], Dict[str, int]] = {
        (r_idx, c_idx): {
            "count": 0,
            "tackles": 0,
            "interceptions": 0,
            "recoveries": 0,
            "clearances": 0,
            "blocked_passes": 0,
            "fouls": 0,
        }
        for r_idx in range(n_rows)
        for c_idx in range(n_cols)
    }
    for e in events:
        c_idx = min(n_cols - 1, max(0, int(e["x"] / col_step)))
        r_idx = min(n_rows - 1, max(0, int(e["y"] / row_step)))
        b = grid_buckets[(r_idx, c_idx)]
        b["count"] += 1
        if e["type"] in ("won_tackle", "lost_tackle"):
            b["tackles"] += 1
        elif e["type"] == "interception":
            b["interceptions"] += 1
        elif e["type"] == "recovery":
            b["recoveries"] += 1
        elif e["type"] == "clearance":
            b["clearances"] += 1
        elif e["type"] == "blocked_pass":
            b["blocked_passes"] += 1
        elif e["type"] == "foul":
            b["fouls"] += 1

    density_grid = []
    for r_idx in range(n_rows):
        for c_idx in range(n_cols):
            b = grid_buckets[(r_idx, c_idx)]
            cnt = b["count"]
            density_grid.append({
                "row": r_idx,
                "col": c_idx,
                "x_min": round(c_idx * col_step, 2),
                "x_max": round((c_idx + 1) * col_step, 2),
                "y_min": round(r_idx * row_step, 2),
                "y_max": round((r_idx + 1) * row_step, 2),
                "count": cnt,
                "pct_of_total": round((cnt * 100.0) / total_events, 2) if total_events > 0 else None,
                "per_match": round(cnt / matches_count, 2) if matches_count > 0 else None,
                "tackles": b["tackles"],
                "interceptions": b["interceptions"],
                "recoveries": b["recoveries"],
                "clearances": b["clearances"],
                "blocked_passes": b["blocked_passes"],
                "fouls": b["fouls"],
            })

    summary = {
        "total_events": total_events,
        "won_tackles": won_tackles,
        "lost_tackles": lost_tackles,
        "interceptions": interceptions,
        "clearances": clearances,
        "blocked_passes": blocked_passes,
        "recoveries": recoveries,
        "high_recoveries": high_recoveries,
        "fouls": fouls_count,
        "tackles_won_pct": tackles_won_pct
    }

    return {
        "team_id": team_id,
        "tournament": scope_tournament,
        "match_id": scope_match_id,
        "matches_count": matches_count,
        "events": events,
        "density_grid": density_grid,
        "avg_x": avg_x,
        "block_height_pct": avg_x,
        "block_height_m": block_height_m,
        "block_height_excl_deep_recoveries_pct": block_height_excl_deep_pct,
        "block_height_excl_deep_recoveries_m": block_height_excl_deep_m,
        "deep_recoveries_excluded_count": deep_recoveries_excluded_count,
        "tactical_classification": block_classification,
        "block_classification": block_classification,
        "summary": summary
    }


def get_team_defensive_actions(
    db: Any,
    team_id: Optional[int] = None,
    tournament: str = "all",
    match_id: Optional[int] = None,
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """
    Retrieve defensive actions (tackles, interceptions, recoveries, fouls)
    and compute block height and defensive summary metrics.

    Supports both signatures:
    - get_team_defensive_actions(db, team_id, tournament='all', match_id=None, venue='all', context_filter='all')
    - get_team_defensive_actions(team_id, tournament='all', match_id=None, venue='all', context_filter='all')
    """
    if isinstance(db, int):
        actual_team_id = db
        actual_venue = venue
        actual_cf = context_filter
        if isinstance(team_id, str):
            actual_tournament = team_id
        else:
            actual_tournament = tournament

        if isinstance(team_id, int):
            actual_match_id = team_id
        elif isinstance(tournament, int):
            actual_match_id = tournament
        else:
            actual_match_id = match_id

        from ..core.config import settings
        with sqlite3.connect(f"file:{settings.DB_PATH}?mode=ro", uri=True) as local_db:
            local_db.row_factory = sqlite3.Row
            return _get_team_defensive_actions_impl(local_db, actual_team_id, actual_tournament, actual_match_id, actual_venue, actual_cf)
    else:
        return _get_team_defensive_actions_impl(db, team_id, tournament, match_id, venue, context_filter)


def _get_team_shot_map_impl(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    match_id: Optional[int] = None,
    mode: str = "for",
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """Internal implementation for shot map data extraction and summary calculations."""
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None

    norm_mode = mode.lower().strip() if mode else "for"
    if norm_mode not in ("for", "against"):
        norm_mode = "for"

    tourn_expr = _build_tournament_expr(db, match_alias="m")

    # Case A: Single match filter
    if match_id is not None:
        match_row = db.execute(f"""
            SELECT m.match_id, m.match_date, m.home_team_id, m.away_team_id,
                   {tourn_expr} as tournament
            FROM matches m
            WHERE m.match_id = ? AND (m.home_team_id = ? OR m.away_team_id = ?) AND m.status = 'played'
              AND m.season_id = ?
        """, (match_id, team_id, team_id, ACTIVE_SEASON_ID)).fetchone()
        if not match_row:
            return None
        scope_tournament = match_row["tournament"]
        scope_match_id = match_id
        filter_clause = "AND m.match_id = ? AND m.season_id = ?"
        filter_params: List[Any] = [team_id, team_id, match_id, ACTIVE_SEASON_ID]

    # Case B: Cumulative tournament scope
    else:
        tourn_clause = ""
        venue_clause = ""
        filter_params = [team_id, team_id, ACTIVE_SEASON_ID]
        normalized_tourn = "all"
        if tournament and tournament.strip().lower() in ("apertura", "clausura"):
            normalized_tourn = "Apertura" if tournament.strip().lower() == "apertura" else "Clausura"
            tourn_clause = f"AND {tourn_expr} = ?"
            filter_params.append(normalized_tourn)

        norm_venue = venue.strip().lower() if venue else "all"
        if norm_venue == "home":
            venue_clause = "AND m.home_team_id = ?"
            filter_params.append(team_id)
        elif norm_venue == "away":
            venue_clause = "AND m.away_team_id = ?"
            filter_params.append(team_id)

        ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
        filter_params.extend(ctx_params)

        scope_tournament = normalized_tourn
        scope_match_id = None
        filter_clause = f"AND m.season_id = ? {tourn_clause} {venue_clause} {ctx_clause}"

    query = f"""
        SELECT 
            ps.shot_id,
            ps.match_id,
            ps.player_id,
            ps.coord_x,
            ps.coord_y,
            ps.distance_m,
            ps.shot_type,
            ps.situation,
            ps.body_part,
            COALESCE(psx.calculated_xg, 0.0) as xg,
            p.name as player_name,
            p.shirt_number as player_jersey,
            CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END as shooting_team_id,
            CASE WHEN ps.is_home = 1 THEN m.away_team_id ELSE m.home_team_id END as defending_team_id
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        LEFT JOIN players p ON ps.player_id = p.player_id
        WHERE m.status = 'played'
          AND (m.home_team_id = ? OR m.away_team_id = ?)
          {filter_clause}
        ORDER BY ps.shot_id ASC
    """
    rows = db.execute(query, filter_params).fetchall()

    if norm_mode == "for":
        matched_rows = [r for r in rows if r["shooting_team_id"] == team_id]
    else:
        matched_rows = [r for r in rows if r["defending_team_id"] == team_id]

    shots = []
    player_shot_agg: Dict[Tuple[Optional[int], str], Dict[str, Any]] = {}
    for r in matched_rows:
        # Never invent coordinates when coord_x or coord_y is NULL
        if r["coord_x"] is None or r["coord_y"] is None:
            continue

        raw_x = float(r["coord_x"])
        norm_x = round(max(0.0, min(100.0, 100.0 - raw_x)), 1)
        norm_y = round(max(0.0, min(100.0, float(r["coord_y"]))), 1)

        # Shot result mapping
        raw_type = str(r["shot_type"] or "").strip().lower()
        if raw_type == "goal":
            result = "goal"
        elif raw_type in ("save", "saved"):
            result = "saved"
        elif raw_type in ("block", "blocked"):
            result = "blocked"
        else:
            result = "miss"

        # Body part mapping
        raw_bp = str(r["body_part"] or "").strip().lower()
        if "right" in raw_bp:
            body_part = "right_foot"
        elif "left" in raw_bp:
            body_part = "left_foot"
        elif "head" in raw_bp:
            body_part = "head"
        else:
            body_part = "other"

        # Situation mapping
        raw_sit = str(r["situation"] or "").strip().lower()
        if "fast-break" in raw_sit or "fast_break" in raw_sit:
            situation = "fast_break"
        elif "penalty" in raw_sit:
            situation = "penalty"
        elif "corner" in raw_sit:
            situation = "corner"
        elif any(k in raw_sit for k in ("set-piece", "set_piece", "free-kick", "throw-in")):
            situation = "set_piece"
        else:
            situation = "open_play"

        jersey = int(r["player_jersey"]) if r["player_jersey"] is not None and r["player_jersey"] > 0 else None
        player_id = int(r["player_id"]) if r["player_id"] is not None else None
        player_name = r["player_name"] or "Jugador"
        xg_val = round(float(r["xg"]), 3)

        shots.append({
            "shot_id": int(r["shot_id"]),
            "minute": None,
            "x": norm_x,
            "y": norm_y,
            "xg": xg_val,
            "result": result,
            "body_part": body_part,
            "situation": situation,
            "player_id": player_id,
            "player_name": player_name,
            "player_jersey": jersey
        })

        p_key = (player_id, player_name)
        if p_key not in player_shot_agg:
            player_shot_agg[p_key] = {
                "player_id": player_id,
                "player_name": player_name,
                "shots": 0,
                "goals": 0,
                "total_xg": 0.0,
                "shot_matches": set(),
            }
        player_shot_agg[p_key]["shots"] += 1
        if result == "goal":
            player_shot_agg[p_key]["goals"] += 1
        player_shot_agg[p_key]["total_xg"] += xg_val
        player_shot_agg[p_key]["shot_matches"].add(r["match_id"])

    total_shots = len(shots)
    goals = sum(1 for s in shots if s["result"] == "goal")
    total_xg = round(sum(s["xg"] for s in shots), 2)
    xg_per_shot: Optional[float] = round(total_xg / total_shots, 3) if total_shots > 0 else None
    shots_on_target = sum(1 for s in shots if s["result"] in ("goal", "saved"))
    on_target_pct: Optional[float] = round((shots_on_target / total_shots) * 100.0, 1) if total_shots > 0 else None
    xg_difference = round(goals - total_xg, 2)

    # Exact cohort match IDs for team and per-player denominators
    if match_id is not None:
        cohort_match_ids = [match_id]
    else:
        mp_query = f"""
            SELECT DISTINCT m.match_id
            FROM matches m
            WHERE m.status = 'played'
              AND (m.home_team_id = ? OR m.away_team_id = ?)
              {filter_clause}
        """
        cohort_match_ids = [r["match_id"] for r in db.execute(mp_query, filter_params).fetchall()]
    matches_played = len(cohort_match_ids)

    shots_per_match: Optional[float] = round(total_shots / matches_played, 1) if matches_played > 0 else None
    xg_per_match: Optional[float] = round(total_xg / matches_played, 2) if matches_played > 0 else None

    # Per-player cohort appearances & minutes (exact denominator for filtered player view)
    pms_apps_map: Dict[int, Tuple[int, int]] = {}
    if cohort_match_ids and _table_has_columns(db, "player_match_stats", ("match_id", "player_id", "team_id", "minutes_played")):
        m_ph = ",".join("?" for _ in cohort_match_ids)
        team_op = "= ?" if norm_mode == "for" else "!= ?"
        pms_rows = db.execute(
            f"""
            SELECT
                pms.player_id,
                COUNT(DISTINCT pms.match_id) AS apps,
                COALESCE(SUM(pms.minutes_played), 0) AS mins
            FROM player_match_stats pms
            WHERE pms.match_id IN ({m_ph})
              AND pms.team_id {team_op}
              AND pms.minutes_played > 0
            GROUP BY pms.player_id
            """,
            cohort_match_ids + [team_id],
        ).fetchall()
        for r in pms_rows:
            pms_apps_map[r["player_id"]] = (int(r["apps"] or 0), int(r["mins"] or 0))

    players_summary = []
    for p_agg in player_shot_agg.values():
        pid = p_agg["player_id"]
        if pid is not None and pid in pms_apps_map:
            p_matches, p_mins = pms_apps_map[pid]
        else:
            p_matches = len(p_agg["shot_matches"])
            p_mins = 0
        p_shots = p_agg["shots"]
        p_xg = round(p_agg["total_xg"], 2)
        players_summary.append({
            "player_id": pid,
            "player_name": p_agg["player_name"],
            "matches_played": p_matches,
            "minutes_played": p_mins,
            "shots": p_shots,
            "goals": p_agg["goals"],
            "total_xg": p_xg,
            "shots_per_match": round(p_shots / p_matches, 2) if p_matches > 0 else None,
            "xg_per_match": round(p_xg / p_matches, 2) if p_matches > 0 else None,
        })
    players_summary.sort(key=lambda item: (item["shots"], item["total_xg"]), reverse=True)

    # Lightweight 6x5 shot density grid on attacking scale (x: 0->100 target goal, y: 0->100 left->right)
    x_edges = [0.0, 60.0, 70.0, 78.0, 85.0, 92.0, 100.1]
    y_edges = [0.0, 20.0, 40.0, 60.0, 80.0, 100.1]
    shot_buckets: Dict[Tuple[int, int], Dict[str, Any]] = {
        (r_idx, c_idx): {"count": 0, "goals": 0, "xg": 0.0}
        for r_idx in range(6)
        for c_idx in range(5)
    }
    for s in shots:
        r_idx = 5
        for idx in range(6):
            if x_edges[idx] <= s["x"] < x_edges[idx + 1]:
                r_idx = idx
                break
        c_idx = min(4, max(0, int(s["y"] / 20.0)))
        sb = shot_buckets[(r_idx, c_idx)]
        sb["count"] += 1
        if s["result"] == "goal":
            sb["goals"] += 1
        sb["xg"] += s["xg"]

    density_grid = []
    for r_idx in range(6):
        for c_idx in range(5):
            sb = shot_buckets[(r_idx, c_idx)]
            cnt = sb["count"]
            density_grid.append({
                "row": r_idx,
                "col": c_idx,
                "x_min": x_edges[r_idx],
                "x_max": min(100.0, x_edges[r_idx + 1]),
                "y_min": y_edges[c_idx],
                "y_max": min(100.0, y_edges[c_idx + 1]),
                "count": cnt,
                "goals": sb["goals"],
                "xg": round(sb["xg"], 3),
                "pct_of_total": round((cnt * 100.0) / total_shots, 2) if total_shots > 0 else None,
                "per_match": round(cnt / matches_played, 2) if matches_played > 0 else None,
            })

    summary = {
        "total_shots": total_shots,
        "goals": goals,
        "total_xg": total_xg,
        "xg_per_shot": xg_per_shot,
        "shots_on_target": shots_on_target,
        "on_target_pct": on_target_pct,
        "xg_difference": xg_difference,
        "matches_played": matches_played,
        "shots_per_match": shots_per_match,
        "xg_per_match": xg_per_match
    }

    return {
        "team_id": team_id,
        "mode": norm_mode,
        "tournament": scope_tournament,
        "match_id": scope_match_id,
        "summary": summary,
        "shots": shots,
        "players_summary": players_summary,
        "density_grid": density_grid,
    }


def get_team_shot_map(
    db: Any,
    team_id: Optional[int] = None,
    tournament: str = "all",
    match_id: Optional[int] = None,
    mode: str = "for",
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """
    Retrieve shot events for a team and compute summary metrics.
    Supports both modes:
    - 'for': shots taken by team_id
    - 'against': shots conceded by team_id (taken by opponents)

    Supports both signatures:
    - get_team_shot_map(db, team_id, tournament='all', match_id=None, mode='for', venue='all', context_filter='all')
    - get_team_shot_map(team_id, tournament='all', match_id=None, mode='for', venue='all', context_filter='all')
    """
    if isinstance(db, int):
        actual_team_id = db
        actual_tournament = tournament
        actual_match_id = match_id
        actual_mode = mode
        actual_venue = venue
        actual_cf = context_filter

        if isinstance(team_id, str):
            if team_id.lower() in ("for", "against"):
                actual_mode = team_id
            elif team_id.lower() in ("all", "apertura", "clausura"):
                actual_tournament = team_id
        elif isinstance(team_id, int):
            actual_match_id = team_id

        if isinstance(tournament, int):
            actual_match_id = tournament
        elif isinstance(tournament, str) and tournament.lower() in ("for", "against"):
            actual_mode = tournament

        if isinstance(match_id, str) and match_id.lower() in ("for", "against"):
            actual_mode = match_id

        from ..core.config import settings
        with sqlite3.connect(f"file:{settings.DB_PATH}?mode=ro", uri=True) as local_db:
            local_db.row_factory = sqlite3.Row
            return _get_team_shot_map_impl(local_db, actual_team_id, actual_tournament, actual_match_id, actual_mode, actual_venue, actual_cf)
    else:
        return _get_team_shot_map_impl(db, team_id, tournament, match_id, mode, venue, context_filter)


def _is_in_penalty_box(x: Optional[float], y: Optional[float]) -> bool:
    """Check if spatial point (x, y) is inside the opponent 18-yard box."""
    if x is None or y is None:
        return False
    return float(x) >= PENALTY_BOX_X_MIN and PENALTY_BOX_Y_MIN <= float(y) <= PENALTY_BOX_Y_MAX


def _get_tactical_channel_id(y: Optional[float]) -> str:
    """
    Map canonical lateral coordinate y (0 = left flank, 100 = right flank) to one of the 5 tactical channels.
    Callers must normalize Opta/Sofascore pass/carry/dribble y (where 100 = left, 0 = right) via `100.0 - y`,
    while player_shots.coord_y already follows 0 = left, 100 = right.
    """
    if y is None:
        return "center"
    val = float(y)
    if val < 20.0:
        return "left_flank"
    elif val < 40.0:
        return "left_half_space"
    elif val < 60.0:
        return "center"
    elif val < 80.0:
        return "right_half_space"
    else:
        return "right_flank"


def _get_team_attack_zones_impl(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    match_id: Optional[int] = None,
    mode: str = "for",
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """Internal implementation for Attack & Threat Infiltration Zones."""
    team_row = db.execute("SELECT name FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    if not team_row:
        return None
    team_name = team_row["name"]

    norm_mode = mode.lower().strip() if mode else "for"
    if norm_mode not in ("for", "against"):
        norm_mode = "for"

    tourn_expr = _build_tournament_expr(db, match_alias="m")

    # Match scoping
    if match_id is not None:
        match_row = db.execute(f"""
            SELECT m.match_id, m.match_date, m.home_team_id, m.away_team_id,
                   {tourn_expr} as tournament
            FROM matches m
            WHERE m.match_id = ? AND (m.home_team_id = ? OR m.away_team_id = ?) AND m.status = 'played'
              AND m.season_id = ?
        """, (match_id, team_id, team_id, ACTIVE_SEASON_ID)).fetchone()
        if not match_row:
            return None
        scope_tournament = match_row["tournament"]
        scope_match_id = match_id
        match_ids = [match_id]
    else:
        tourn_clause = ""
        venue_clause = ""
        params: List[Any] = [team_id, team_id, ACTIVE_SEASON_ID]
        normalized_tourn = "all"
        if tournament and tournament.strip().lower() in ("apertura", "clausura"):
            normalized_tourn = "Apertura" if tournament.strip().lower() == "apertura" else "Clausura"
            tourn_clause = f"AND {tourn_expr} = ?"
            params.append(normalized_tourn)

        norm_venue = venue.strip().lower() if venue else "all"
        if norm_venue == "home":
            venue_clause = "AND home_team_id = ?"
            params.append(team_id)
        elif norm_venue == "away":
            venue_clause = "AND away_team_id = ?"
            params.append(team_id)

        ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
        params.extend(ctx_params)

        scope_tournament = normalized_tourn
        scope_match_id = None

        m_rows = db.execute(f"""
            SELECT m.match_id
            FROM matches m
            WHERE (m.home_team_id = ? OR m.away_team_id = ?)
              AND m.status = 'played'
              AND m.season_id = ?
              {tourn_clause}
              {venue_clause}
              {ctx_clause}
        """, params).fetchall()
        match_ids = [r["match_id"] for r in m_rows]

    CHANNELS_META = [
        {"channel_id": "left_flank", "channel_name": "Banda Izquierda"},
        {"channel_id": "left_half_space", "channel_name": "Medio-Espacio Izquierdo"},
        {"channel_id": "center", "channel_name": "Carril Central"},
        {"channel_id": "right_half_space", "channel_name": "Medio-Espacio Derecho"},
        {"channel_id": "right_flank", "channel_name": "Banda Derecha"},
    ]

    if not match_ids:
        empty_channels = [
            {
                "channel_id": meta["channel_id"],
                "channel_name": meta["channel_name"],
                "entries_count": 0,
                "share_pct": 0.0,
                "box_infiltrations": 0,
                "threat_xg": 0.0,
                "threat_pct": 0.0,
                "entries_per_match": None,
                "box_infiltrations_per_match": None,
                "threat_xg_per_match": None,
                "top_players": []
            }
            for meta in CHANNELS_META
        ]
        summary = {
            "total_entries": 0,
            "box_entries_total": 0,
            "box_entry_conversion_pct": None,
            "box_entries_per_f3_entry_ratio": None,
            "final_third_threshold_x": FINAL_THIRD_X,
            "box_entry_conversion_basis": "box_entries_per_final_third_entry",
            "dominant_channel": None,
            "most_dangerous_channel": None,
            "matches_count": 0,
            "entries_per_match": None,
            "box_entries_per_match": None,
        }
        return {
            "team_id": team_id,
            "team_name": team_name,
            "mode": norm_mode,
            "tournament": scope_tournament,
            "match_id": scope_match_id,
            "matches_count": 0,
            "channel_coordinate_basis": "destination",
            "final_third_threshold_x": FINAL_THIRD_X,
            "box_entry_conversion_basis": "box_entries_per_final_third_entry",
            "total_entries": 0,
            "box_entries_total": 0,
            "box_entry_conversion_pct": None,
            "box_entries_per_f3_entry_ratio": None,
            "dominant_channel": None,
            "most_dangerous_channel": None,
            "summary": summary,
            "channels": empty_channels
        }

    placeholders = ",".join("?" * len(match_ids))
    team_op = "= ?" if norm_mode == "for" else "!= ?"

    passes_query = f"""
        SELECT 
            pp.player_id,
            p.name as player_name,
            pp.x_start,
            pp.y_start,
            pp.x_end,
            pp.y_end
        FROM player_passes pp
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        JOIN players p ON pp.player_id = p.player_id
        WHERE pp.match_id IN ({placeholders})
          AND pms.team_id {team_op}
          AND pp.is_successful = 1
          AND pp.x_start IS NOT NULL AND pp.x_end IS NOT NULL
          AND pp.y_start IS NOT NULL AND pp.y_end IS NOT NULL
    """
    passes_rows = db.execute(passes_query, match_ids + [team_id]).fetchall()

    carries_query = f"""
        SELECT 
            pbc.player_id,
            p.name as player_name,
            pbc.x_start,
            pbc.y_start,
            pbc.x_end,
            pbc.y_end
        FROM player_ball_carries pbc
        JOIN player_match_stats pms ON pbc.match_id = pms.match_id AND pbc.player_id = pms.player_id
        JOIN players p ON pbc.player_id = p.player_id
        WHERE pbc.match_id IN ({placeholders})
          AND pms.team_id {team_op}
          AND pbc.x_start IS NOT NULL AND pbc.x_end IS NOT NULL
          AND pbc.y_start IS NOT NULL AND pbc.y_end IS NOT NULL
    """
    carries_rows = db.execute(carries_query, match_ids + [team_id]).fetchall()

    # 3. Dribbles / take-ons in attacking final third (x >= FINAL_THIRD_X = 66.67%)
    dribbles_query = f"""
        SELECT 
            pd.player_id,
            p.name as player_name,
            pd.x,
            pd.y
        FROM player_dribbles pd
        JOIN player_match_stats pms ON pd.match_id = pms.match_id AND pd.player_id = pms.player_id
        JOIN players p ON pd.player_id = p.player_id
        WHERE pd.match_id IN ({placeholders})
          AND pms.team_id {team_op}
          AND pd.is_successful = 1
          AND pd.x >= {FINAL_THIRD_X}
          AND pd.y IS NOT NULL
    """
    dribbles_rows = db.execute(dribbles_query, match_ids + [team_id]).fetchall()

    shot_team_cond = (
        "AND (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?"
        if norm_mode == "for"
        else "AND (CASE WHEN ps.is_home = 1 THEN m.away_team_id ELSE m.home_team_id END) = ?"
    )
    shots_query = f"""
        SELECT 
            ps.shot_id,
            ps.player_id,
            p.name as player_name,
            ps.coord_x,
            ps.coord_y,
            COALESCE(psx.calculated_xg, 0.0) as xg
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        LEFT JOIN players p ON ps.player_id = p.player_id
        WHERE ps.match_id IN ({placeholders})
          {shot_team_cond}
    """
    shots_rows = db.execute(shots_query, match_ids + [team_id]).fetchall()

    # Aggregations per channel
    entries_by_channel = defaultdict(int)
    box_by_channel = defaultdict(int)
    xg_by_channel = defaultdict(float)
    player_actions_by_channel = defaultdict(lambda: defaultdict(int))

    # Process passes and carries:
    # - Final-third entries map to DESTINATION channel (100.0 - y_e), aligned with threat_xg.
    # - Box infiltrations map to ORIGIN channel (100.0 - y_s) because box destinations are strictly
    #   within y in [21.1, 78.9] (otherwise left_flank/right_flank could never record box entries).
    # - Final-third entries exclude internal f3->box passes from the denominator so
    #   box_entry_conversion_pct is not self-diluted.
    for row in list(passes_rows) + list(carries_rows):
        x_s, y_s = float(row["x_start"]), float(row["y_start"])
        x_e, y_e = float(row["x_end"]), float(row["y_end"])
        player_name = row["player_name"] or "Jugador"

        enters_final_third = (x_s < FINAL_THIRD_X and x_e >= FINAL_THIRD_X)
        enters_box = (not _is_in_penalty_box(x_s, y_s) and _is_in_penalty_box(x_e, y_e))

        dest_ch = _get_tactical_channel_id(100.0 - y_e)
        origin_ch = _get_tactical_channel_id(100.0 - y_s)
        if enters_final_third:
            entries_by_channel[dest_ch] += 1
            player_actions_by_channel[dest_ch][player_name] += 1

        if enters_box:
            box_by_channel[origin_ch] += 1
            if not enters_final_third:
                player_actions_by_channel[origin_ch][player_name] += 1

    # Process dribbles / take-ons (same Opta/Sofascore polarity: y=100 is Left, y=0 is Right)
    for row in dribbles_rows:
        y_val = float(row["y"])
        ch = _get_tactical_channel_id(100.0 - y_val)
        player_name = row["player_name"] or "Jugador"
        player_actions_by_channel[ch][player_name] += 1

    # Process shots (player_shots is rotated 180 deg with goal at X=0: coord_y=0 is Left, coord_y=100 is Right)
    for row in shots_rows:
        if row["coord_y"] is None:
            continue
        y_val = float(row["coord_y"])
        ch = _get_tactical_channel_id(y_val)
        xg = float(row["xg"])
        xg_by_channel[ch] += xg
        player_name = row["player_name"] or "Jugador"
        player_actions_by_channel[ch][player_name] += 1

    matches_count = len(match_ids)
    total_entries = sum(entries_by_channel.values())
    box_entries_total = sum(box_by_channel.values())
    total_threat_xg = round(sum(xg_by_channel.values()), 3)

    channels_data = []
    for meta in CHANNELS_META:
        cid = meta["channel_id"]
        cname = meta["channel_name"]

        e_count = entries_by_channel[cid]
        b_count = box_by_channel[cid]
        c_xg = round(xg_by_channel[cid], 3)

        share_pct = round((e_count / total_entries * 100.0), 1) if total_entries > 0 else 0.0
        threat_pct = round((c_xg / total_threat_xg * 100.0), 1) if total_threat_xg > 0 else 0.0

        sorted_players = sorted(
            player_actions_by_channel[cid].items(),
            key=lambda item: item[1],
            reverse=True
        )[:2]
        top_players = [{"name": name, "actions_count": count} for name, count in sorted_players]

        channels_data.append({
            "channel_id": cid,
            "channel_name": cname,
            "entries_count": e_count,
            "share_pct": share_pct,
            "box_infiltrations": b_count,
            "threat_xg": c_xg,
            "threat_pct": threat_pct,
            "entries_per_match": round(e_count / matches_count, 2) if matches_count > 0 else None,
            "box_infiltrations_per_match": round(b_count / matches_count, 2) if matches_count > 0 else None,
            "threat_xg_per_match": round(c_xg / matches_count, 3) if matches_count > 0 else None,
            "top_players": top_players
        })

    box_entry_conversion_pct: Optional[float] = (
        round((box_entries_total / total_entries) * 100.0, 1) if total_entries > 0 else None
    )
    box_entries_per_f3_entry_ratio: Optional[float] = (
        round(box_entries_total / total_entries, 3) if total_entries > 0 else None
    )

    dominant_channel: Optional[str] = (
        max(channels_data, key=lambda c: (c["entries_count"], c["box_infiltrations"]))["channel_id"]
        if total_entries > 0
        else None
    )
    most_dangerous_channel: Optional[str] = (
        max(channels_data, key=lambda c: (c["threat_xg"], c["entries_count"]))["channel_id"]
        if total_threat_xg > 0
        else None
    )

    summary = {
        "total_entries": total_entries,
        "box_entries_total": box_entries_total,
        "box_entry_conversion_pct": box_entry_conversion_pct,
        "box_entries_per_f3_entry_ratio": box_entries_per_f3_entry_ratio,
        "final_third_threshold_x": FINAL_THIRD_X,
        "box_entry_conversion_basis": "box_entries_per_final_third_entry",
        "dominant_channel": dominant_channel,
        "most_dangerous_channel": most_dangerous_channel,
        "matches_count": matches_count,
        "entries_per_match": round(total_entries / matches_count, 2) if matches_count > 0 else None,
        "box_entries_per_match": round(box_entries_total / matches_count, 2) if matches_count > 0 else None,
    }

    return {
        "team_id": team_id,
        "team_name": team_name,
        "mode": norm_mode,
        "tournament": scope_tournament,
        "match_id": scope_match_id,
        "matches_count": matches_count,
        "channel_coordinate_basis": "destination",
        "final_third_threshold_x": FINAL_THIRD_X,
        "box_entry_conversion_basis": "box_entries_per_final_third_entry",
        "total_entries": total_entries,
        "box_entries_total": box_entries_total,
        "box_entry_conversion_pct": box_entry_conversion_pct,
        "box_entries_per_f3_entry_ratio": box_entries_per_f3_entry_ratio,
        "dominant_channel": dominant_channel,
        "most_dangerous_channel": most_dangerous_channel,
        "summary": summary,
        "channels": channels_data
    }


def get_team_attack_zones(
    db: Any,
    team_id: Optional[int] = None,
    tournament: str = "all",
    match_id: Optional[int] = None,
    mode: str = "for",
    venue: str = "all",
    context_filter: str = "all"
) -> Optional[Dict[str, Any]]:
    """
    Calculate and aggregate Attack & Threat Infiltration Zones for a team in the 2026 season.

    Supports both signatures:
    - get_team_attack_zones(db, team_id, tournament='all', match_id=None, mode='for', venue='all', context_filter='all')
    - get_team_attack_zones(team_id, tournament='all', match_id=None, mode='for', venue='all', context_filter='all')
    """
    if isinstance(db, int):
        actual_team_id = db
        actual_tournament = tournament
        actual_match_id = match_id
        actual_mode = mode
        actual_venue = venue
        actual_cf = context_filter

        if isinstance(team_id, str):
            if team_id.lower() in ("for", "against"):
                actual_mode = team_id
            elif team_id.lower() in ("all", "apertura", "clausura"):
                actual_tournament = team_id
        elif isinstance(team_id, int):
            actual_match_id = team_id

        if isinstance(tournament, int):
            actual_match_id = tournament
        elif isinstance(tournament, str) and tournament.lower() in ("for", "against"):
            actual_mode = tournament

        if isinstance(match_id, str) and match_id.lower() in ("for", "against"):
            actual_mode = match_id

        from ..core.config import settings
        with sqlite3.connect(f"file:{settings.DB_PATH}?mode=ro", uri=True) as local_db:
            local_db.row_factory = sqlite3.Row
            return _get_team_attack_zones_impl(local_db, actual_team_id, actual_tournament, actual_match_id, actual_mode, actual_venue, actual_cf)
    else:
        return _get_team_attack_zones_impl(db, team_id, tournament, match_id, mode, venue, context_filter)


def get_team_period_metrics(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    venue: str = "all",
    mode: str = "for",
    context_filter: str = "all"
) -> Dict[str, Any]:
    """
    Calculate comprehensive team averages and totals grouped by period ('1ST', '2ND', 'ALL') for:
    - Average corners for and conceded (/PJ), home vs away corner splits
    - Goals scored and conceded in 1T vs 2T (/PJ)
    - Fouls committed vs received (/PJ)
    - Yellow & red cards total and /PJ (including 1T vs 2T distribution)
    - Average possession and expected goals (xG / xGA)
    - Set-piece goals and 15-minute goal distribution
    """
    norm_mode = mode.lower().strip() if mode else "for"
    if norm_mode not in ("for", "against"):
        norm_mode = "for"

    tourn_expr = _build_tournament_expr(db, match_alias="m")
    tourn_clause = ""
    tourn_param: List[Any] = []
    norm_tourn = tournament.strip().lower() if tournament else "all"
    if norm_tourn in ("apertura", "clausura"):
        target_tourn = "Apertura" if norm_tourn == "apertura" else "Clausura"
        tourn_clause = f"AND {tourn_expr} = ?"
        tourn_param = [target_tourn]

    venue_clause = ""
    venue_param: List[Any] = []
    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue == "home":
        venue_clause = "AND m.home_team_id = ?"
        venue_param = [team_id]
    elif norm_venue == "away":
        venue_clause = "AND m.away_team_id = ?"
        venue_param = [team_id]

    ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
    season_clause = "AND m.season_id = ?"
    base_params = [team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    query_team = f"""
        SELECT
            mps.period,
            COUNT(DISTINCT mps.match_id) AS matches_count,
            ROUND(AVG(mps.corner_kicks), 2) AS avg_corner_kicks,
            ROUND(AVG(mps.possession), 2) AS avg_possession,
            COALESCE(SUM(mps.goals), 0) AS total_goals,
            ROUND(CAST(SUM(mps.goals) AS FLOAT) / NULLIF(COUNT(mps.goals), 0), 2) AS avg_goals,
            COALESCE(SUM(mps.yellow_cards), 0) AS total_yellow_cards,
            ROUND(AVG(mps.yellow_cards), 2) AS avg_yellow_cards,
            COALESCE(SUM(mps.red_cards), 0) AS total_red_cards,
            ROUND(AVG(mps.red_cards), 2) AS avg_red_cards
        FROM match_period_stats mps
        JOIN matches m ON mps.match_id = m.match_id
        WHERE mps.team_id = ?
          AND m.status = 'played'
          {season_clause}
          AND mps.period IN ('1ST', '2ND', 'ALL')
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY mps.period
    """
    rows_team = db.execute(query_team, tuple(base_params)).fetchall()

    def _empty_period_item() -> Dict[str, Any]:
        return {
            "matches_count": 0,
            "avg_corner_kicks": None,
            "avg_fouls": None,
            "avg_possession": None,
            "total_goals": 0,
            "avg_goals": None,
            "total_yellow_cards": 0,
            "avg_yellow_cards": None,
            "total_red_cards": 0,
            "avg_red_cards": None,
            "goals_conceded": 0,
            "avg_goals_conceded": None,
            "avg_corners_against": None,
            "avg_fouls_received": None,
            "avg_corners_home": None,
            "avg_corners_away": None,
            "avg_xg": None,
        }

    periods_data: Dict[str, Dict[str, Any]] = {}
    for r in rows_team:
        row_dict = dict(r)
        p = row_dict["period"]
        periods_data[p] = {
            "matches_count": int(row_dict["matches_count"] or 0),
            "avg_corner_kicks": float(row_dict["avg_corner_kicks"]) if row_dict["avg_corner_kicks"] is not None else None,
            "avg_fouls": None,
            "avg_possession": float(row_dict["avg_possession"]) if row_dict["avg_possession"] is not None else None,
            "total_goals": int(row_dict["total_goals"] or 0),
            "avg_goals": float(row_dict["avg_goals"]) if row_dict["avg_goals"] is not None else None,
            "total_yellow_cards": int(row_dict["total_yellow_cards"] or 0),
            "avg_yellow_cards": float(row_dict["avg_yellow_cards"]) if row_dict["avg_yellow_cards"] is not None else None,
            "total_red_cards": int(row_dict["total_red_cards"] or 0),
            "avg_red_cards": float(row_dict["avg_red_cards"]) if row_dict["avg_red_cards"] is not None else None,
            "goals_conceded": 0,
            "avg_goals_conceded": None,
            "avg_corners_against": None,
            "avg_fouls_received": None,
            "avg_corners_home": None,
            "avg_corners_away": None,
            "avg_xg": None,
        }

    # Ensure all standard keys exist
    for standard_period in ("1ST", "2ND", "ALL"):
        if standard_period not in periods_data:
            periods_data[standard_period] = _empty_period_item()

    # 2. Opponent period metrics (conceded goals, corners against, and cards)
    query_opp = f"""
        SELECT
            mps_opp.period,
            COALESCE(SUM(mps_opp.goals), 0) AS goals_conceded,
            ROUND(CAST(SUM(mps_opp.goals) AS FLOAT) / NULLIF(COUNT(mps_opp.goals), 0), 2) AS avg_goals_conceded,
            ROUND(AVG(mps_opp.corner_kicks), 2) AS avg_corners_conceded,
            COALESCE(SUM(mps_opp.yellow_cards), 0) AS total_yellow_cards_opp,
            ROUND(AVG(mps_opp.yellow_cards), 2) AS avg_yellow_cards_opp,
            COALESCE(SUM(mps_opp.red_cards), 0) AS total_red_cards_opp,
            ROUND(AVG(mps_opp.red_cards), 2) AS avg_red_cards_opp
        FROM match_period_stats mps_team
        JOIN matches m ON mps_team.match_id = m.match_id
        JOIN match_period_stats mps_opp 
          ON mps_team.match_id = mps_opp.match_id 
         AND mps_team.team_id != mps_opp.team_id
         AND mps_team.period = mps_opp.period
        WHERE mps_team.team_id = ?
          AND m.status = 'played'
          {season_clause}
          AND mps_team.period IN ('1ST', '2ND', 'ALL')
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY mps_opp.period
    """
    rows_opp = db.execute(query_opp, tuple(base_params)).fetchall()
    for r in rows_opp:
        p = r["period"]
        if p in periods_data:
            periods_data[p]["goals_conceded"] = int(r["goals_conceded"] or 0)
            periods_data[p]["avg_goals_conceded"] = float(r["avg_goals_conceded"]) if r["avg_goals_conceded"] is not None else None
            periods_data[p]["avg_corners_against"] = float(r["avg_corners_conceded"]) if r["avg_corners_conceded"] is not None else None
            periods_data[p]["total_yellow_cards_opp"] = int(r["total_yellow_cards_opp"] or 0)
            periods_data[p]["avg_yellow_cards_opp"] = float(r["avg_yellow_cards_opp"]) if r["avg_yellow_cards_opp"] is not None else None
            periods_data[p]["total_red_cards_opp"] = int(r["total_red_cards_opp"] or 0)
            periods_data[p]["avg_red_cards_opp"] = float(r["avg_red_cards_opp"]) if r["avg_red_cards_opp"] is not None else None

    # 3. Home vs Away corners for team
    venue_params = [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    query_venue = f"""
        SELECT
            CASE WHEN m.home_team_id = ? THEN 1 ELSE 0 END AS is_home,
            ROUND(AVG(mps.corner_kicks), 2) AS avg_corners
        FROM match_period_stats mps
        JOIN matches m ON mps.match_id = m.match_id
        WHERE mps.team_id = ?
          AND m.status = 'played'
          {season_clause}
          AND mps.period = 'ALL'
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY is_home
    """
    rows_venue = db.execute(query_venue, tuple(venue_params)).fetchall()
    for r in rows_venue:
        avg_c = float(r["avg_corners"]) if r["avg_corners"] is not None else None
        if r["is_home"] == 1:
            periods_data["ALL"]["avg_corners_home"] = avg_c
        else:
            periods_data["ALL"]["avg_corners_away"] = avg_c

    # 4. Real xG (ALL from team_match_metrics; 1T/2T from flashscore_match_team_stats)
    #    and real fouls (1T/2T/ALL from flashscore_match_team_stats, ALL fallback to player_match_stats)
    #    Every average divides strictly by matches with non-NULL data in the source table (no dilution).
    tmm_clauses = ["tmm.team_id = ?", "tmm.season_id = ?"]
    tmm_params: List[Any] = [team_id, ACTIVE_SEASON_ID]
    if tourn_param:
        tmm_clauses.append("tmm.tournament = ?")
        tmm_params.append(tourn_param[0])
    if norm_venue == "home":
        tmm_clauses.append("tmm.is_home = 1")
    elif norm_venue == "away":
        tmm_clauses.append("tmm.is_home = 0")

    tmm_ctx_clause, tmm_ctx_params = _build_context_clause(context_filter, table_alias="tmm")
    if tmm_ctx_clause:
        tmm_clauses.append(tmm_ctx_clause.lstrip("AND "))
        tmm_params.extend(tmm_ctx_params)

    xg_col = "tmm.xg_against" if norm_mode == "against" else "tmm.xg_for"
    if _table_exists(db, "team_match_metrics"):
        query_xg = f"""
            SELECT
                COUNT({xg_col}) as xg_matches,
                ROUND(AVG({xg_col}), 2) as avg_xg
            FROM team_match_metrics tmm
            JOIN matches m ON tmm.match_id = m.match_id
            WHERE m.status = 'played'
              AND m.season_id = ?
              AND {' AND '.join(tmm_clauses)}
        """
        row_xg = db.execute(query_xg, tuple([ACTIVE_SEASON_ID] + tmm_params)).fetchone()
        periods_data["ALL"]["avg_xg"] = (
            float(row_xg["avg_xg"])
            if row_xg and row_xg["avg_xg"] is not None
            else None
        )

    xg_half_source: Optional[str] = None
    fouls_source: Optional[str] = None

    if _table_has_columns(db, "flashscore_match_team_stats", ("match_id", "team_id", "period", "xg", "fouls")):
        fs_period_map = {"1T": "1ST", "2T": "2ND", "ALL": "ALL"}
        fs_valid_clause = _build_flashscore_valid_row_clause(db, alias="t", match_alias="m")
        query_fs = f"""
            SELECT
                t.period,
                ROUND(AVG(t.xg), 2) AS avg_xg_for,
                ROUND(AVG(opp.xg), 2) AS avg_xg_against,
                ROUND(AVG(t.fouls), 2) AS avg_fouls_for,
                ROUND(AVG(opp.fouls), 2) AS avg_fouls_drawn
            FROM flashscore_match_team_stats t
            JOIN matches m ON t.match_id = m.match_id
            LEFT JOIN flashscore_match_team_stats opp
              ON t.flashscore_event_id = opp.flashscore_event_id
             AND t.period = opp.period
             AND t.flashscore_team_id != opp.flashscore_team_id
            WHERE t.team_id = ?
              AND m.status = 'played'
              {season_clause}
              AND t.period IN ('1T', '2T', 'ALL')
              {fs_valid_clause}
              {tourn_clause}
              {venue_clause}
              {ctx_clause}
            GROUP BY t.period
        """
        fs_rows = db.execute(query_fs, tuple(base_params)).fetchall()
        for fr in fs_rows:
            target_p = fs_period_map.get(fr["period"])
            if not target_p or target_p not in periods_data:
                continue
            if target_p in ("1ST", "2ND"):
                half_xg = fr["avg_xg_against"] if norm_mode == "against" else fr["avg_xg_for"]
                if half_xg is not None:
                    periods_data[target_p]["avg_xg"] = float(half_xg)
                    xg_half_source = "flashscore"
            if fr["avg_fouls_for"] is not None:
                periods_data[target_p]["avg_fouls"] = float(fr["avg_fouls_for"])
                fouls_source = "flashscore"
            if fr["avg_fouls_drawn"] is not None:
                periods_data[target_p]["avg_fouls_received"] = float(fr["avg_fouls_drawn"])
                if fouls_source is None:
                    fouls_source = "flashscore"

    # Fallback for ALL fouls directly from player_match_stats (no magic multiplier, no dilution)
    if (
        (periods_data["ALL"]["avg_fouls"] is None or periods_data["ALL"]["avg_fouls_received"] is None)
        and _table_has_columns(db, "player_match_stats", ("match_id", "team_id", "fouls", "was_fouled"))
    ):
        query_pms_fouls = f"""
            SELECT
                ROUND(AVG(match_fouls), 2) AS avg_fouls_for,
                ROUND(AVG(match_was_fouled), 2) AS avg_fouls_drawn
            FROM (
                SELECT
                    pms.match_id,
                    CASE WHEN COUNT(pms.fouls) > 0 THEN SUM(pms.fouls) ELSE NULL END AS match_fouls,
                    CASE WHEN COUNT(pms.was_fouled) > 0 THEN SUM(pms.was_fouled) ELSE NULL END AS match_was_fouled
                FROM player_match_stats pms
                JOIN matches m ON pms.match_id = m.match_id
                WHERE pms.team_id = ?
                  AND m.status = 'played'
                  {season_clause}
                  {tourn_clause}
                  {venue_clause}
                  {ctx_clause}
                GROUP BY pms.match_id
            )
        """
        pms_f_row = db.execute(query_pms_fouls, tuple(base_params)).fetchone()
        if pms_f_row:
            if periods_data["ALL"]["avg_fouls"] is None and pms_f_row["avg_fouls_for"] is not None:
                periods_data["ALL"]["avg_fouls"] = float(pms_f_row["avg_fouls_for"])
                if fouls_source is None:
                    fouls_source = "player_match_stats"
            if periods_data["ALL"]["avg_fouls_received"] is None and pms_f_row["avg_fouls_drawn"] is not None:
                periods_data["ALL"]["avg_fouls_received"] = float(pms_f_row["avg_fouls_drawn"])
                if fouls_source is None:
                    fouls_source = "player_match_stats"

    # Snapshot team's own 1ST/2ND cards before mode='against' flips periods_data,
    # keeping discipline_stats strictly coherent with cards_for_avg / fouls_committed_avg (CL-01).
    team_cards_1h = (
        int(periods_data.get("1ST", {}).get("total_yellow_cards") or 0)
        + int(periods_data.get("1ST", {}).get("total_red_cards") or 0)
    )
    team_cards_2h = (
        int(periods_data.get("2ND", {}).get("total_yellow_cards") or 0)
        + int(periods_data.get("2ND", {}).get("total_red_cards") or 0)
    )

    # If mode == "against", align avg_goals, total_goals, and cards with conceded/opponent figures so consumers get the cohort data directly
    if norm_mode == "against":
        for p_key in ("1ST", "2ND", "ALL"):
            periods_data[p_key]["total_goals"] = periods_data[p_key]["goals_conceded"]
            periods_data[p_key]["avg_goals"] = periods_data[p_key]["avg_goals_conceded"]
            periods_data[p_key]["total_yellow_cards"] = periods_data[p_key].get("total_yellow_cards_opp", 0)
            periods_data[p_key]["avg_yellow_cards"] = periods_data[p_key].get("avg_yellow_cards_opp")
            periods_data[p_key]["total_red_cards"] = periods_data[p_key].get("total_red_cards_opp", 0)
            periods_data[p_key]["avg_red_cards"] = periods_data[p_key].get("avg_red_cards_opp")

    # 5. Set pieces metrics & 15-minute interval distribution
    sp_placeholders = ",".join("?" for _ in SET_PIECE_SITUATIONS)
    sp_params = [team_id, team_id] + list(SET_PIECE_SITUATIONS) + [ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    if norm_mode == "against":
        sp_shot_cond = "((ps.is_home = 0 AND m.home_team_id = ?) OR (ps.is_home = 1 AND m.away_team_id = ?))"
        mgi_team_cond = "((m.home_team_id = ? AND mgi.team_id = m.away_team_id) OR (m.away_team_id = ? AND mgi.team_id = m.home_team_id))"
        mgi_params = [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params
    else:
        sp_shot_cond = "((ps.is_home = 1 AND m.home_team_id = ?) OR (ps.is_home = 0 AND m.away_team_id = ?))"
        mgi_team_cond = "mgi.team_id = ?"
        mgi_params = base_params

    query_sp = f"""
        SELECT
            COUNT(ps.shot_id) as set_piece_shots,
            ROUND(COALESCE(SUM(psx.calculated_xg), 0.0), 2) as set_piece_xg,
            COALESCE(SUM(CASE WHEN LOWER(COALESCE(ps.shot_type, '')) = 'goal' THEN 1 ELSE 0 END), 0) as set_piece_goals
        FROM matches m
        JOIN player_shots ps ON m.match_id = ps.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE {sp_shot_cond}
          AND LOWER(COALESCE(ps.situation, '')) IN ({sp_placeholders})
          AND m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    row_sp = db.execute(query_sp, tuple(sp_params)).fetchone()
    sp_shots = int(row_sp["set_piece_shots"] or 0) if row_sp else 0
    sp_xg = float(row_sp["set_piece_xg"] or 0.0) if row_sp else 0.0
    sp_goals = int(row_sp["set_piece_goals"] or 0) if row_sp else 0

    query_mgi = f"""
        SELECT
            COUNT(mgi.id) as total_goals,
            COALESCE(SUM(CASE WHEN mgi.is_corner_origin = 1 THEN 1 ELSE 0 END), 0) as corner_goals
        FROM match_goal_incidents mgi
        JOIN matches m ON mgi.match_id = m.match_id
        WHERE {mgi_team_cond}
          AND m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    row_mgi = db.execute(query_mgi, tuple(mgi_params)).fetchone()
    corner_goals = int(row_mgi["corner_goals"] or 0) if row_mgi else 0
    mgi_total_goals = int(row_mgi["total_goals"] or 0) if row_mgi else 0

    # Query conceded set-piece goals for the team (or scored if norm_mode == 'against')
    if norm_mode == "against":
        sp_conceded_shot_cond = "((ps.is_home = 1 AND m.home_team_id = ?) OR (ps.is_home = 0 AND m.away_team_id = ?))"
        mgi_conceded_cond = "mgi.team_id = ?"
        mgi_conceded_params = base_params
    else:
        sp_conceded_shot_cond = "((ps.is_home = 0 AND m.home_team_id = ?) OR (ps.is_home = 1 AND m.away_team_id = ?))"
        mgi_conceded_cond = "((m.home_team_id = ? AND mgi.team_id = m.away_team_id) OR (m.away_team_id = ? AND mgi.team_id = m.home_team_id))"
        mgi_conceded_params = [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    sp_conceded_params = [team_id, team_id] + list(SET_PIECE_SITUATIONS) + [ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params

    query_sp_conceded = f"""
        SELECT COALESCE(SUM(CASE WHEN LOWER(COALESCE(ps.shot_type, '')) = 'goal' THEN 1 ELSE 0 END), 0) as sp_goals
        FROM matches m
        JOIN player_shots ps ON m.match_id = ps.match_id
        WHERE {sp_conceded_shot_cond}
          AND LOWER(COALESCE(ps.situation, '')) IN ({sp_placeholders})
          AND m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    row_sp_conceded = db.execute(query_sp_conceded, tuple(sp_conceded_params)).fetchone()
    sp_goals_conceded = int(row_sp_conceded["sp_goals"] or 0) if row_sp_conceded else 0

    query_mgi_conceded = f"""
        SELECT COALESCE(SUM(CASE WHEN mgi.is_corner_origin = 1 THEN 1 ELSE 0 END), 0) as corner_goals
        FROM match_goal_incidents mgi
        JOIN matches m ON mgi.match_id = m.match_id
        WHERE {mgi_conceded_cond}
          AND m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    row_mgi_conceded = db.execute(query_mgi_conceded, tuple(mgi_conceded_params)).fetchone()
    corner_goals_conceded = int(row_mgi_conceded["corner_goals"] or 0) if row_mgi_conceded else 0

    set_piece_goals_scored = max(sp_goals, corner_goals)
    set_piece_goals_conceded = max(sp_goals_conceded, corner_goals_conceded)

    matches_count = periods_data["ALL"]["matches_count"]
    corner_goals_per_match: Optional[float] = round(float(corner_goals) / matches_count, 2) if matches_count > 0 else None
    corner_goals_pct: Optional[float] = round((float(corner_goals) * 100.0) / mgi_total_goals, 1) if mgi_total_goals > 0 else None
    sp_xg_per_match: Optional[float] = round(sp_xg / matches_count, 2) if matches_count > 0 else None
    set_piece_goals_scored_per_match: Optional[float] = round(float(set_piece_goals_scored) / matches_count, 2) if matches_count > 0 else None
    set_piece_goals_conceded_per_match: Optional[float] = round(float(set_piece_goals_conceded) / matches_count, 2) if matches_count > 0 else None

    intervals = [
        {"label": "0-15", "min_minute": 0, "max_minute": 15},
        {"label": "16-30", "min_minute": 16, "max_minute": 30},
        {"label": "31-45", "min_minute": 31, "max_minute": 45},
        {"label": "46-60", "min_minute": 46, "max_minute": 60},
        {"label": "61-75", "min_minute": 61, "max_minute": 75},
        {"label": "76-90+", "min_minute": 76, "max_minute": 999},
    ]

    intervals_query = f"""
        SELECT
            CASE
                WHEN mgi.minute BETWEEN 0 AND 15 THEN '0-15'
                WHEN mgi.minute BETWEEN 16 AND 30 THEN '16-30'
                WHEN mgi.minute BETWEEN 31 AND 45 THEN '31-45'
                WHEN mgi.minute BETWEEN 46 AND 60 THEN '46-60'
                WHEN mgi.minute BETWEEN 61 AND 75 THEN '61-75'
                WHEN mgi.minute >= 76 THEN '76-90+'
                ELSE 'unknown'
            END AS interval_bucket,
            COUNT(mgi.id) AS goals_count,
            COALESCE(SUM(CASE WHEN mgi.is_corner_origin = 1 THEN 1 ELSE 0 END), 0) AS corner_goals_count
        FROM match_goal_incidents mgi
        JOIN matches m ON mgi.match_id = m.match_id
        WHERE {mgi_team_cond}
          AND m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
        GROUP BY interval_bucket
    """
    interval_rows = db.execute(intervals_query, tuple(mgi_params)).fetchall()
    counts_by_bucket = {row["interval_bucket"]: dict(row) for row in interval_rows}

    distribution = []
    peak_interval = "76-90+"
    peak_goals = 0
    peak_pct = 0.0

    for interval in intervals:
        label = interval["label"]
        bucket_data = counts_by_bucket.get(label, {"goals_count": 0, "corner_goals_count": 0})
        g_count = int(bucket_data["goals_count"] or 0)
        cg_count = int(bucket_data["corner_goals_count"] or 0)
        pct = round((float(g_count) * 100.0) / mgi_total_goals, 1) if mgi_total_goals > 0 else 0.0

        if g_count > peak_goals:
            peak_goals = g_count
            peak_interval = label
            peak_pct = pct

        distribution.append({
            "interval": label,
            "goals": g_count,
            "corner_goals": cg_count,
            "percentage": pct
        })

    # 6. Half-Time (HT) outcomes, First Goal dynamics, Corners, Cards, & Match Estimations in the filtered cohort
    query_cohort_matches = f"""
        SELECT 
            m.match_id,
            m.home_team_id,
            m.away_team_id,
            m.home_score,
            m.away_score,
            mps_team_1t.goals AS team_1t_goals,
            mps_opp_1t.goals AS opp_1t_goals,
            mps_team_1t.corner_kicks AS ck_for_1t,
            mps_team_2t.corner_kicks AS ck_for_2t,
            mps_team_all.corner_kicks AS ck_for,
            mps_opp_all.corner_kicks AS ck_against,
            mps_team_all.yellow_cards AS yellow_cards_for,
            mps_team_all.red_cards AS red_cards_for,
            mps_opp_all.yellow_cards AS yellow_cards_against,
            mps_opp_all.red_cards AS red_cards_against
        FROM matches m
        JOIN match_period_stats mps_team_all
          ON m.match_id = mps_team_all.match_id
         AND mps_team_all.team_id = ?
         AND mps_team_all.period = 'ALL'
        JOIN match_period_stats mps_opp_all
          ON m.match_id = mps_opp_all.match_id
         AND mps_opp_all.team_id != ?
         AND mps_opp_all.period = 'ALL'
        LEFT JOIN match_period_stats mps_team_1t
          ON m.match_id = mps_team_1t.match_id
         AND mps_team_1t.team_id = ?
         AND mps_team_1t.period = '1ST'
        LEFT JOIN match_period_stats mps_opp_1t
          ON m.match_id = mps_opp_1t.match_id
         AND mps_opp_1t.team_id != ?
         AND mps_opp_1t.period = '1ST'
        LEFT JOIN match_period_stats mps_team_2t
          ON m.match_id = mps_team_2t.match_id
         AND mps_team_2t.team_id = ?
         AND mps_team_2t.period = '2ND'
        WHERE m.status = 'played'
          {season_clause}
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    cohort_params = [team_id, team_id, team_id, team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params
    cohort_matches = db.execute(query_cohort_matches, tuple(cohort_params)).fetchall()
    total_cohort_matches = len(cohort_matches)

    ht_won = 0
    ht_drawn = 0
    ht_lost = 0
    ht_valid_matches = 0

    ck_for_sum = 0
    ck_for_valid = 0
    ck_against_sum = 0
    ck_against_valid = 0
    ck_both_sum = 0
    ck_both_valid = 0
    ck_for_1t_sum = 0
    ck_for_1t_valid = 0
    ck_for_2t_sum = 0
    ck_for_2t_valid = 0
    over_8_5_corners_count = 0
    over_9_5_corners_count = 0
    over_4_5_corners_for_count = 0
    over_5_5_corners_for_count = 0
    corners_conceded_over_4_5_count = 0
    corners_conceded_valid = 0

    btts_count = 0
    clean_sheets_count = 0
    failed_to_score_count = 0
    score_valid_matches = 0

    cards_for_sum = 0
    cards_for_valid = 0
    cards_against_sum = 0
    cards_against_valid = 0
    cards_both_sum = 0
    cards_both_valid = 0
    red_cards_for_sum = 0
    red_cards_for_valid = 0
    red_cards_against_sum = 0
    red_cards_against_valid = 0
    over_3_5_cards_count = 0
    over_4_5_cards_count = 0

    for m in cohort_matches:
        t_1t = m["team_1t_goals"]
        o_1t = m["opp_1t_goals"]
        if t_1t is not None and o_1t is not None:
            ht_valid_matches += 1
            if t_1t > o_1t:
                ht_won += 1
            elif t_1t == o_1t:
                ht_drawn += 1
            else:
                ht_lost += 1

        # Corner tallies (strict NULL preservation, no dilution)
        raw_ck_for = m["ck_for"]
        raw_ck_against = m["ck_against"]
        if raw_ck_for is not None:
            c_for = int(raw_ck_for)
            ck_for_sum += c_for
            ck_for_valid += 1
            if c_for >= 5:
                over_4_5_corners_for_count += 1
            if c_for >= 6:
                over_5_5_corners_for_count += 1
        if raw_ck_against is not None:
            c_against = int(raw_ck_against)
            ck_against_sum += c_against
            ck_against_valid += 1
        if raw_ck_for is not None and raw_ck_against is not None:
            ck_both_sum += int(raw_ck_for) + int(raw_ck_against)
            ck_both_valid += 1
            if (int(raw_ck_for) + int(raw_ck_against)) > 8.5:
                over_8_5_corners_count += 1
            if (int(raw_ck_for) + int(raw_ck_against)) > 9.5:
                over_9_5_corners_count += 1

        if m["ck_for_1t"] is not None:
            ck_for_1t_sum += int(m["ck_for_1t"])
            ck_for_1t_valid += 1
        if m["ck_for_2t"] is not None:
            ck_for_2t_sum += int(m["ck_for_2t"])
            ck_for_2t_valid += 1
        elif raw_ck_for is not None and m["ck_for_1t"] is not None and int(raw_ck_for) >= int(m["ck_for_1t"]):
            ck_for_2t_sum += int(raw_ck_for) - int(m["ck_for_1t"])
            ck_for_2t_valid += 1

        # Corners conceded >= 5 always tracks opponent corners (raw_ck_against), never duplicating over_4_5_corners_for (CL-05)
        raw_c_conceded = raw_ck_against
        if raw_c_conceded is not None:
            corners_conceded_valid += 1
            if int(raw_c_conceded) >= 5:
                corners_conceded_over_4_5_count += 1

        # BTTS (Both Teams Scored), Clean Sheets, Failed to Score
        is_home = (m["home_team_id"] == team_id)
        team_score = m["home_score"] if is_home else m["away_score"]
        opp_score = m["away_score"] if is_home else m["home_score"]

        if team_score is not None and opp_score is not None:
            score_valid_matches += 1
            if team_score > 0 and opp_score > 0:
                btts_count += 1

            if norm_mode == "against":
                if team_score == 0:
                    clean_sheets_count += 1
                if opp_score == 0:
                    failed_to_score_count += 1
            else:
                if opp_score == 0:
                    clean_sheets_count += 1
                if team_score == 0:
                    failed_to_score_count += 1

        # Cards (strict NULL preservation, no dilution)
        yc_f, rc_f = m["yellow_cards_for"], m["red_cards_for"]
        yc_a, rc_a = m["yellow_cards_against"], m["red_cards_against"]
        cd_for: Optional[int] = None
        cd_against: Optional[int] = None
        if yc_f is not None or rc_f is not None:
            cd_for = int(yc_f or 0) + int(rc_f or 0)
            cards_for_sum += cd_for
            cards_for_valid += 1
        if yc_a is not None or rc_a is not None:
            cd_against = int(yc_a or 0) + int(rc_a or 0)
            cards_against_sum += cd_against
            cards_against_valid += 1
        if rc_f is not None:
            red_cards_for_sum += int(rc_f)
            red_cards_for_valid += 1
        if rc_a is not None:
            red_cards_against_sum += int(rc_a)
            red_cards_against_valid += 1
        if cd_for is not None and cd_against is not None:
            cards_both_sum += cd_for + cd_against
            cards_both_valid += 1
            if (cd_for + cd_against) > 3.5:
                over_3_5_cards_count += 1
            if (cd_for + cd_against) > 4.5:
                over_4_5_cards_count += 1

    match_ids = [m["match_id"] for m in cohort_matches]
    first_goal_team_by_match = {}
    if match_ids:
        placeholders = ",".join("?" for _ in match_ids)
        query_first_goals = f"""
            SELECT mgi.match_id, mgi.team_id, mgi.minute, mgi.id
            FROM match_goal_incidents mgi
            WHERE mgi.match_id IN ({placeholders})
            ORDER BY mgi.minute ASC, mgi.id ASC
        """
        mgi_first_rows = db.execute(query_first_goals, tuple(match_ids)).fetchall()
        for r in mgi_first_rows:
            mid = r["match_id"]
            if mid not in first_goal_team_by_match:
                first_goal_team_by_match[mid] = r["team_id"]

    # Conceded early goals (0-20 min)
    conceded_early_0_20_count = 0
    if match_ids:
        placeholders = ",".join("?" for _ in match_ids)
        if norm_mode == "against":
            early_cond = f"mgi.match_id IN ({placeholders}) AND mgi.team_id = ? AND mgi.minute <= 20"
        else:
            early_cond = f"mgi.match_id IN ({placeholders}) AND mgi.team_id != ? AND mgi.minute <= 20"
        query_early = f"""
            SELECT COUNT(DISTINCT mgi.match_id) as early_matches
            FROM match_goal_incidents mgi
            WHERE {early_cond}
        """
        row_early = db.execute(query_early, tuple(match_ids + [team_id])).fetchone()
        conceded_early_0_20_count = int(row_early["early_matches"] or 0) if row_early else 0

    # Penalties awarded, scored, and conceded in cohort
    penalties_awarded = 0
    penalties_scored = 0
    penalties_conceded = 0
    if match_ids:
        placeholders = ",".join("?" for _ in match_ids)
        pen_query = f"""
            SELECT
                CASE
                    WHEN (ps.is_home = 1 AND m.home_team_id = ?) OR (ps.is_home = 0 AND m.away_team_id = ?) THEN 'for'
                    ELSE 'against'
                END AS direction,
                LOWER(COALESCE(ps.shot_type, '')) as shot_type,
                COUNT(ps.shot_id) as cnt
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            WHERE ps.match_id IN ({placeholders})
              AND LOWER(COALESCE(ps.situation, '')) = 'penalty'
            GROUP BY direction, LOWER(COALESCE(ps.shot_type, ''))
        """
        pen_rows = db.execute(pen_query, tuple([team_id, team_id] + match_ids)).fetchall()
        for pr in pen_rows:
            d = pr["direction"]
            st = pr["shot_type"]
            cnt = int(pr["cnt"] or 0)
            if norm_mode == "against":
                if d == "against":
                    penalties_awarded += cnt
                    if st == "goal":
                        penalties_scored += cnt
                else:
                    penalties_conceded += cnt
            else:
                if d == "for":
                    penalties_awarded += cnt
                    if st == "goal":
                        penalties_scored += cnt
                else:
                    penalties_conceded += cnt

    sf_w, sf_d, sf_l = 0, 0, 0
    cf_w, cf_d, cf_l = 0, 0, 0

    for m in cohort_matches:
        mid = m["match_id"]
        if mid not in first_goal_team_by_match:
            continue
        fg_team = first_goal_team_by_match[mid]
        is_home = (m["home_team_id"] == team_id)
        team_score = m["home_score"] if is_home else m["away_score"]
        opp_score = m["away_score"] if is_home else m["home_score"]

        if team_score is None or opp_score is None:
            continue

        if team_score > opp_score:
            outcome = "W"
        elif team_score == opp_score:
            outcome = "D"
        else:
            outcome = "L"

        if fg_team == team_id:
            if outcome == "W":
                sf_w += 1
            elif outcome == "D":
                sf_d += 1
            else:
                sf_l += 1
        else:
            if outcome == "W":
                cf_w += 1
            elif outcome == "D":
                cf_d += 1
            else:
                cf_l += 1

    scored_first_count = sf_w + sf_d + sf_l
    scored_first_record = f"{sf_w}V-{sf_d}E-{sf_l}D"
    conceded_first_count = cf_w + cf_d + cf_l
    conceded_first_record = f"{cf_w}V-{cf_d}E-{cf_l}D"

    # Aggregated averages for Cards 1, 2, 3 (strictly non-diluted denominators)
    corners_for_avg = round(float(ck_for_sum) / ck_for_valid, 2) if ck_for_valid > 0 else None
    corners_against_avg = round(float(ck_against_sum) / ck_against_valid, 2) if ck_against_valid > 0 else None
    corners_total_avg = round(float(ck_both_sum) / ck_both_valid, 2) if ck_both_valid > 0 else None

    corners_1t_avg = round(float(ck_for_1t_sum) / ck_for_1t_valid, 2) if ck_for_1t_valid > 0 else None
    corners_2t_avg = round(float(ck_for_2t_sum) / ck_for_2t_valid, 2) if ck_for_2t_valid > 0 else None
    over_4_5_corners_for_pct: Optional[float] = round((over_4_5_corners_for_count * 100.0) / ck_for_valid, 1) if ck_for_valid > 0 else None
    over_5_5_corners_for_pct: Optional[float] = round((over_5_5_corners_for_count * 100.0) / ck_for_valid, 1) if ck_for_valid > 0 else None
    corners_conceded_over_4_5_pct: Optional[float] = round((corners_conceded_over_4_5_count * 100.0) / corners_conceded_valid, 1) if corners_conceded_valid > 0 else None
    over_4_5_cards_pct: Optional[float] = round((over_4_5_cards_count * 100.0) / cards_both_valid, 1) if cards_both_valid > 0 else None

    clean_sheets_pct: Optional[float] = round((clean_sheets_count * 100.0) / score_valid_matches, 1) if score_valid_matches > 0 else None
    failed_to_score_pct: Optional[float] = round((failed_to_score_count * 100.0) / score_valid_matches, 1) if score_valid_matches > 0 else None
    conceded_early_0_20_pct: Optional[float] = round((conceded_early_0_20_count * 100.0) / total_cohort_matches, 1) if total_cohort_matches > 0 else None

    # Real fouls from Flashscore (or PMS fallback), never multiplied by magic ratio
    fouls_committed_avg = periods_data["ALL"]["avg_fouls"]
    fouls_drawn_avg = periods_data["ALL"]["avg_fouls_received"]

    cards_for_avg = round(float(cards_for_sum) / cards_for_valid, 2) if cards_for_valid > 0 else None
    cards_forced_avg = round(float(cards_against_sum) / cards_against_valid, 2) if cards_against_valid > 0 else None
    cards_match_total_avg = round(float(cards_both_sum) / cards_both_valid, 2) if cards_both_valid > 0 else None

    # Keep discipline_stats strictly on the club's own discipline in both 'for' and 'against' modes (CL-01)
    red_cards_total = red_cards_for_sum
    red_cards_valid = red_cards_for_valid
    red_cards_avg = round(float(red_cards_total) / red_cards_valid, 2) if red_cards_valid > 0 else None

    # Goals 1T and 2T splits
    goals_1t = periods_data["1ST"]["total_goals"]
    goals_2t = periods_data["2ND"]["total_goals"]
    tot_goals = goals_1t + goals_2t
    pct_goals_2t: Optional[float] = round((float(goals_2t) * 100.0) / tot_goals, 1) if tot_goals > 0 else None

    # 2H Cards concentration percentage (team's own cards, aligned with cards_for_avg and red_cards_avg)
    tot_cards = team_cards_1h + team_cards_2h
    cards_2h_pct = round((float(team_cards_2h) * 100.0) / tot_cards, 1) if tot_cards > 0 else None

    return {
        "team_id": team_id,
        "mode": norm_mode,
        "tournament": tournament,
        "venue": norm_venue,
        "matches_count": matches_count,
        "xg_half_source": xg_half_source,
        "fouls_source": fouls_source,
        "periods": periods_data,
        "clean_sheets_count": clean_sheets_count,
        "clean_sheets_pct": clean_sheets_pct,
        "failed_to_score_count": failed_to_score_count,
        "failed_to_score_pct": failed_to_score_pct,
        "conceded_early_0_20_count": conceded_early_0_20_count,
        "conceded_early_0_20_pct": conceded_early_0_20_pct,
        "red_cards_total": red_cards_total,
        "red_cards_avg": red_cards_avg,
        "penalties_awarded": penalties_awarded,
        "penalties_scored": penalties_scored,
        "penalties_conceded": penalties_conceded,
        "corners_conceded_over_4_5_count": corners_conceded_over_4_5_count,
        "corners_conceded_over_4_5_pct": corners_conceded_over_4_5_pct,
        "over_4_5_corners_for_count": over_4_5_corners_for_count,
        "over_4_5_corners_for_pct": over_4_5_corners_for_pct,
        "over_5_5_corners_for_count": over_5_5_corners_for_count,
        "over_5_5_corners_for_pct": over_5_5_corners_for_pct,
        "over_4_5_cards_count": over_4_5_cards_count,
        "over_4_5_cards_pct": over_4_5_cards_pct,
        "corners_1t_avg": corners_1t_avg,
        "corners_2t_avg": corners_2t_avg,
        "ht_won": ht_won,
        "ht_drawn": ht_drawn,
        "ht_lost": ht_lost,
        "ht_outcomes": {
            "ht_won": ht_won,
            "ht_drawn": ht_drawn,
            "ht_lost": ht_lost,
        },
        "scored_first_count": scored_first_count,
        "scored_first_record": scored_first_record,
        "conceded_first_count": conceded_first_count,
        "conceded_first_record": conceded_first_record,
        "first_goal": {
            "scored_first_count": scored_first_count,
            "scored_first_record": scored_first_record,
            "conceded_first_count": conceded_first_count,
            "conceded_first_record": conceded_first_record,
        },
        "set_pieces": {
            "corner_goals": corner_goals,
            "corner_goals_per_match": corner_goals_per_match,
            "corner_goals_pct": corner_goals_pct,
            "corner_goals_conceded": corner_goals_conceded,
            "set_piece_shots": sp_shots,
            "set_piece_goals": set_piece_goals_scored,
            "set_piece_goals_per_match": set_piece_goals_scored_per_match,
            "set_piece_goals_conceded": set_piece_goals_conceded,
            "set_piece_goals_conceded_per_match": set_piece_goals_conceded_per_match,
            "set_piece_xg": sp_xg,
            "set_piece_xg_per_match": sp_xg_per_match,
            "penalties_awarded": penalties_awarded,
            "penalties_scored": penalties_scored,
            "penalties_conceded": penalties_conceded,
        },
        "goal_distribution": {
            "total_goals": mgi_total_goals,
            "intervals": distribution,
            "peak_interval": peak_interval,
            "peak_goals": peak_goals,
            "peak_pct": peak_pct
        },
        # Floor 2 Estimation & Frequency Metrics
        "corner_stats": {
            "corners_for_avg": corners_for_avg,
            "corners_against_avg": corners_against_avg,
            "corners_total_avg": corners_total_avg,
            "corners_1t_avg": corners_1t_avg,
            "corners_2t_avg": corners_2t_avg,
            "over_8_5_corners": {
                "count": over_8_5_corners_count,
                "total": ck_both_valid,
            },
            "over_9_5_corners": {
                "count": over_9_5_corners_count,
                "total": ck_both_valid,
            },
            "over_4_5_corners_for": {
                "count": over_4_5_corners_for_count,
                "total": ck_for_valid,
            },
            "over_4_5_corners_for_count": over_4_5_corners_for_count,
            "over_4_5_corners_for_pct": over_4_5_corners_for_pct,
            "over_5_5_corners_for": {
                "count": over_5_5_corners_for_count,
                "total": ck_for_valid,
            },
            "over_5_5_corners_for_count": over_5_5_corners_for_count,
            "over_5_5_corners_for_pct": over_5_5_corners_for_pct,
            "corners_conceded_over_4_5": {
                "count": corners_conceded_over_4_5_count,
                "total": corners_conceded_valid,
            },
            "corners_conceded_over_4_5_count": corners_conceded_over_4_5_count,
            "corners_conceded_over_4_5_pct": corners_conceded_over_4_5_pct,
            "set_piece_goals": max(sp_goals, corner_goals),
            "corner_goals": corner_goals,
        },
        "time_splits": {
            "goals_1t": goals_1t,
            "goals_2t": goals_2t,
            "pct_goals_2t": pct_goals_2t,
            "peak_scoring_interval": peak_interval,
            "corners_1t_avg": corners_1t_avg,
            "corners_2t_avg": corners_2t_avg,
        },
        "match_dynamics": {
            "btts": {
                "count": btts_count,
                "total": score_valid_matches,
            },
            "clean_sheets": {
                "count": clean_sheets_count,
                "total": score_valid_matches,
            },
            "clean_sheets_pct": clean_sheets_pct,
            "failed_to_score": {
                "count": failed_to_score_count,
                "total": score_valid_matches,
            },
            "failed_to_score_pct": failed_to_score_pct,
            "conceded_early_0_20": {
                "count": conceded_early_0_20_count,
                "total": total_cohort_matches,
            },
            "conceded_early_0_20_pct": conceded_early_0_20_pct,
            "ht_won": {
                "count": ht_won,
                "total": ht_valid_matches,
            },
            "ht_drawn": {
                "count": ht_drawn,
                "total": ht_valid_matches,
            },
            "ht_lost": {
                "count": ht_lost,
                "total": ht_valid_matches,
            },
            "scored_first": {
                "count": scored_first_count,
                "total": score_valid_matches,
                "record": scored_first_record,
                "breakdown": {
                    "wins": sf_w,
                    "draws": sf_d,
                    "losses": sf_l,
                },
            },
            "conceded_first": {
                "count": conceded_first_count,
                "total": score_valid_matches,
                "record": conceded_first_record,
                "breakdown": {
                    "wins": cf_w,
                    "draws": cf_d,
                    "losses": cf_l,
                },
            },
        },
        "discipline_stats": {
            "fouls_committed_avg": fouls_committed_avg,
            "fouls_drawn_avg": fouls_drawn_avg,
            "cards_for_avg": cards_for_avg,
            "cards_forced_avg": cards_forced_avg,
            "cards_match_total_avg": cards_match_total_avg,
            "red_cards_total": red_cards_total,
            "red_cards_avg": red_cards_avg,
            "over_3_5_cards": {
                "count": over_3_5_cards_count,
                "total": cards_both_valid,
            },
            "over_4_5_cards": {
                "count": over_4_5_cards_count,
                "total": cards_both_valid,
            },
            "over_4_5_cards_count": over_4_5_cards_count,
            "over_4_5_cards_pct": over_4_5_cards_pct,
            "cards_2h_pct": cards_2h_pct,
        },
    }


def get_team_set_piece_metrics(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    venue: str = "all",
    mode: str = "for",
    context_filter: str = "all"
) -> Dict[str, Any]:
    """
    Returns set piece metrics and 15-minute goal distribution for team_id.
    Delegates to get_team_period_metrics for unified computation.
    """
    full_data = get_team_period_metrics(db, team_id, tournament=tournament, venue=venue, mode=mode, context_filter=context_filter)
    return {
        "team_id": team_id,
        "mode": full_data.get("mode", mode),
        "tournament": tournament,
        "venue": full_data.get("venue", venue),
        "total_goals": full_data["goal_distribution"]["total_goals"],
        "corner_goals": full_data["set_pieces"]["corner_goals"],
        "corner_goals_pct": full_data["set_pieces"]["corner_goals_pct"],
        "corner_goals_conceded": full_data["set_pieces"].get("corner_goals_conceded", 0),
        "set_piece_xg": full_data["set_pieces"]["set_piece_xg"],
        "set_piece_xg_per_match": full_data["set_pieces"]["set_piece_xg_per_match"],
        "set_piece_goals": full_data["set_pieces"]["set_piece_goals"],
        "set_piece_goals_per_match": full_data["set_pieces"]["set_piece_goals_per_match"],
        "set_piece_goals_conceded": full_data["set_pieces"]["set_piece_goals_conceded"],
        "set_piece_goals_conceded_per_match": full_data["set_pieces"]["set_piece_goals_conceded_per_match"],
        "penalties_awarded": full_data["set_pieces"]["penalties_awarded"],
        "penalties_scored": full_data["set_pieces"]["penalties_scored"],
        "penalties_conceded": full_data["set_pieces"]["penalties_conceded"],
        "corners_conceded_over_4_5": full_data["corner_stats"]["corners_conceded_over_4_5"],
        "corners_conceded_over_4_5_count": full_data["corner_stats"]["corners_conceded_over_4_5_count"],
        "corners_conceded_over_4_5_pct": full_data["corner_stats"]["corners_conceded_over_4_5_pct"],
        "intervals": full_data["goal_distribution"]["intervals"],
        "peak_interval": full_data["goal_distribution"]["peak_interval"],
        "peak_goals": full_data["goal_distribution"]["peak_goals"],
        "peak_pct": full_data["goal_distribution"]["peak_pct"]
    }


# Normalized pitch coordinates (0-100 length x, 0-100 width y) for horizontal soccer pitch (Attack -> Right)
# GK on the left (x ~ 10), Forwards on the right (x ~ 85)
SLOT_HORIZONTAL_PITCH_COORDS: Dict[str, Tuple[float, float]] = {
    # Goalkeepers
    "GK": (10.0, 50.0),
    "G": (10.0, 50.0),
    # Defenders
    "LB": (28.0, 87.0),
    "LCB": (26.0, 63.0),
    "CB": (22.0, 50.0),
    "RCB": (26.0, 37.0),
    "RB": (28.0, 13.0),
    "LWB": (38.0, 90.0),
    "RWB": (38.0, 10.0),
    # Midfielders
    "CDM": (45.0, 50.0),
    "LDM": (45.0, 66.0),
    "RDM": (45.0, 34.0),
    "LCM": (56.0, 65.0),
    "CM": (55.0, 50.0),
    "RCM": (56.0, 35.0),
    "LM": (62.0, 86.0),
    "RM": (62.0, 14.0),
    "LAM": (68.0, 72.0),
    "CAM": (66.0, 50.0),
    "RAM": (68.0, 28.0),
    # Forwards
    "LW": (78.0, 84.0),
    "RW": (78.0, 16.0),
    "ST": (85.0, 50.0),
    "CF": (85.0, 50.0),
    "LS": (84.0, 64.0),
    "RS": (84.0, 36.0),
}

# Formation sort order mapping from Defense to Attack (Left to Right)
SLOT_LINE_ORDER: Dict[str, int] = {
    "GK": 1, "G": 1,
    "LB": 2, "LCB": 3, "CB": 4, "RCB": 5, "RB": 6, "LWB": 7, "RWB": 8,
    "LDM": 9, "CDM": 10, "RDM": 11,
    "LM": 12, "LCM": 13, "CM": 14, "RCM": 15, "RM": 16,
    "LAM": 17, "CAM": 18, "RAM": 19,
    "LW": 20, "ST": 21, "CF": 21, "RW": 22, "LS": 23, "RS": 24
}

# Tactical equivalent positions for flexible slot matching grouped by functional lane/sector
SLOT_EQUIVALENTS: Dict[str, List[str]] = {
    # Goalkeepers
    "GK": ["GK", "G"],
    "G": ["G", "GK"],
    # Fullbacks & Wingbacks
    "LB": ["LB", "LWB", "D"],
    "RB": ["RB", "RWB", "D"],
    "LWB": ["LWB", "LM", "LW", "LAM", "LB", "D"],
    "RWB": ["RWB", "RM", "RW", "RAM", "RB", "D"],
    # Center backs: ('CB', 'LCB', 'RCB')
    "LCB": ["LCB", "CB", "RCB", "D"],
    "RCB": ["RCB", "CB", "LCB", "D"],
    "CB": ["CB", "LCB", "RCB", "D"],
    # Central Defensive Midfielders: ('CDM', 'DM', 'LDM', 'RDM')
    "CDM": ["CDM", "DM", "LDM", "RDM", "CM", "M"],
    "LDM": ["LDM", "CDM", "DM", "RDM", "LCM", "M"],
    "RDM": ["RDM", "CDM", "DM", "LDM", "RCM", "M"],
    # Central Midfielders
    "CM": ["CM", "LCM", "RCM", "CDM", "M"],
    "LCM": ["LCM", "CM", "RCM", "LDM", "M"],
    "RCM": ["RCM", "CM", "LCM", "RDM", "M"],
    # Left Flank: ('LM', 'LW', 'LAM', 'LWB')
    "LM": ["LM", "LW", "LAM", "LWB"],
    "LW": ["LW", "LM", "LAM", "LWB", "F"],
    "LAM": ["LAM", "LM", "LW", "LWB", "CAM"],
    # Right Flank: ('RM', 'RW', 'RAM', 'RWB')
    "RM": ["RM", "RW", "RAM", "RWB"],
    "RW": ["RW", "RM", "RAM", "RWB", "F"],
    "RAM": ["RAM", "RM", "RW", "RWB", "CAM"],
    # Central Attacking Midfielders: ('CAM', 'AM', 'SS')
    "CAM": ["CAM", "AM", "SS", "LAM", "RAM"],
    # Forwards
    "ST": ["ST", "CF", "LS", "RS", "F"],
    "CF": ["CF", "ST", "LS", "RS", "SS", "F"],
    "LS": ["LS", "ST", "CF", "RS", "LW", "F"],
    "RS": ["RS", "ST", "CF", "LS", "RW", "F"],
}

# Position group affinity mapping
SLOT_TARGET_GROUP: Dict[str, str] = {
    "GK": "Goalkeeper", "G": "Goalkeeper",
    "LB": "Defender", "LCB": "Defender", "CB": "Defender", "RCB": "Defender", "RB": "Defender", "LWB": "Defender", "RWB": "Defender",
    "LDM": "Midfielder", "CDM": "Midfielder", "RDM": "Midfielder",
    "LM": "Midfielder", "LCM": "Midfielder", "CM": "Midfielder", "RCM": "Midfielder", "RM": "Midfielder",
    "LAM": "Midfielder", "CAM": "Midfielder", "RAM": "Midfielder",
    "LW": "Forward", "RW": "Forward", "ST": "Forward", "CF": "Forward", "LS": "Forward", "RS": "Forward"
}


def _get_pitch_coords(slot: str, all_slots: List[str]) -> Tuple[float, float]:
    """Calculate pitch coordinates dynamically adapting vertical dispersion for 3/5-defender systems."""
    has_cb = "CB" in all_slots
    if has_cb:
        if slot == "LCB":
            return (26.0, 71.0)
        elif slot == "CB":
            return (22.0, 50.0)
        elif slot == "RCB":
            return (26.0, 29.0)
        elif slot == "LWB":
            return (38.0, 90.0)
        elif slot == "RWB":
            return (38.0, 10.0)
        elif slot == "LB":
            return (28.0, 88.0)
        elif slot == "RB":
            return (28.0, 12.0)
    else:
        if slot == "LCB":
            return (26.0, 63.0)
        elif slot == "RCB":
            return (26.0, 37.0)
        elif slot == "LB":
            return (28.0, 87.0)
        elif slot == "RB":
            return (28.0, 13.0)

    return SLOT_HORIZONTAL_PITCH_COORDS.get(slot, (50.0, 50.0))


def _get_formation_outfield_sum(formation: str) -> int:
    """Calculate the total outfield players in a formation label string."""
    try:
        parts = [int(p) for p in formation.split("-") if p.isdigit()]
        return sum(parts)
    except Exception:
        return 0


def _determine_formation_label(positions: List[str]) -> str:
    """
    Format tactical positions list into standard football formation (e.g., '4-2-3-1', '5-1-2-2', '4-3-3', '4-1-4-1').
    Always guarantees that outfield lines sum to 10.
    """
    outfield = [p for p in positions if p not in ("GK", "G")]
    d_count = sum(1 for p in outfield if p in ("CB", "LCB", "RCB", "LB", "RB", "LWB", "RWB"))
    dm_count = sum(1 for p in outfield if p in ("CDM", "LDM", "RDM"))
    cm_count = sum(1 for p in outfield if p in ("CM", "LCM", "RCM"))
    am_count = sum(1 for p in outfield if p in ("CAM", "LAM", "RAM", "LM", "RM"))
    f_count = sum(1 for p in outfield if p in ("ST", "LS", "RS", "CF", "LW", "RW"))
    mid_total = dm_count + cm_count + am_count

    if d_count + mid_total + f_count != 10:
        return "4-2-3-1"

    # 5-defender formations
    if d_count == 5:
        if dm_count == 1 and cm_count == 2 and am_count == 0 and f_count == 2:
            return "5-1-2-2"
        if mid_total == 3 and f_count == 2:
            return "5-3-2"
        if mid_total == 4 and f_count == 1:
            return "5-4-1"
        if mid_total == 2 and f_count == 3:
            return "5-2-3"
        if dm_count > 0 and (cm_count + am_count) > 0 and f_count > 0:
            return f"5-{dm_count}-{cm_count + am_count}-{f_count}"
        if mid_total > 0 and f_count > 0:
            return f"5-{mid_total}-{f_count}"

    # 4-defender formations
    if d_count == 4:
        if dm_count == 2 and am_count == 3 and f_count == 1:
            return "4-2-3-1"
        if dm_count == 1 and cm_count == 2 and am_count == 2 and f_count == 1:
            return "4-1-4-1"
        if dm_count == 0 and cm_count == 2 and am_count == 2 and f_count == 2:
            return "4-4-2"
        if (dm_count + cm_count) == 3 and am_count == 0 and f_count == 3:
            return "4-3-3"
        if dm_count == 1 and cm_count == 2 and am_count == 1 and f_count == 2:
            return "4-3-1-2"
        if dm_count == 0 and cm_count == 2 and am_count == 3 and f_count == 1:
            return "4-2-3-1"
        if mid_total == 5 and f_count == 1:
            return "4-2-3-1" if am_count >= 3 else "4-1-4-1"
        if mid_total == 4 and f_count == 2:
            return "4-4-2"
        if mid_total == 3 and f_count == 3:
            return "4-3-3"
        if dm_count > 0 and (cm_count + am_count) > 0 and f_count > 0:
            return f"4-{dm_count}-{cm_count + am_count}-{f_count}"
        if mid_total > 0 and f_count > 0:
            return f"4-{mid_total}-{f_count}"

    # 3-defender formations
    if d_count == 3:
        if mid_total == 4 and f_count == 3:
            return "3-4-3"
        if (cm_count + dm_count) == 2 and am_count == 4 and f_count == 1:
            return "3-4-2-1"
        if mid_total == 5 and f_count == 2:
            return "3-5-2"
        if dm_count > 0 and (cm_count + am_count) > 0 and f_count > 0:
            return f"3-{dm_count}-{cm_count + am_count}-{f_count}"
        if mid_total > 0 and f_count > 0:
            return f"3-{mid_total}-{f_count}"

    if d_count > 0 and mid_total > 0 and f_count > 0 and (d_count + mid_total + f_count == 10):
        return f"{d_count}-{mid_total}-{f_count}"

    return "4-2-3-1"


def get_team_most_used_xi(
    db: sqlite3.Connection,
    team_id: int,
    tournament: str = "all",
    venue: str = "all",
    context_filter: str = "all"
) -> Dict[str, Any]:
    """
    Returns the team's Most-Used XI (Opta / TheAnalyst standard):
    - Identifies the team's most frequent valid tactical formation (outfield sum == 10) in the cohort.
    - Selects the player with the best role fit and minutes in each slot without duplicates.
    - Normalizes pitch coordinates for horizontal pitch layout (Attack -> Right) with anti-collision spacing.
    - Calculates minutes share (% of total possible cohort minutes), age, apps, goals, and assists.
    """
    tourn_expr = _build_tournament_expr(db, match_alias="m")
    tourn_clause = ""
    tourn_param: List[Any] = []
    norm_tourn = tournament.strip().lower() if tournament else "all"
    if norm_tourn in ("apertura", "clausura"):
        target_tourn = "Apertura" if norm_tourn == "apertura" else "Clausura"
        tourn_clause = f"AND {tourn_expr} = ?"
        tourn_param = [target_tourn]

    venue_clause = ""
    venue_param: List[Any] = []
    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue == "home":
        venue_clause = "AND m.home_team_id = ?"
        venue_param = [team_id]
    elif norm_venue == "away":
        venue_clause = "AND m.away_team_id = ?"
        venue_param = [team_id]

    ctx_clause, ctx_params = _build_context_clause(context_filter, team_id=team_id, table_alias="m")
    norm_cf = (context_filter or "all").strip().lower()
    if norm_cf not in ("vs_elite", "vs_rest", "altitude", "sea_level"):
        norm_cf = "all"

    # 1. Exact cohort match_ids (strictly season_id = ACTIVE_SEASON_ID and status = 'played')
    matches_query = f"""
        SELECT DISTINCT m.match_id
        FROM matches m
        WHERE (m.home_team_id = ? OR m.away_team_id = ?)
          AND m.status = 'played'
          AND m.season_id = ?
          {tourn_clause}
          {venue_clause}
          {ctx_clause}
    """
    mc_params = [team_id, team_id, ACTIVE_SEASON_ID] + tourn_param + venue_param + ctx_params
    cohort_match_ids = [r["match_id"] for r in db.execute(matches_query, mc_params).fetchall()]
    total_matches = len(cohort_match_ids)

    if total_matches == 0:
        return {
            "team_id": team_id,
            "tournament": tournament,
            "venue": norm_venue,
            "context_filter": norm_cf,
            "formation": "4-2-3-1",
            "total_matches": 0,
            "max_minutes": 0,
            "cards_source": None,
            "cards_matches_covered": 0,
            "cards_coverage_pct": None,
            "players": [],
        }

    max_team_minutes = total_matches * 90
    match_placeholders = ",".join("?" for _ in cohort_match_ids)

    # 2. Identify the most frequent valid starting formation (strictly starters: was_substitute = 0)
    formation_query = f"""
        SELECT pms.match_id, GROUP_CONCAT(pms.position) as formation_slots
        FROM (
            SELECT match_id, team_id, position
            FROM player_match_stats
            WHERE team_id = ?
              AND match_id IN ({match_placeholders})
              AND COALESCE(was_substitute, 0) = 0
              AND position NOT IN ('G', 'D', 'M', 'F')
              AND position IS NOT NULL
            ORDER BY match_id, team_id, position
        ) pms
        GROUP BY pms.match_id
    """
    form_rows = db.execute(formation_query, [team_id] + cohort_match_ids).fetchall()

    from collections import Counter
    valid_formations = Counter()
    fallback_slots = ["GK", "RB", "RCB", "LCB", "LB", "RDM", "LDM", "RAM", "CAM", "LAM", "ST"]

    for r in form_rows:
        if not r["formation_slots"]:
            continue
        slots = [s.strip() for s in r["formation_slots"].split(",") if s.strip()]
        if len(slots) != 11:
            continue
        lbl = _determine_formation_label(slots)
        if _get_formation_outfield_sum(lbl) == 10 and ("GK" in slots or "G" in slots):
            valid_formations[(lbl, tuple(slots))] += 1

    if valid_formations:
        (formation_label, selected_slots_tuple), _ = valid_formations.most_common(1)[0]
        selected_slots = list(selected_slots_tuple)
    else:
        formation_label = "4-2-3-1"
        selected_slots = fallback_slots

    # 3. Query all candidate players and their minutes across positions in the cohort
    cands_query = f"""
        SELECT
            pms.player_id,
            pms.position,
            p.name,
            p.shirt_number,
            p.position_group,
            p.date_of_birth,
            SUM(pms.minutes_played) as pos_minutes
        FROM player_match_stats pms
        JOIN players p ON pms.player_id = p.player_id
        WHERE pms.team_id = ?
          AND pms.match_id IN ({match_placeholders})
        GROUP BY pms.player_id, pms.position
        HAVING SUM(pms.minutes_played) > 0
    """
    cands_rows = db.execute(cands_query, [team_id] + cohort_match_ids).fetchall()

    # Query direct per-match cohort stats including fouls and saves (no proportional scaling!)
    has_pms_fouls = _table_has_columns(db, "player_match_stats", ("fouls",))
    has_pms_saves = _table_has_columns(db, "player_match_stats", ("saves",))
    fouls_select = "SUM(pms.fouls) as total_fouls, COUNT(pms.fouls) as fouls_nn," if has_pms_fouls else "NULL as total_fouls, 0 as fouls_nn,"
    saves_select = "SUM(pms.saves) as total_saves, COUNT(pms.saves) as saves_nn," if has_pms_saves else "NULL as total_saves, 0 as saves_nn,"

    overall_stats_query = f"""
        WITH match_starters AS (
            SELECT 
                pms.match_id,
                pms.player_id,
                ROW_NUMBER() OVER (
                    PARTITION BY pms.match_id, pms.team_id
                    ORDER BY 
                        CASE 
                            WHEN pms.was_substitute = 0 THEN 0
                            WHEN pms.was_substitute = 1 THEN 2
                            ELSE 1
                        END ASC,
                        COALESCE(pms.minutes_played, 0) DESC,
                        (SELECT COUNT(*) FROM player_passes pp WHERE pp.match_id = pms.match_id AND pp.player_id = pms.player_id) DESC,
                        pms.player_id ASC
                ) as starter_rank
            FROM player_match_stats pms
            WHERE pms.team_id = ?
              AND pms.match_id IN ({match_placeholders})
              AND pms.minutes_played > 0
        )
        SELECT
            pms.player_id,
            COUNT(DISTINCT CASE WHEN pms.minutes_played > 0 THEN pms.match_id END) as apps,
            COUNT(DISTINCT CASE WHEN ms.starter_rank <= 11 THEN pms.match_id END) as starts,
            SUM(pms.minutes_played) as total_minutes,
            COALESCE(SUM(pms.goals), 0) as goals,
            COALESCE(SUM(pms.assists), 0) as assists,
            {fouls_select}
            {saves_select}
            COALESCE(SUM(pms.total_shots), 0) as total_shots
        FROM player_match_stats pms
        LEFT JOIN match_starters ms ON pms.match_id = ms.match_id AND pms.player_id = ms.player_id
        WHERE pms.team_id = ?
          AND pms.match_id IN ({match_placeholders})
        GROUP BY pms.player_id
    """
    overall_params = [team_id] + cohort_match_ids + [team_id] + cohort_match_ids
    overall_rows = db.execute(overall_stats_query, overall_params).fetchall()
    overall_map = {r["player_id"]: dict(r) for r in overall_rows}

    # Cards strategy (no proportional proration):
    # 1. Check match_card_incidents coverage across cohort_match_ids (plus confirmed 0-card matches in match_period_stats).
    # 2. If 100% covered -> use exact match_card_incidents counts.
    # 3. Else if unfiltered (all/all/all) -> use real full-season player_season_stats without proration.
    # 4. Else (filtered sub-cohort with <100% incident coverage) -> return None + coverage metadata.
    has_cohort_filter = bool(tourn_param or venue_param or ctx_params)
    mci_yc_map: Dict[int, int] = {}
    mci_rc_map: Dict[int, int] = {}
    covered_card_match_ids: set = set()

    if _table_has_columns(db, "match_card_incidents", ("match_id", "team_id", "player_id", "card_type")):
        mci_cov_rows = db.execute(
            f"SELECT DISTINCT match_id FROM match_card_incidents WHERE match_id IN ({match_placeholders})",
            cohort_match_ids,
        ).fetchall()
        covered_card_match_ids.update(r["match_id"] for r in mci_cov_rows)

        if _table_has_columns(db, "match_period_stats", ("match_id", "period", "yellow_cards", "red_cards")):
            zero_card_rows = db.execute(
                f"""
                SELECT match_id
                FROM match_period_stats
                WHERE match_id IN ({match_placeholders})
                  AND period = 'ALL'
                GROUP BY match_id
                HAVING COUNT(yellow_cards) > 0
                   AND COUNT(red_cards) > 0
                   AND SUM(yellow_cards) = 0
                   AND SUM(red_cards) = 0
                """,
                cohort_match_ids,
            ).fetchall()
            covered_card_match_ids.update(r["match_id"] for r in zero_card_rows)

        has_rescinded = _table_has_columns(db, "match_card_incidents", ("rescinded",))
        rescinded_clause = "AND COALESCE(mci.rescinded, 0) = 0" if has_rescinded else ""
        mci_rows = db.execute(
            f"""
            SELECT
                mci.player_id,
                SUM(CASE WHEN LOWER(COALESCE(mci.card_type, '')) = 'yellow' THEN 1 ELSE 0 END) AS yellow_cards,
                SUM(CASE WHEN LOWER(COALESCE(mci.card_type, '')) IN ('red', 'yellowred', 'yellow_red') THEN 1 ELSE 0 END) AS red_cards
            FROM match_card_incidents mci
            WHERE mci.match_id IN ({match_placeholders})
              AND mci.team_id = ?
              {rescinded_clause}
            GROUP BY mci.player_id
            """,
            cohort_match_ids + [team_id],
        ).fetchall()
        for r in mci_rows:
            mci_yc_map[r["player_id"]] = int(r["yellow_cards"] or 0)
            mci_rc_map[r["player_id"]] = int(r["red_cards"] or 0)

    cards_matches_covered = len(covered_card_match_ids)
    cards_coverage_pct = round((cards_matches_covered * 100.0) / total_matches, 1) if total_matches > 0 else None

    pss_yc_map: Dict[int, Optional[int]] = {}
    pss_rc_map: Dict[int, Optional[int]] = {}
    if cards_matches_covered >= total_matches:
        cards_source: Optional[str] = "match_card_incidents"
    elif not has_cohort_filter and _table_has_columns(db, "player_season_stats", ("player_id", "team_id", "yellow_cards", "red_cards")):
        cards_source = "player_season_stats"
        cohort_pids = list(overall_map.keys())
        if cohort_pids:
            pid_ph = ",".join("?" for _ in cohort_pids)
            has_pss_season = _table_has_columns(db, "player_season_stats", ("season_id",))
            pss_season_clause = "AND season_id = ?" if has_pss_season else ""
            pss_params: List[Any] = [team_id] + cohort_pids + ([ACTIVE_SEASON_ID] if has_pss_season else [])
            pss_rows = db.execute(
                f"SELECT player_id, yellow_cards, red_cards FROM player_season_stats WHERE team_id = ? AND player_id IN ({pid_ph}) {pss_season_clause}",
                tuple(pss_params),
            ).fetchall()
            for r in pss_rows:
                pss_yc_map[r["player_id"]] = int(r["yellow_cards"]) if r["yellow_cards"] is not None else None
                pss_rc_map[r["player_id"]] = int(r["red_cards"]) if r["red_cards"] is not None else None
    else:
        cards_source = "unavailable_partial_coverage"

    # Query set-piece specialists (PEN, FK, COR) for the team in the selected cohort
    pen_query = f"""
        SELECT ps.player_id, COUNT(*) as cnt
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        WHERE (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?
          AND LOWER(COALESCE(ps.situation, '')) = 'penalty'
          AND m.match_id IN ({match_placeholders})
        GROUP BY ps.player_id
        ORDER BY cnt DESC
    """
    pen_rows = db.execute(pen_query, [team_id] + cohort_match_ids).fetchall()
    if not pen_rows and has_cohort_filter:
        pen_rows = db.execute("""
            SELECT ps.player_id, COUNT(*) as cnt
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            WHERE (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?
              AND LOWER(COALESCE(ps.situation, '')) = 'penalty'
              AND m.status = 'played'
              AND m.season_id = ?
            GROUP BY ps.player_id
            ORDER BY cnt DESC
        """, (team_id, ACTIVE_SEASON_ID)).fetchall()
    pen_takers = {r["player_id"] for r in pen_rows if r["cnt"] >= 1}

    fk_query = f"""
        SELECT ps.player_id, COUNT(*) as cnt
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        WHERE (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?
          AND LOWER(COALESCE(ps.situation, '')) = 'free-kick'
          AND m.match_id IN ({match_placeholders})
        GROUP BY ps.player_id
        ORDER BY cnt DESC
    """
    fk_rows = db.execute(fk_query, [team_id] + cohort_match_ids).fetchall()
    if not fk_rows and has_cohort_filter:
        fk_rows = db.execute("""
            SELECT ps.player_id, COUNT(*) as cnt
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            WHERE (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?
              AND LOWER(COALESCE(ps.situation, '')) = 'free-kick'
              AND m.status = 'played'
              AND m.season_id = ?
            GROUP BY ps.player_id
            ORDER BY cnt DESC
        """, (team_id, ACTIVE_SEASON_ID)).fetchall()
    fk_top = [r for r in fk_rows if r["cnt"] >= 2][:2]
    if not fk_top and fk_rows:
        fk_top = fk_rows[:1]
    fk_takers = {r["player_id"] for r in fk_top}

    cor_query = f"""
        SELECT pp.player_id, COUNT(*) as cnt
        FROM player_passes pp
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        WHERE pms.team_id = ?
          AND pp.match_id IN ({match_placeholders})
          AND pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)
        GROUP BY pp.player_id
        ORDER BY cnt DESC
    """
    cor_rows = db.execute(cor_query, [team_id] + cohort_match_ids).fetchall()
    if not cor_rows and has_cohort_filter:
        cor_rows = db.execute("""
            SELECT pp.player_id, COUNT(*) as cnt
            FROM player_passes pp
            JOIN matches m ON pp.match_id = m.match_id
            JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
            WHERE pms.team_id = ?
              AND pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0)
              AND m.status = 'played'
              AND m.season_id = ?
            GROUP BY pp.player_id
            ORDER BY cnt DESC
        """, (team_id, ACTIVE_SEASON_ID)).fetchall()
    cor_top = [r for r in cor_rows if r["cnt"] >= 3][:2]
    if not cor_top and cor_rows:
        cor_top = cor_rows[:1]
    cor_takers = {r["player_id"] for r in cor_top}

    # Query real average pass-start positions for players in the filtered cohort
    avg_pos_map: Dict[int, Tuple[float, float]] = {}
    if _table_has_columns(db, "player_passes", ("match_id", "player_id", "x_start", "y_start", "is_successful")):
        avg_pos_rows = db.execute(
            f"""
            SELECT
                pp.player_id,
                ROUND(AVG(pp.x_start), 1) AS avg_x,
                ROUND(AVG(pp.y_start), 1) AS avg_y
            FROM player_passes pp
            JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
            WHERE pms.team_id = ?
              AND pp.match_id IN ({match_placeholders})
              AND pp.is_successful = 1
              AND pp.x_start IS NOT NULL AND pp.y_start IS NOT NULL
              AND NOT (pp.x_start >= 95.0 AND (pp.y_start <= 5.0 OR pp.y_start >= 95.0))
            GROUP BY pp.player_id
            """,
            [team_id] + cohort_match_ids,
        ).fetchall()
        for r in avg_pos_rows:
            if r["avg_x"] is not None and r["avg_y"] is not None:
                avg_pos_map[r["player_id"]] = (float(r["avg_x"]), float(r["avg_y"]))

    # Query individual xG for team players in the selected cohort
    xg_query = f"""
        SELECT
            ps.player_id,
            ROUND(COALESCE(SUM(psx.calculated_xg), 0.0), 2) as xg
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = ?
          AND m.match_id IN ({match_placeholders})
        GROUP BY ps.player_id
    """
    xg_rows = db.execute(xg_query, [team_id] + cohort_match_ids).fetchall()
    xg_map = {r["player_id"]: float(r["xg"] or 0.0) for r in xg_rows}

    player_pos_mins = defaultdict(lambda: defaultdict(int))
    player_info: Dict[int, Dict[str, Any]] = {}
    for r in cands_rows:
        pid = r["player_id"]
        player_pos_mins[pid][r["position"]] += r["pos_minutes"]
        if pid not in player_info:
            real_pos = avg_pos_map.get(pid)
            player_info[pid] = {
                "player_id": pid,
                "name": r["name"],
                "shirt_number": r["shirt_number"],
                "position_group": r["position_group"],
                "date_of_birth": r["date_of_birth"],
                "avg_x": real_pos[0] if real_pos else None,
                "avg_y": real_pos[1] if real_pos else None,
            }

    # Evaluate candidate fitness for each target slot
    cands_by_slot: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in selected_slots:
        target_grp = SLOT_TARGET_GROUP.get(s, "")
        equivs = SLOT_EQUIVALENTS.get(s, [s])
        for pid, pdata in player_info.items():
            direct = player_pos_mins[pid].get(s, 0)
            equiv_mins = sum(player_pos_mins[pid].get(eq, 0) for eq in equivs if eq != s)
            sector_mins = direct + equiv_mins
            if sector_mins == 0:
                continue
            is_grp_match = (pdata["position_group"] == target_grp)
            # Prioritize total functional sector minutes; direct slot minutes provides secondary fine-tuning
            fit = (sector_mins * 1.0) + (direct * 0.1) + (50.0 if is_grp_match else 0.0)
            cands_by_slot[s].append({
                "player_id": pid,
                "slot": s,
                "name": pdata["name"],
                "shirt_number": pdata["shirt_number"],
                "position_group": pdata["position_group"] or target_grp,
                "date_of_birth": pdata["date_of_birth"],
                "slot_minutes": sector_mins,
                "avg_x": pdata["avg_x"],
                "avg_y": pdata["avg_y"],
                "fit": fit,
                "is_grp_match": is_grp_match,
            })
        cands_by_slot[s].sort(key=lambda x: x["fit"], reverse=True)

    # Prioritize slots with highest certainty / candidate fitness
    slot_priority = sorted(
        selected_slots,
        key=lambda s: cands_by_slot[s][0]["fit"] if cands_by_slot.get(s) else 0,
        reverse=True
    )

    picked_by_slot: Dict[str, Dict[str, Any]] = {}
    used_player_ids = set()

    for s in slot_priority:
        for cand in cands_by_slot.get(s, []):
            pid = cand["player_id"]
            if pid not in used_player_ids:
                picked_by_slot[s] = cand
                used_player_ids.add(pid)
                break

    # If any slot remains unassigned (e.g., highly rotated or unrepresented slot), fallback to highest available unassigned player
    if len(picked_by_slot) < len(selected_slots):
        unassigned_slots = [s for s in selected_slots if s not in picked_by_slot]
        remaining_pids = [r["player_id"] for r in overall_rows if r["player_id"] not in used_player_ids]
        if remaining_pids:
            rem_placeholders = ",".join("?" * len(remaining_pids))
            rem_query = f"""
                SELECT p.player_id, p.name, p.shirt_number, p.position_group, p.date_of_birth
                FROM players p
                WHERE p.player_id IN ({rem_placeholders})
                ORDER BY p.player_id
            """
            rem_rows = {r["player_id"]: dict(r) for r in db.execute(rem_query, remaining_pids).fetchall()}
            for slot_to_fill in unassigned_slots:
                best_pid = max(remaining_pids, key=lambda pid: (overall_map.get(pid, {}).get("total_minutes") or 0), default=None)
                if best_pid is not None and best_pid in rem_rows:
                    p_info = rem_rows[best_pid]
                    target_grp = SLOT_TARGET_GROUP.get(slot_to_fill, "Midfielder")
                    real_pos = avg_pos_map.get(best_pid)
                    picked_by_slot[slot_to_fill] = {
                        "player_id": best_pid,
                        "slot": slot_to_fill,
                        "name": p_info["name"],
                        "shirt_number": p_info["shirt_number"],
                        "position_group": p_info["position_group"] or target_grp,
                        "date_of_birth": p_info["date_of_birth"],
                        "slot_minutes": overall_map[best_pid].get("total_minutes") or 0,
                        "avg_x": real_pos[0] if real_pos else None,
                        "avg_y": real_pos[1] if real_pos else None,
                    }
                    used_player_ids.add(best_pid)
                    remaining_pids.remove(best_pid)

    current_year = 2026
    players_list = []

    for s in selected_slots:
        cand = picked_by_slot.get(s)
        if not cand:
            continue

        pid = cand["player_id"]
        stats = overall_map.get(pid, {})
        mins = int(stats.get("total_minutes") or cand.get("slot_minutes") or 0)
        apps = int(stats.get("apps") or 0)
        goals = int(stats.get("goals") or 0)
        assists = int(stats.get("assists") or 0)
        g_plus_a = goals + assists

        mins_share = round((float(mins) / max_team_minutes) * 100.0) if max_team_minutes > 0 else 0
        mins_share = min(mins_share, 100)

        mins_pct = round((float(mins) / max_team_minutes) * 100.0, 1) if max_team_minutes > 0 else 0.0
        mins_pct = min(mins_pct, 100.0)

        dob = cand.get("date_of_birth")
        age = None
        if dob:
            try:
                birth_year = int(dob.split("-")[0])
                age = current_year - birth_year
            except Exception:
                age = None

        pitch_coords = _get_pitch_coords(s, selected_slots)
        starts = int(stats.get("starts") or 0)
        player_xg = round(float(xg_map.get(pid, 0.0)), 2)
        total_shots = int(stats.get("total_shots") or 0)
        # Apply unified 90-minute floor for /90 rates when mins > 0 (ML-07 parity)
        denom_mins = max(float(mins), 90.0) if mins > 0 else 0.0
        shots_p90 = round((total_shots * 90.0) / denom_mins, 2) if mins > 0 else None

        is_gk = s in ("GK", "G") or (cand.get("position_group") == "Goalkeeper")

        # Direct SQL cohort fouls and saves (no proration)
        fouls_nn = int(stats.get("fouls_nn") or 0)
        saves_nn = int(stats.get("saves_nn") or 0)
        if not is_gk and fouls_nn > 0:
            player_fouls: Optional[int] = int(stats.get("total_fouls") or 0)
            fouls_p90: Optional[float] = round((player_fouls * 90.0) / denom_mins, 2) if mins > 0 else None
        else:
            player_fouls = None
            fouls_p90 = None

        if is_gk and saves_nn > 0:
            player_saves: Optional[int] = int(stats.get("total_saves") or 0)
            saves_p90: Optional[float] = round((player_saves * 90.0) / denom_mins, 2) if mins > 0 else None
        else:
            player_saves = None
            saves_p90 = None

        # Cards according to verified coverage (zero proration)
        if cards_source == "match_card_incidents":
            player_yellows: Optional[int] = mci_yc_map.get(pid, 0)
            player_reds: Optional[int] = mci_rc_map.get(pid, 0)
        elif cards_source == "player_season_stats":
            player_yellows = pss_yc_map.get(pid)
            player_reds = pss_rc_map.get(pid)
        else:
            player_yellows = None
            player_reds = None

        roles = []
        if pid in pen_takers:
            roles.append("PEN")
        if pid in fk_takers:
            roles.append("FK")
        if pid in cor_takers:
            roles.append("COR")

        players_list.append({
            "slot": s,
            "player_id": pid,
            "name": cand["name"],
            "shirt_number": cand.get("shirt_number"),
            "position_group": cand.get("position_group") or "Midfielder",
            "age": age,
            "appearances": apps,
            "apps": apps,
            "starts": starts,
            "minutes_played": mins,
            "minutes_pct": mins_pct,
            "minutes_share": mins_share,
            "goals": goals,
            "assists": assists,
            "xg": player_xg,
            "g_plus_a": g_plus_a,
            "goal_contributions": g_plus_a,
            "shots_p90": shots_p90,
            "total_shots": total_shots,
            "yellow_cards": player_yellows,
            "red_cards": player_reds,
            "fouls": player_fouls,
            "fouls_p90": fouls_p90,
            "set_piece_roles": roles,
            "saves": player_saves,
            "saves_p90": saves_p90,
            "pitch_x": pitch_coords[0],
            "pitch_y": pitch_coords[1],
            "avg_x": float(cand["avg_x"]) if cand.get("avg_x") is not None else None,
            "avg_y": float(cand["avg_y"]) if cand.get("avg_y") is not None else None,
        })

    # Sort players in tactical line order: GK -> Defense -> Midfield -> Attack
    players_list.sort(key=lambda p: SLOT_LINE_ORDER.get(p["slot"], 99))

    return {
        "team_id": team_id,
        "tournament": tournament,
        "venue": norm_venue,
        "context_filter": norm_cf,
        "formation": formation_label,
        "total_matches": total_matches,
        "max_minutes": max_team_minutes,
        "cards_source": cards_source,
        "cards_matches_covered": cards_matches_covered,
        "cards_coverage_pct": cards_coverage_pct,
        "players": players_list
    }


def get_team_goal_contributions(db: sqlite3.Connection, team_id: int, tournament: str = "all", limit: int = 8) -> Dict[str, Any]:
    """
    Returns the top goal and assist contributors for a team with actual (G+A) and real precalculated xG
    (player_shots_xg.calculated_xg) without 1:N fan-out and without un-audited xA proxies.
    """
    tourn_expr = _build_tournament_expr(db, match_alias="m")
    tourn_clause = ""
    tourn_params: List[Any] = []
    norm_tourn = tournament.strip().lower() if tournament else "all"
    if norm_tourn in ("apertura", "clausura"):
        target_tourn = "Apertura" if norm_tourn == "apertura" else "Clausura"
        tourn_clause = f"AND {tourn_expr} = ?"
        tourn_params = [target_tourn]

    # Separate CTEs prevent 1:N shot fan-out on player_match_stats sums, exclude own goals,
    # and enforce strict season_id = ACTIVE_SEASON_ID + status = 'played' (DB-03, ML-08).
    contrib_query = f"""
        WITH team_matches AS (
            SELECT m.match_id, m.home_team_id, m.away_team_id
            FROM matches m
            WHERE (m.home_team_id = ? OR m.away_team_id = ?)
              AND m.status = 'played'
              AND m.season_id = ?
              {tourn_clause}
        ),
        player_pms AS (
            SELECT
                pms.player_id,
                COALESCE(SUM(pms.minutes_played), 0) AS minutes_played,
                COUNT(DISTINCT CASE WHEN COALESCE(pms.minutes_played, 0) > 0 THEN pms.match_id END) AS matches_played,
                COALESCE(SUM(pms.goals), 0) AS goals,
                COALESCE(SUM(pms.assists), 0) AS assists
            FROM player_match_stats pms
            JOIN team_matches tm ON pms.match_id = tm.match_id
            WHERE pms.team_id = ?
            GROUP BY pms.player_id
        ),
        player_xg AS (
            SELECT
                ps.player_id,
                ROUND(COALESCE(SUM(psx.calculated_xg), 0.0), 2) AS expected_goals
            FROM player_shots ps
            JOIN team_matches tm ON ps.match_id = tm.match_id
            LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
            LEFT JOIN player_match_stats pms_s
              ON ps.match_id = pms_s.match_id AND ps.player_id = pms_s.player_id
            WHERE (CASE WHEN ps.is_home = 1 THEN tm.home_team_id ELSE tm.away_team_id END) = ?
              AND COALESCE(
                  (ps.is_home = 1 AND pms_s.team_id = tm.away_team_id)
                  OR (ps.is_home = 0 AND pms_s.team_id = tm.home_team_id),
                  0
              ) = 0
            GROUP BY ps.player_id
        )
        SELECT
            pm.player_id,
            p.name,
            p.shirt_number,
            p.position_group,
            pm.minutes_played,
            pm.matches_played,
            pm.goals,
            pm.assists,
            COALESCE(px.expected_goals, 0.0) AS expected_goals
        FROM player_pms pm
        JOIN players p ON pm.player_id = p.player_id
        LEFT JOIN player_xg px ON pm.player_id = px.player_id
        WHERE (pm.goals > 0 OR pm.assists > 0 OR COALESCE(px.expected_goals, 0.0) > 0.3)
        ORDER BY (pm.goals + pm.assists) DESC, COALESCE(px.expected_goals, 0.0) DESC, pm.minutes_played DESC
        LIMIT ?
    """
    c_params: List[Any] = [team_id, team_id, ACTIVE_SEASON_ID] + tourn_params + [team_id, team_id, limit]
    rows = db.execute(contrib_query, tuple(c_params)).fetchall()

    contributors = []
    for r in rows:
        g = int(r["goals"] or 0)
        a = int(r["assists"] or 0)
        xg = round(float(r["expected_goals"] or 0.0), 2)
        actual_total = g + a

        contributors.append({
            "player_id": r["player_id"],
            "name": r["name"],
            "shirt_number": r["shirt_number"],
            "position_group": r["position_group"] or "Forward",
            "minutes_played": int(r["minutes_played"] or 0),
            "matches_played": int(r["matches_played"] or 0),
            "goals": g,
            "assists": a,
            "actual_total": actual_total,
            "xg": xg,
            "xa": None,
            "expected_total": None,
        })

    # 2. Set piece metrics for context (propagating tournament filter)
    set_pieces = get_team_set_piece_metrics(db, team_id, tournament=tournament)

    # Determine peak interval from intervals distribution
    intervals = set_pieces.get("intervals", [])
    peak_interval = "N/D"
    peak_goals = 0
    for it in intervals:
        if it.get("goals", 0) > peak_goals:
            peak_goals = it["goals"]
            peak_interval = it["interval"]

    return {
        "team_id": team_id,
        "tournament": tournament,
        "contributors": contributors,
        "set_piece_summary": {
            "total_goals": set_pieces.get("total_goals", 0),
            "corner_goals": set_pieces.get("corner_goals", 0),
            "corner_goals_pct": set_pieces.get("corner_goals_pct"),
            "peak_interval": peak_interval,
            "peak_goals": peak_goals
        }
    }


