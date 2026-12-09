import sqlite3
from typing import Optional, List, Dict, Any
from scraper.sources.xt_model import MODEL_VERSION, SHRINKAGE_M, compute_p90, coord_to_cell, is_corner_g1
from ..core.roles import get_cohort_role_group
from ..core.tournaments import (
    HEATMAP_SOURCE_SOFASCORE,
    build_empty_tournament_season_stats,
    count_pos_group_cohort,
    is_single_tournament,
    resolve_latest_season_id,
    resolve_tournament_role_group,
    synthesize_tournament_heatmap,
)
from .similarity_repo import SIMILARITY_METRICS, get_similar_players

def get_player_profile(
    db: sqlite3.Connection,
    player_id: int,
    tournament: str = "all",
) -> Optional[Dict[str, Any]]:
    """Fetch base player profile including team and market value."""
    query = """
        SELECT
            p.player_id, p.name, p.date_of_birth, p.nationality,
            p.position, p.position_group, p.shirt_number, p.height, p.preferred_foot,
            prg.role_group,
            t.team_id, t.name as team_name, t.short_name as team_short_name, t.logo_url as team_logo_url, t.primary_color as team_primary_color,
            pmv.market_value_eur, pmv.market_value_str
        FROM players p
        LEFT JOIN player_role_groups prg ON p.player_id = prg.player_id
        LEFT JOIN teams t ON p.team_id = t.team_id
        LEFT JOIN player_market_values pmv ON p.player_id = pmv.player_id
        WHERE p.player_id = ?
    """
    row = db.execute(query, (player_id,)).fetchone()
    if not row:
        return None

    data = dict(row)

    single_t = is_single_tournament(tournament)
    season_id = resolve_latest_season_id(db) if single_t else None

    if single_t:
        role_group = resolve_tournament_role_group(
            db, player_id, season_id, tournament, data.get("role_group")
        )
        cohort_role_group = get_cohort_role_group(
            db, role_group, tournament=tournament, season_id=season_id
        )
    else:
        role_group = data.get("role_group")
        cohort_role_group = get_cohort_role_group(db, role_group, tournament=tournament)

    # Restructure into nested team object
    profile = {
        "player_id": data["player_id"],
        "name": data["name"],
        "date_of_birth": data["date_of_birth"],
        "nationality": data["nationality"],
        "position": data["position"],
        "position_group": data["position_group"],
        "role_group": role_group,
        "cohort_role_group": cohort_role_group,
        "shirt_number": data["shirt_number"],
        "height": data["height"],
        "preferred_foot": data["preferred_foot"],
        "market_value_eur": data["market_value_eur"],
        "market_value_str": data["market_value_str"]
    }

    if single_t and season_id is not None:
        t_team = db.execute(
            """
            SELECT t.team_id, t.name as team_name, t.short_name as team_short_name,
                   t.logo_url as team_logo_url, t.primary_color as team_primary_color
            FROM player_tournament_stats pts
            JOIN teams t ON t.team_id = pts.team_id
            WHERE pts.player_id = ? AND pts.season_id = ? AND pts.tournament = ?
            LIMIT 1
            """,
            (player_id, season_id, tournament),
        ).fetchone()
        if t_team:
            data.update(dict(t_team))

    if data["team_id"]:
        profile["team"] = {
            "team_id": data["team_id"],
            "name": data["team_name"],
            "short_name": data["team_short_name"],
            "logo_url": data["team_logo_url"],
            "primary_color": data["team_primary_color"]
        }

    return profile

def search_players(db: sqlite3.Connection, query: str) -> List[Dict[str, Any]]:
    """Search for players by name."""
    sql = """
        SELECT
            p.player_id, p.name, p.position_group,
            t.name as team_name, t.logo_url as team_logo_url
        FROM players p
        LEFT JOIN teams t ON p.team_id = t.team_id
        WHERE p.name LIKE ?
          AND p.team_id IN (
              SELECT home_team_id FROM matches WHERE season_id = (SELECT MAX(season_id) FROM matches)
              UNION
              SELECT away_team_id FROM matches WHERE season_id = (SELECT MAX(season_id) FROM matches)
          )
        ORDER BY p.name ASC
        LIMIT 20
    """
    rows = db.execute(sql, (f"%{query}%",)).fetchall()
    return [dict(row) for row in rows]

_XT_SELECT_COLS = """
    psx.xt_pass_pos, psx.xt_pass_net, psx.xt_pass_loss_origin,
    psx.xt_carry_pos, psx.xt_carry_net, psx.xt_total_pos, psx.xt_total_net,
    psx.xt_total_pos_p90, psx.xt_pass_pos_p90, psx.xt_carry_pos_p90, psx.xt_total_net_p90,
    psx.prog_xt_passes, psx.prog_xt_carries
"""

_PCT_COLS = (
    "goals_pct", "assists_pct", "key_passes_pct", "successful_dribbles_pct",
    "tackles_pct", "interceptions_pct", "rating_pct", "minutes_played_pct",
    "accurate_passes_percentage_pct", "ground_duels_won_percentage_pct",
    "saves_pct", "clean_sheets_pct", "expected_goals_pct",
    "accurate_final_third_passes_pct", "clearances_pct", "shots_on_target_pct",
    "aerial_duels_won_pct", "xt_total_pos_pct", "xt_pass_pos_pct", "xt_carry_pos_pct",
    "save_pct_pct", "goals_conceded_p90_pct", "high_claims_pct",
    "successful_runs_out_pct", "punches_pct", "accurate_long_balls_percentage_pct",
)


def get_player_season_stats(
    db: sqlite3.Connection,
    player_id: int,
    percentile_basis: str = "group",
    tournament: str = "all",
) -> Optional[Dict[str, Any]]:
    """
    Fetch aggregate season or tournament stats for a player with percentile rankings.
    - tournament="all": reads `player_season_*` (100% preserved default).
    - tournament in ('Apertura', 'Clausura'): reads `player_tournament_*` with strict NULL semantics.
    """
    profile = get_player_profile(db, player_id, tournament=tournament)
    if not profile:
        return None

    pos_group = profile.get("position_group")
    single_t = is_single_tournament(tournament)
    season_id = resolve_latest_season_id(db) if single_t else None
    cohort_role = get_cohort_role_group(
        db, profile.get("role_group"), tournament=tournament, season_id=season_id
    )

    if single_t:
        stats_tbl, xt_tbl = "player_tournament_stats", "player_tournament_xt"
        pct_tbl, rpct_tbl = "player_tournament_percentiles", "player_tournament_role_percentiles"
        xt_on = "ON pss.player_id = psx.player_id AND psx.season_id = pss.season_id AND psx.tournament = pss.tournament"
        rpct_on = "ON pss.player_id = psrp.player_id AND psrp.season_id = pss.season_id AND psrp.tournament = pss.tournament"
        pct_on = "ON pss.player_id = psp.player_id AND psp.season_id = pss.season_id AND psp.tournament = pss.tournament"
        where_sql, q_params = "WHERE pss.player_id = ? AND pss.season_id = ? AND pss.tournament = ?", (player_id, season_id, tournament)
    else:
        stats_tbl, xt_tbl = "player_season_stats", "player_season_xt"
        pct_tbl, rpct_tbl = "player_season_percentiles", "player_season_role_percentiles"
        xt_on = "ON pss.player_id = psx.player_id AND psx.season_id = (SELECT MAX(season_id) FROM matches)"
        rpct_on, pct_on = "ON pss.player_id = psrp.player_id", "ON pss.player_id = psp.player_id"
        where_sql, q_params = "WHERE pss.player_id = ?", (player_id,)

    if percentile_basis == "role":
        pct_select = ", ".join(f"COALESCE(psrp.{c}, psp.{c}) AS {c}" for c in _PCT_COLS)
        extra_select = "psrp.role_group AS psrp_role_group, psrp.cohort_size AS psrp_cohort_size,"
        rpct_join = f"LEFT JOIN {rpct_tbl} psrp {rpct_on}"
    else:
        pct_select = ", ".join(f"psp.{c}" for c in _PCT_COLS)
        extra_select, rpct_join = "", ""

    query = f"""
        SELECT pss.*, {extra_select} {_XT_SELECT_COLS}, {pct_select}
        FROM {stats_tbl} pss
        LEFT JOIN {xt_tbl} psx {xt_on}
        {rpct_join}
        LEFT JOIN {pct_tbl} psp {pct_on}
        {where_sql}
    """
    row = db.execute(query, q_params).fetchone() if (not single_t or season_id is not None) else None
    if not row:
        if single_t:
            c_size = count_pos_group_cohort(db, pos_group, True, season_id, tournament)
            return build_empty_tournament_season_stats(player_id, cohort_role, c_size)
        return None
    res = dict(row)

    # Determine cohort metadata
    if (
        percentile_basis == "role"
        and cohort_role
        and res.get("psrp_role_group")
        and res.get("psrp_cohort_size") is not None
    ):
        used_cohort = cohort_role
        cohort_size = res.get("psrp_cohort_size")
    else:
        used_cohort = pos_group
        cohort_size = count_pos_group_cohort(db, pos_group, single_t, season_id, tournament)

    # Fetch low confidence metrics for the cohort used
    low_conf_metrics = []
    if used_cohort:
        q_rows = db.execute(
            "SELECT metric FROM role_metric_quality WHERE role_group = ? AND low_confidence = 1 ORDER BY metric",
            (used_cohort,)
        ).fetchall()
        low_conf_metrics = [r[0] for r in q_rows]

    res["cohort_role_group"] = cohort_role
    res["cohort_size"] = cohort_size
    res["low_confidence_metrics"] = low_conf_metrics

    # Populate goal_conversion_percentage strictly preserving NULL when no valid shots
    total_shots_val = res.get("total_shots")
    raw_conv = res.get("goal_conversion_percentage")
    goals_val = res.get("goals")
    if total_shots_val is not None and total_shots_val > 0:
        if raw_conv is not None:
            res["goal_conversion_percentage"] = round(float(raw_conv), 2)
        elif goals_val is not None:
            res["goal_conversion_percentage"] = round((float(goals_val) / float(total_shots_val)) * 100.0, 2)
        else:
            res["goal_conversion_percentage"] = None
    else:
        res["goal_conversion_percentage"] = None

    # Derived Goalkeeper rate metrics for UI
    if pos_group == "Goalkeeper":
        gc_in = res.get("goals_conceded_inside_box")
        gc_out = res.get("goals_conceded_outside_box")
        saves_val = res.get("saves")
        mins_val = res.get("minutes_played")
        apps_val = res.get("appearances")
        cs_val = res.get("clean_sheets")

        if gc_in is not None and gc_out is not None:
            gc_total = gc_in + gc_out
            if saves_val is not None and (saves_val + gc_total) > 0:
                res["save_pct"] = round((saves_val / (saves_val + gc_total)) * 100.0, 2)
            else:
                res["save_pct"] = None
            if mins_val is not None and mins_val > 0:
                mins_denom = max(float(mins_val), 90.0)
                res["goals_conceded_p90"] = round((gc_total / mins_denom) * 90.0, 2)
            else:
                res["goals_conceded_p90"] = None
        else:
            res["save_pct"] = None
            res["goals_conceded_p90"] = None

        if cs_val is not None and apps_val and apps_val > 0:
            res["clean_sheets_rate"] = round((cs_val / float(apps_val)) * 100.0, 2)
        else:
            res["clean_sheets_rate"] = None
    else:
        res["save_pct"] = None
        res["goals_conceded_p90"] = None
        res["clean_sheets_rate"] = None

    # Remove temporary helper columns
    res.pop("psrp_role_group", None)
    res.pop("psrp_cohort_size", None)

    return res

def get_player_match_stats(
    db: sqlite3.Connection,
    player_id: int,
    tournament: str = "all",
    season_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Fetch match-by-match stats for a player, scoped to a single season and optional tournament."""
    effective_season_id = season_id if season_id is not None else resolve_latest_season_id(db)
    if effective_season_id is None:
        return []
    single_t = is_single_tournament(tournament)
    t_filter = (
        " AND pms.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    query = f"""
        SELECT
            pms.match_id,
            m.match_date,
            m.round,
            CASE WHEN strftime('%m', m.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END as tournament_name,
            pms.minutes_played,
            pms.position,
            pms.position_source,
            pms.sofascore_rating,
            pms.goals,
            pms.assists,
            pms.shots_on_target,
            pms.key_passes,
            pms.accurate_passes_pct,
            -- Scores needed to compute result
            m.home_score,
            m.away_score,
            -- Determine if player's team was home (1=home, 0=away)
            CASE WHEN m.home_team_id = pms.team_id THEN 1 ELSE 0 END as is_home,
            -- Opponent name: whoever is NOT the player's team
            CASE WHEN m.home_team_id = pms.team_id THEN away_t.name     ELSE home_t.name     END as opponent_name,
            -- Opponent logo: same logic
            CASE WHEN m.home_team_id = pms.team_id THEN away_t.logo_url ELSE home_t.logo_url END as opponent_logo_url
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        JOIN teams home_t ON m.home_team_id = home_t.team_id
        JOIN teams away_t ON m.away_team_id = away_t.team_id
        WHERE pms.player_id = ? AND m.season_id = ?{t_filter}
        ORDER BY m.match_date DESC
    """
    params = (
        (player_id, effective_season_id, effective_season_id, tournament)
        if single_t
        else (player_id, effective_season_id)
    )
    rows = db.execute(query, params).fetchall()

    results = []
    for row in rows:
        d = dict(row)
        is_home = bool(d['is_home'])
        d['is_home'] = is_home

        # Compute W/D/L result from match scores
        home_score = d.pop('home_score', None)
        away_score = d.pop('away_score', None)

        if home_score is not None and away_score is not None:
            if is_home:
                player_goals = home_score
                opponent_goals = away_score
            else:
                player_goals = away_score
                opponent_goals = home_score

            if player_goals > opponent_goals:
                d['result'] = 'W'
            elif player_goals == opponent_goals:
                d['result'] = 'D'
            else:
                d['result'] = 'L'

            # Also store the score string for display e.g. "2-1"
            if is_home:
                d['score'] = f"{home_score}-{away_score}"
            else:
                d['score'] = f"{away_score}-{home_score}"
        else:
            d['result'] = None
            d['score'] = None

        results.append(d)

    return results

def get_player_shotmap(
    db: sqlite3.Connection,
    player_id: int,
    season_id: Optional[int] = None,
    tournament: str = "all",
) -> List[Dict[str, Any]]:
    """Fetch non-penalty shots for a player reading precalculated xG from player_shots_xg."""
    if season_id is None:
        row = db.execute("SELECT MAX(season_id) as max_season FROM player_shots WHERE player_id = ?", (player_id,)).fetchone()
        if row and row['max_season']:
            season_id = row['max_season']

    query = """
        SELECT
            ps.shot_id, ps.match_id, ps.season_id, ps.shot_type, ps.situation, ps.body_part,
            ps.distance_m, ps.angle_rad, ps.coord_x as x, ps.coord_y as y,
            ps.goal_mouth_x, ps.goal_mouth_y, ps.goal_mouth_z, ps.goal_mouth_location,
            psx.calculated_xg
        FROM player_shots ps
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE ps.player_id = ?
          AND LOWER(COALESCE(ps.situation, '')) != 'penalty'
          AND NOT EXISTS (
              SELECT 1 FROM matches m
              JOIN player_match_stats pms ON pms.match_id = m.match_id AND pms.player_id = ps.player_id
              WHERE m.match_id = ps.match_id
                AND ((ps.is_home = 1 AND pms.team_id = m.away_team_id)
                  OR (ps.is_home = 0 AND pms.team_id = m.home_team_id))
          )
    """
    params: List[Any] = [player_id]

    if season_id is not None:
        query += " AND ps.season_id = ?"
        params.append(season_id)
    if is_single_tournament(tournament):
        t_season_id = season_id if season_id is not None else resolve_latest_season_id(db)
        if t_season_id is None:
            return []
        query += " AND ps.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        params.extend([t_season_id, tournament])

    query += " ORDER BY ps.shot_id DESC"

    rows = db.execute(query, tuple(params)).fetchall()
    if not rows:
        return []

    results: List[Dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        raw_xg = d.get("calculated_xg")
        d["calculated_xg"] = round(float(raw_xg), 3) if raw_xg is not None else None
        results.append(d)
    return results

def get_player_passes(
    db: sqlite3.Connection,
    player_id: int,
    match_id: Optional[int] = None,
    tournament: str = "all",
) -> List[Dict[str, Any]]:
    """Fetch passes for a specific player (with optional Migration 032 qualifiers)."""
    season_id = None
    if match_id is None:
        row = db.execute(
            "SELECT MAX(m.season_id) as max_season FROM matches m "
            "JOIN player_passes pp ON m.match_id = pp.match_id WHERE pp.player_id = ?",
            (player_id,),
        ).fetchone()
        if row and row["max_season"]:
            season_id = row["max_season"]

    existing_cols = {r[1] for r in db.execute("PRAGMA table_info(player_passes)").fetchall()}
    qual_select = ", ".join(
        f"pp.{c}" if c in existing_cols else f"NULL AS {c}"
        for c in ("event_action_type", "is_key_pass", "is_assist", "is_long_ball")
    )
    query = (
        "SELECT pp.id, pp.match_id, pp.player_id, pp.x_start, pp.y_start, pp.x_end, pp.y_end, "
        f"pp.is_successful, pp.created_at, {qual_select} FROM player_passes pp"
    )
    if season_id is not None:
        query += " JOIN matches m ON pp.match_id = m.match_id"
    query += " WHERE pp.player_id = ?"
    params: List[Any] = [player_id]
    if match_id is not None:
        query += " AND pp.match_id = ?"
        params.append(match_id)
    if season_id is not None:
        query += " AND m.season_id = ?"
        params.append(season_id)
    if is_single_tournament(tournament):
        t_season_id = season_id
        if t_season_id is None and match_id is not None:
            m_row = db.execute("SELECT season_id FROM matches WHERE match_id = ?", (match_id,)).fetchone()
            t_season_id = (
                int(m_row["season_id"])
                if (m_row and m_row["season_id"] is not None)
                else resolve_latest_season_id(db)
            )
        elif t_season_id is None:
            t_season_id = resolve_latest_season_id(db)
        if t_season_id is None:
            return []
        query += " AND pp.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        params.extend([t_season_id, tournament])
    query += " ORDER BY pp.id ASC"

    rows = db.execute(query, tuple(params)).fetchall()
    results = []
    for row in rows:
        d = dict(row)
        d["is_successful"] = bool(d["is_successful"])
        for col in ("is_key_pass", "is_assist", "is_long_ball"):
            d[col] = None if d.get(col) is None else bool(d[col])
        results.append(d)
    return results

def get_player_defending_stats(
    db: sqlite3.Connection,
    player_id: int,
    season_id: Optional[int] = None,
    tournament: str = "all",
) -> Dict[str, Any]:
    """Fetch defensive actions and dribbles for a specific player."""
    
    if season_id is None:
        row = db.execute("""
            SELECT MAX(m.season_id) as max_season
            FROM matches m
            WHERE m.match_id IN (
                SELECT match_id FROM player_defensive_actions WHERE player_id = ?
                UNION
                SELECT match_id FROM player_dribbles WHERE player_id = ?
            )
        """, (player_id, player_id)).fetchone()
        
        if row and row['max_season']:
            season_id = row['max_season']
        else:
            season_id = resolve_latest_season_id(db)

    if season_id is None:
        return {"defensive_actions": [], "dribbles": [], "ball_carries": []}

    single_t = is_single_tournament(tournament)
    t_clause = (
        " AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    q_params = (player_id, season_id, season_id, tournament) if single_t else (player_id, season_id)

    def_query = f"""
        SELECT a.id, a.match_id, a.player_id, a.x, a.y, a.action_type, a.end_x, a.end_y, a.is_home, a.created_at
        FROM player_defensive_actions a
        JOIN matches m ON a.match_id = m.match_id
        WHERE a.player_id = ? AND m.season_id = ?{t_clause}
    """
    def_rows = db.execute(def_query, q_params).fetchall()
    
    defensive_actions = []
    for row in def_rows:
        d = dict(row)
        d['is_home'] = bool(d['is_home']) if d['is_home'] is not None else None
        defensive_actions.append(d)
    
    dribbles_query = f"""
        SELECT d.id, d.match_id, d.player_id, d.x, d.y, d.is_successful, d.created_at
        FROM player_dribbles d
        JOIN matches m ON d.match_id = m.match_id
        WHERE d.player_id = ? AND m.season_id = ?{t_clause}
    """
    dribbles_rows = db.execute(dribbles_query, q_params).fetchall()
    
    dribbles = []
    for row in dribbles_rows:
        d = dict(row)
        d['is_successful'] = bool(d['is_successful'])
        dribbles.append(d)
        
    bc_query = f"""
        SELECT bc.id, bc.match_id, bc.player_id, bc.x_start, bc.y_start, bc.x_end, bc.y_end, bc.is_home, bc.created_at
        FROM player_ball_carries bc
        JOIN matches m ON bc.match_id = m.match_id
        WHERE bc.player_id = ? AND m.season_id = ?{t_clause}
    """
    bc_rows = db.execute(bc_query, q_params).fetchall()
    
    ball_carries = []
    for row in bc_rows:
        bc = dict(row)
        bc['is_home'] = bool(bc['is_home'])
        ball_carries.append(bc)
        
    return {
        "defensive_actions": defensive_actions,
        "dribbles": dribbles,
        "ball_carries": ball_carries
    }

def get_player_heatmap(
    db: sqlite3.Connection,
    player_id: int,
    tournament: str = "all",
) -> List[Dict[str, Any]]:
    if is_single_tournament(tournament):
        return synthesize_tournament_heatmap(db, player_id, None, tournament)

    import json
    row = db.execute(
        "SELECT heatmap_json FROM player_heatmaps WHERE player_id = ? ORDER BY season_id DESC LIMIT 1",
        (player_id,)
    ).fetchone()

    if not row or not row['heatmap_json']:
        return []

    try:
        raw_points = json.loads(row['heatmap_json'])
    except Exception:
        return []

    if not isinstance(raw_points, list):
        return []

    return [
        {
            "x": int(round(float(pt["x"]))),
            "y": int(round(float(pt["y"]))),
            "count": int(pt["count"]),
            "source": HEATMAP_SOURCE_SOFASCORE,
        }
        for pt in raw_points
        if isinstance(pt, dict) and "x" in pt and "y" in pt and "count" in pt
    ]

def get_player_xt_zones(
    db: sqlite3.Connection,
    player_id: int,
    match_id: Optional[int] = None,
    tournament: str = "all",
) -> Optional[Dict[str, Any]]:
    """
    Fetch precalculated Markovian xT grid and aggregate origin-cell xT breakdown
    for a player (full season or scoped to a single match_id).
    """
    exists_row = db.execute(
        """
        SELECT 1 FROM players WHERE player_id = ?
        UNION ALL
        SELECT 1 FROM player_season_xt WHERE player_id = ?
        LIMIT 1
        """,
        (player_id, player_id),
    ).fetchone()
    if not exists_row:
        return None

    season_row = db.execute(
        "SELECT MAX(season_id) AS max_season FROM xt_grid_cells WHERE model_version = ?",
        (MODEL_VERSION,),
    ).fetchone()
    if not season_row or season_row["max_season"] is None:
        return None
    season_id = int(season_row["max_season"])

    grid_rows = db.execute(
        """
        SELECT col_idx, row_idx, x_min, x_max, y_min, y_max, xt_value, total_actions, shots_count
        FROM xt_grid_cells
        WHERE season_id = ? AND model_version = ?
        ORDER BY col_idx ASC, row_idx ASC
        """,
        (season_id, MODEL_VERSION),
    ).fetchall()
    if not grid_rows:
        return None

    grid_xt: Dict[tuple, float] = {}
    cells_map: Dict[tuple, Dict[str, Any]] = {}
    for r in grid_rows:
        key = (int(r["col_idx"]), int(r["row_idx"]))
        xt_val = float(r["xt_value"])
        grid_xt[key] = xt_val
        cells_map[key] = {
            "col_idx": key[0],
            "row_idx": key[1],
            "x_min": float(r["x_min"]),
            "x_max": float(r["x_max"]),
            "y_min": float(r["y_min"]),
            "y_max": float(r["y_max"]),
            "grid_xt_value": xt_val,
            "xt_pass_pos": 0.0,
            "xt_carry_pos": 0.0,
            "xt_total_pos": 0.0,
            "xt_total_pos_p90": None,
            "xt_total_net": 0.0,
            "actions_count": 0,
            "total_actions": int(r["total_actions"] or 0),
            "shots_count": int(r["shots_count"] or 0),
        }

    scope_sql = "m.season_id = ? AND m.status = 'played'"
    scope_params: List[Any] = [player_id, season_id]
    if match_id is not None:
        scope_sql += " AND m.match_id = ?"
        scope_params.append(match_id)
    if is_single_tournament(tournament):
        scope_sql += " AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        scope_params.extend([season_id, tournament])

    mins_row = db.execute(
        f"""
        SELECT COALESCE(SUM(pms.minutes_played), 0) AS mins
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.player_id = ?
          AND {scope_sql}
          AND COALESCE(pms.minutes_played, 0) > 0
          AND EXISTS (SELECT 1 FROM player_passes sp WHERE sp.match_id = m.match_id)
        """,
        tuple(scope_params),
    ).fetchone()
    minutes_played = int(mins_row["mins"] or 0) if mins_row else 0

    pass_rows = db.execute(
        f"""
        SELECT pp.x_start, pp.y_start, pp.x_end, pp.y_end, pp.is_successful
        FROM player_passes pp
        JOIN matches m ON pp.match_id = m.match_id
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        WHERE pp.player_id = ?
          AND {scope_sql}
          AND COALESCE(pms.minutes_played, 0) > 0
          AND pp.x_start IS NOT NULL AND pp.y_start IS NOT NULL
        """,
        tuple(scope_params),
    ).fetchall()

    carry_rows = db.execute(
        f"""
        SELECT DISTINCT pbc.match_id, pbc.player_id, pbc.x_start, pbc.y_start, pbc.x_end, pbc.y_end
        FROM player_ball_carries pbc
        JOIN matches m ON pbc.match_id = m.match_id
        JOIN player_match_stats pms ON pbc.match_id = pms.match_id AND pbc.player_id = pms.player_id
        WHERE pbc.player_id = ?
          AND {scope_sql}
          AND COALESCE(pms.minutes_played, 0) > 0
          AND EXISTS (SELECT 1 FROM player_passes sp WHERE sp.match_id = m.match_id)
          AND pbc.x_start IS NOT NULL AND pbc.y_start IS NOT NULL
          AND pbc.x_end IS NOT NULL AND pbc.y_end IS NOT NULL
        """,
        tuple(scope_params),
    ).fetchall()

    xt_pass_pos = xt_pass_net = xt_pass_loss_origin = 0.0
    xt_carry_pos = xt_carry_net = 0.0
    prog_xt_passes = prog_xt_carries = 0

    for pr in pass_rows:
        xs, ys = float(pr["x_start"]), float(pr["y_start"])
        if is_corner_g1(xs, ys):
            continue
        origin = coord_to_cell(xs, ys)
        xt_start = grid_xt[origin]
        if pr["is_successful"] and pr["x_end"] is not None and pr["y_end"] is not None:
            dest = coord_to_cell(float(pr["x_end"]), float(pr["y_end"]))
            delta = grid_xt[dest] - xt_start
            pos_delta = max(0.0, delta)
            xt_pass_pos += pos_delta
            xt_pass_net += delta
            if delta > 0.0:
                prog_xt_passes += 1
            cell = cells_map[origin]
            cell["xt_pass_pos"] += pos_delta
            cell["xt_total_pos"] += pos_delta
            cell["xt_total_net"] += delta
            cell["actions_count"] += 1
        elif not pr["is_successful"]:
            xt_pass_loss_origin += xt_start

    for cr in carry_rows:
        xs, ys = float(cr["x_start"]), float(cr["y_start"])
        if is_corner_g1(xs, ys):
            continue
        origin = coord_to_cell(xs, ys)
        dest = coord_to_cell(float(cr["x_end"]), float(cr["y_end"]))
        delta = grid_xt[dest] - grid_xt[origin]
        pos_delta = max(0.0, delta)
        xt_carry_pos += pos_delta
        xt_carry_net += delta
        if delta > 0.0:
            prog_xt_carries += 1
        cell = cells_map[origin]
        cell["xt_carry_pos"] += pos_delta
        cell["xt_total_pos"] += pos_delta
        cell["xt_total_net"] += delta
        cell["actions_count"] += 1

    xt_total_pos = xt_pass_pos + xt_carry_pos
    xt_total_net = xt_pass_net + xt_carry_net
    for cell in cells_map.values():
        cell["xt_total_pos_p90"] = compute_p90(cell["xt_total_pos"], minutes_played) if minutes_played > 0 else None

    return {
        "player_id": player_id,
        "season_id": season_id,
        "model_version": MODEL_VERSION,
        "shrinkage_m": float(SHRINKAGE_M),
        "minutes_played": minutes_played,
        "xt_total_pos": xt_total_pos,
        "xt_pass_pos": xt_pass_pos,
        "xt_carry_pos": xt_carry_pos,
        "xt_total_net": xt_total_net,
        "xt_total_pos_p90": compute_p90(xt_total_pos, minutes_played),
        "xt_pass_pos_p90": compute_p90(xt_pass_pos, minutes_played),
        "xt_carry_pos_p90": compute_p90(xt_carry_pos, minutes_played),
        "xt_total_net_p90": compute_p90(xt_total_net, minutes_played),
        "xt_pass_loss_origin": xt_pass_loss_origin,
        "prog_xt_passes": prog_xt_passes,
        "prog_xt_carries": prog_xt_carries,
        "cells": [cells_map[k] for k in sorted(cells_map.keys())],
    }
