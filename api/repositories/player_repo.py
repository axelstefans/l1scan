import sqlite3
from typing import Optional, List, Dict, Any
from datetime import datetime, date
import numpy as np
import pandas as pd
import joblib
from scraper.sources.xt_model import MODEL_VERSION, compute_p90, coord_to_cell, is_corner_g1
from ..core.roles import get_cohort_role_group

# Cargar el modelo xG globalmente al iniciar el repositorio
try:
    xg_model = joblib.load('xg_model_pipeline.pkl')
    print("Modelo xG cargado correctamente en el repositorio.")
except Exception as e:
    print(f"Advertencia: No se pudo cargar el modelo xG. Error: {e}")
    xg_model = None

def get_player_profile(db: sqlite3.Connection, player_id: int) -> Optional[Dict[str, Any]]:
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

    role_group = data.get("role_group")
    cohort_role_group = get_cohort_role_group(db, role_group)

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

def get_player_season_stats(
    db: sqlite3.Connection,
    player_id: int,
    percentile_basis: str = "group"
) -> Optional[Dict[str, Any]]:
    """
    Fetch aggregate season stats for a player with percentile rankings.
    - percentile_basis="group": percentiles evaluated against position_group (from player_season_percentiles).
    - percentile_basis="role": percentiles evaluated against tactical role_group (from player_season_role_percentiles).
    """
    profile = get_player_profile(db, player_id)
    if not profile:
        return None

    pos_group = profile.get("position_group")
    cohort_role = profile.get("cohort_role_group")

    if percentile_basis == "role":
        query = """
            SELECT 
                pss.*,
                psrp.role_group as psrp_role_group,
                psrp.cohort_size as psrp_cohort_size,
                psx.xt_pass_pos, psx.xt_pass_net, psx.xt_pass_loss_origin,
                psx.xt_carry_pos, psx.xt_carry_net, psx.xt_total_pos, psx.xt_total_net,
                psx.xt_total_pos_p90, psx.xt_pass_pos_p90, psx.xt_carry_pos_p90, psx.xt_total_net_p90,
                psx.prog_xt_passes, psx.prog_xt_carries,
                COALESCE(psrp.goals_pct, psp.goals_pct) as goals_pct,
                COALESCE(psrp.assists_pct, psp.assists_pct) as assists_pct,
                COALESCE(psrp.key_passes_pct, psp.key_passes_pct) as key_passes_pct,
                COALESCE(psrp.successful_dribbles_pct, psp.successful_dribbles_pct) as successful_dribbles_pct,
                COALESCE(psrp.tackles_pct, psp.tackles_pct) as tackles_pct,
                COALESCE(psrp.interceptions_pct, psp.interceptions_pct) as interceptions_pct,
                COALESCE(psrp.rating_pct, psp.rating_pct) as rating_pct,
                COALESCE(psrp.minutes_played_pct, psp.minutes_played_pct) as minutes_played_pct,
                COALESCE(psrp.accurate_passes_percentage_pct, psp.accurate_passes_percentage_pct) as accurate_passes_percentage_pct,
                COALESCE(psrp.ground_duels_won_percentage_pct, psp.ground_duels_won_percentage_pct) as ground_duels_won_percentage_pct,
                COALESCE(psrp.saves_pct, psp.saves_pct) as saves_pct,
                COALESCE(psrp.clean_sheets_pct, psp.clean_sheets_pct) as clean_sheets_pct,
                COALESCE(psrp.expected_goals_pct, psp.expected_goals_pct) as expected_goals_pct,
                COALESCE(psrp.accurate_final_third_passes_pct, psp.accurate_final_third_passes_pct) as accurate_final_third_passes_pct,
                COALESCE(psrp.clearances_pct, psp.clearances_pct) as clearances_pct,
                COALESCE(psrp.shots_on_target_pct, psp.shots_on_target_pct) as shots_on_target_pct,
                COALESCE(psrp.aerial_duels_won_pct, psp.aerial_duels_won_pct) as aerial_duels_won_pct,
                COALESCE(psrp.xt_total_pos_pct, psp.xt_total_pos_pct) as xt_total_pos_pct,
                COALESCE(psrp.xt_pass_pos_pct, psp.xt_pass_pos_pct) as xt_pass_pos_pct,
                COALESCE(psrp.xt_carry_pos_pct, psp.xt_carry_pos_pct) as xt_carry_pos_pct
            FROM player_season_stats pss
            LEFT JOIN player_season_xt psx
                   ON pss.player_id = psx.player_id
                  AND psx.season_id = (SELECT MAX(season_id) FROM matches)
            LEFT JOIN player_season_role_percentiles psrp ON pss.player_id = psrp.player_id
            LEFT JOIN player_season_percentiles psp ON pss.player_id = psp.player_id
            WHERE pss.player_id = ?
        """
    else:
        query = """
            SELECT 
                pss.*,
                psx.xt_pass_pos, psx.xt_pass_net, psx.xt_pass_loss_origin,
                psx.xt_carry_pos, psx.xt_carry_net, psx.xt_total_pos, psx.xt_total_net,
                psx.xt_total_pos_p90, psx.xt_pass_pos_p90, psx.xt_carry_pos_p90, psx.xt_total_net_p90,
                psx.prog_xt_passes, psx.prog_xt_carries,
                psp.goals_pct, psp.assists_pct, psp.key_passes_pct, psp.successful_dribbles_pct,
                psp.tackles_pct, psp.interceptions_pct, psp.rating_pct, psp.minutes_played_pct,
                psp.accurate_passes_percentage_pct, psp.ground_duels_won_percentage_pct,
                psp.saves_pct, psp.clean_sheets_pct,
                psp.expected_goals_pct, psp.accurate_final_third_passes_pct, psp.clearances_pct,
                psp.shots_on_target_pct, psp.aerial_duels_won_pct,
                psp.xt_total_pos_pct, psp.xt_pass_pos_pct, psp.xt_carry_pos_pct
            FROM player_season_stats pss
            LEFT JOIN player_season_xt psx
                   ON pss.player_id = psx.player_id
                  AND psx.season_id = (SELECT MAX(season_id) FROM matches)
            LEFT JOIN player_season_percentiles psp ON pss.player_id = psp.player_id
            WHERE pss.player_id = ?
        """
    row = db.execute(query, (player_id,)).fetchone()
    if not row:
        return None
    res = dict(row)

    # Determine cohort metadata
    if percentile_basis == "role":
        if cohort_role and res.get("psrp_role_group"):
            used_cohort = cohort_role
            cohort_size = res.get("psrp_cohort_size")
        else:
            used_cohort = pos_group
            cohort_size = res.get("psrp_cohort_size")
    else:
        used_cohort = pos_group
        count_q = db.execute(
            "SELECT COUNT(*) FROM player_season_stats pss JOIN players p ON pss.player_id = p.player_id WHERE p.position_group = ? AND pss.minutes_played >= 450",
            (pos_group,)
        ).fetchone()
        cohort_size = count_q[0] if count_q else None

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

    # Remove temporary helper columns
    res.pop("psrp_role_group", None)
    res.pop("psrp_cohort_size", None)

    return res

def get_player_match_stats(db: sqlite3.Connection, player_id: int) -> List[Dict[str, Any]]:
    """Fetch match-by-match stats for a player, including match details, opponent and W/D/L result."""
    query = """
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
        WHERE pms.player_id = ?
        ORDER BY m.match_date DESC
    """

    rows = db.execute(query, (player_id,)).fetchall()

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

def get_player_shotmap(db: sqlite3.Connection, player_id: int, season_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Fetch all shots for a player reading precalculated xG from player_shots_xg (with pipeline fallback)."""
    
    if season_id is None:
        # Default to the player's most recent season in the shots table
        row = db.execute("SELECT MAX(season_id) as max_season FROM player_shots WHERE player_id = ?", (player_id,)).fetchone()
        if row and row['max_season']:
            season_id = row['max_season']

    # 1. Obtenemos los tiros con su xG unificado desde player_shots_xg (excluyendo penales en el mapa de juego abierto)
    query = """
        SELECT
            ps.shot_id,
            ps.match_id,
            ps.season_id,
            ps.shot_type,
            ps.situation,
            ps.body_part,
            ps.distance_m,
            ps.angle_rad,
            ps.coord_x as x,
            ps.coord_y as y,
            ps.goal_mouth_x,
            ps.goal_mouth_y,
            ps.goal_mouth_z,
            ps.goal_mouth_location,
            psx.calculated_xg
        FROM player_shots ps
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        WHERE ps.player_id = ? AND ps.situation != 'penalty'
    """
    params = [player_id]

    if season_id:
        query += " AND ps.season_id = ?"
        params.append(season_id)

    query += " ORDER BY ps.shot_id DESC"

    rows = db.execute(query, tuple(params)).fetchall()
    
    if not rows:
        return []
        
    df = pd.DataFrame([dict(row) for row in rows])
    
    # 2. Fallback al pipeline únicamente si algún tiro aún no tuviera registro en player_shots_xg
    missing_mask = df['calculated_xg'].isna()
    if missing_mask.any():
        if xg_model is not None:
            def group_situation(sit):
                if sit == 'fast-break': return 'regular'
                elif sit == 'throw-in-set-piece': return 'set-piece'
                return sit
            
            df_missing = df.loc[missing_mask].copy()
            df_missing['situation_grouped'] = df_missing['situation'].apply(group_situation)
            non_pen = df_missing['situation'] != 'penalty'
            if non_pen.any():
                X_pred = df_missing.loc[non_pen, ['distance_m', 'angle_rad', 'body_part', 'situation_grouped']]
                df.loc[missing_mask & (df['situation'] != 'penalty'), 'calculated_xg'] = (
                    xg_model.predict_proba(X_pred)[:, 1].round(3)
                )
            df.loc[missing_mask & (df['situation'] == 'penalty'), 'calculated_xg'] = 0.79
        else:
            df.loc[missing_mask, 'calculated_xg'] = 0.0

    df['calculated_xg'] = df['calculated_xg'].astype(float).round(3)
    return df.to_dict(orient='records')

def get_player_passes(db: sqlite3.Connection, player_id: int, match_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Fetch passes for a specific player."""
    season_id = None
    if match_id is None:
        # Default to the player's most recent season in the passes table
        row = db.execute(
            "SELECT MAX(m.season_id) as max_season "
            "FROM matches m "
            "JOIN player_passes pp ON m.match_id = pp.match_id "
            "WHERE pp.player_id = ?", 
            (player_id,)
        ).fetchone()
        if row and row['max_season']:
            season_id = row['max_season']

    query = """
        SELECT 
            pp.id, pp.match_id, pp.player_id, pp.x_start, pp.y_start, pp.x_end, pp.y_end, pp.is_successful, pp.created_at
        FROM player_passes pp
    """
    if season_id is not None:
        query += " JOIN matches m ON pp.match_id = m.match_id"

    query += " WHERE pp.player_id = ?"
    params = [player_id]

    if match_id is not None:
        query += " AND pp.match_id = ?"
        params.append(match_id)

    if season_id is not None:
        query += " AND m.season_id = ?"
        params.append(season_id)

    query += " ORDER BY pp.id ASC"

    rows = db.execute(query, tuple(params)).fetchall()
    
    # Convert bool mapping
    results = []
    for row in rows:
        d = dict(row)
        d['is_successful'] = bool(d['is_successful'])
        results.append(d)
        
    return results

def get_player_defending_stats(db: sqlite3.Connection, player_id: int, season_id: Optional[int] = None) -> Dict[str, Any]:
    """Fetch defensive actions and dribbles for a specific player."""
    
    if season_id is None:
        # Default to the player's most recent season with defending data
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
            season_id = db.execute("SELECT MAX(season_id) FROM matches").fetchone()[0]
        
    # 1. Fetch defensive actions
    def_query = """
        SELECT a.id, a.match_id, a.player_id, a.x, a.y, a.action_type, a.end_x, a.end_y, a.is_home, a.created_at
        FROM player_defensive_actions a
        JOIN matches m ON a.match_id = m.match_id
        WHERE a.player_id = ? AND m.season_id = ?
    """
    def_rows = db.execute(def_query, (player_id, season_id)).fetchall()
    
    defensive_actions = []
    for row in def_rows:
        d = dict(row)
        d['is_home'] = bool(d['is_home']) if d['is_home'] is not None else None
        defensive_actions.append(d)
    
    # 2. Fetch dribbles
    dribbles_query = """
        SELECT d.id, d.match_id, d.player_id, d.x, d.y, d.is_successful, d.created_at
        FROM player_dribbles d
        JOIN matches m ON d.match_id = m.match_id
        WHERE d.player_id = ? AND m.season_id = ?
    """
    dribbles_rows = db.execute(dribbles_query, (player_id, season_id)).fetchall()
    
    dribbles = []
    for row in dribbles_rows:
        d = dict(row)
        d['is_successful'] = bool(d['is_successful'])
        dribbles.append(d)
        
    # 3. Fetch ball carries
    bc_query = """
        SELECT bc.id, bc.match_id, bc.player_id, bc.x_start, bc.y_start, bc.x_end, bc.y_end, bc.is_home, bc.created_at
        FROM player_ball_carries bc
        JOIN matches m ON bc.match_id = m.match_id
        WHERE bc.player_id = ? AND m.season_id = ?
    """
    bc_rows = db.execute(bc_query, (player_id, season_id)).fetchall()
    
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

def get_player_heatmap(db: sqlite3.Connection, player_id: int) -> List[Dict[str, Any]]:
    import json
    row = db.execute(
        "SELECT heatmap_json FROM player_heatmaps WHERE player_id = ? ORDER BY season_id DESC LIMIT 1",
        (player_id,)
    ).fetchone()
    
    if not row or not row['heatmap_json']:
        return []
        
    try:
        return json.loads(row['heatmap_json'])
    except:
        return []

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


def get_player_xt_zones(
    db: sqlite3.Connection,
    player_id: int,
    match_id: Optional[int] = None,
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
        SELECT col_idx, row_idx, x_min, x_max, y_min, y_max, xt_value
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
            "xt_total_net": 0.0,
            "actions_count": 0,
        }

    scope_sql = "m.season_id = ? AND m.status = 'played'"
    scope_params: List[Any] = [player_id, season_id]
    if match_id is not None:
        scope_sql += " AND m.match_id = ?"
        scope_params.append(match_id)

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

    return {
        "player_id": player_id,
        "season_id": season_id,
        "model_version": MODEL_VERSION,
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
