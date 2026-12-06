import logging
import math
from datetime import datetime
from ..db import is_cached, log_scrape
from .. import config

logger = logging.getLogger(__name__)

def calculate_shot_features(x_raw: float, y_raw: float, is_home: bool):
    """
    Convierte las coordenadas 0-100 de Sofascore a metros reales (105x68m)
    y calcula la distancia y el ángulo hacia el arco.
    El arco objetivo en el shotmap de Sofascore SIEMPRE está en X=0.
    """
    # Ya no invertimos nada con is_home, Sofascore ya lo entrega normalizado.
    x_m = (x_raw / 100) * 105
    y_m = (y_raw / 100) * 68
    
    # La portería objetivo está en X=0, Y=34 (centro exacto)
    distance_m = math.sqrt((0 - x_m)**2 + (34 - y_m)**2)
    
    # Fórmula de ángulo hacia X=0
    try:
        angle_rad = math.atan2(7.32 * x_m, x_m**2 + (34 - y_m)**2 - (7.32/2)**2)
        if angle_rad < 0:
            angle_rad += math.pi
    except ZeroDivisionError:
        angle_rad = 0
        
    return distance_m, angle_rad

def scrape_and_store_shotmaps(conn, api_client, test_mode=True) -> int:
    """Fetch shotmaps for matches. If test_mode is True, only runs 1 match."""
    resource_type = "shotmap"
    
    # Cargar todos los IDs de jugadores válidos en memoria para máxima velocidad
    valid_players = {row['player_id'] for row in conn.execute("SELECT player_id FROM players").fetchall()}
    
    matches = conn.execute("SELECT match_id, season_id, status FROM matches").fetchall()
    
    # MODO PRUEBA: Si está activo, solo probamos con 1 partido para no bloquear la IP
    if test_mode:
        logger.info("⚠️ TEST MODE ACTIVO: Solo se procesará el primer partido para verificar cálculos.")
        matches = matches[:1]
        
    total_inserted = 0
    now = datetime.utcnow().isoformat()
    
    for row in matches:
        if row["status"] != "played":
            continue
        if row["season_id"] != config.SEASON_ID:
            continue
            
        match_id = row['match_id']
        resource_key = str(match_id)
        
        if not test_mode:
            shot_count = conn.execute("SELECT COUNT(*) FROM player_shots WHERE match_id = ?", (match_id,)).fetchone()[0]
            if shot_count > 0:
                logger.info(f"Shotmap for match {match_id} already exists in database, skipping API call")
                continue
            
        logger.info(f"Fetching shotmap for match {match_id}...")
        
        try:
            # Use _polite_get since get_match_shotmap isn't defined in SofaScoreAPIClient
            shotmap_response = api_client._polite_get(f"api/v1/event/{match_id}/shotmap")
            shotmap_data = shotmap_response.get('shotmap', [])
            
            if not shotmap_data:
                logger.info(f"No shotmap data found for match {match_id}.")
                log_scrape(conn, resource_type, resource_key, 'success')
                continue
                
            records = []
            for shot in shotmap_data:
                player = shot.get('player', {})
                player_id = player.get('id')
                
                # Ignorar si no hay jugador o no existe en nuestra base de datos
                if not player_id or player_id not in valid_players:
                    continue
                
                coords = shot.get("playerCoordinates") or {}
                x_raw = coords.get("x")
                y_raw = coords.get("y")
                is_home = shot.get("isHome", True)

                if x_raw is not None and y_raw is not None:
                    distance_m, angle_rad = calculate_shot_features(float(x_raw), float(y_raw), is_home)
                else:
                    distance_m, angle_rad = None, None
                
                goal_mouth_coords = shot.get('goalMouthCoordinates', {})
                goal_mouth_x = goal_mouth_coords.get('x') if goal_mouth_coords else None
                goal_mouth_y = goal_mouth_coords.get('y') if goal_mouth_coords else None
                goal_mouth_z = goal_mouth_coords.get('z') if goal_mouth_coords else None
                goal_mouth_location = shot.get('goalMouthLocation')
                
                records.append((
                    shot.get('id'),
                    player_id,
                    match_id,
                    config.SEASON_ID,
                    is_home,
                    shot.get('shotType'),
                    shot.get('situation'),
                    shot.get('bodyPart'),
                    x_raw,
                    y_raw,
                    distance_m,
                    angle_rad,
                    now,
                    goal_mouth_x,
                    goal_mouth_y,
                    goal_mouth_z,
                    goal_mouth_location
                ))
            
            if records:
                insert_query = '''
                    INSERT OR IGNORE INTO player_shots 
                    (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m, angle_rad, scraped_at, goal_mouth_x, goal_mouth_y, goal_mouth_z, goal_mouth_location)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                '''
                # Context manager para inserción segura
                with conn:
                    conn.executemany(insert_query, records)
                total_inserted += len(records)
                
            log_scrape(conn, resource_type, resource_key, 'success')
            
        except Exception as e:
            logger.error(f"Error scraping shotmap for match {match_id}: {e}")
            log_scrape(conn, resource_type, resource_key, 'failed', error_message=str(e))
            
    logger.info(f"Successfully stored {total_inserted} new shots.")

    # Automatically calculate and store xG for all pending shots
    calculate_and_store_pending_xg(conn)

    return total_inserted


PENALTY_XG = 0.79
MODEL_VERSION = "v1.1-pipeline"


def group_shot_situation(sit: str | None) -> str | None:
    """Normaliza la situación de tiro al vocabulario esperado por xg_model_pipeline.pkl.

    Conserva 'fast-break' como categoría propia (sin colapsarla en 'regular').
    """
    if sit is None:
        return None
    if sit == "throw-in-set-piece":
        return "set-piece"
    return sit


def calculate_and_store_pending_xg(
    conn,
    model_path: str = "xg_model_pipeline.pkl",
    force_all: bool = False,
) -> int:
    """
    Calculate and store expected goals (xG) for shots in player_shots belonging
    to played matches (`m.status = 'played'`).
    If force_all is True, recalculates all played shots in player_shots;
    otherwise only processes shots that lack an entry in player_shots_xg.
    Own goals receive 0.0 xG explicitly; non-own-goal penalties receive
    PENALTY_XG (0.79); non-penalty shots with missing geometry receive NULL;
    valid open-play/set-piece shots are scored with xg_model_pipeline.pkl
    rounded to 4 decimals.
    """
    base_select = """
        SELECT
            ps.shot_id,
            ps.distance_m,
            ps.angle_rad,
            ps.body_part,
            ps.situation,
            CASE
                WHEN (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                  OR (ps.is_home = 0 AND pms.team_id = m.home_team_id)
                THEN 1 ELSE 0
            END AS is_own_goal
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_match_stats pms
               ON ps.match_id = pms.match_id
              AND ps.player_id = pms.player_id
    """
    if force_all:
        query = base_select + " WHERE m.status = 'played';"
    else:
        query = (
            base_select
            + " LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id"
            + " WHERE m.status = 'played' AND psx.shot_id IS NULL;"
        )
    rows = conn.execute(query).fetchall()

    if not rows:
        logger.info("All played shots in player_shots already have calculated xG. No pending shots.")
        return 0

    import os
    import joblib
    import pandas as pd

    df = pd.DataFrame([dict(r) for r in rows])
    df["situation_grouped"] = df["situation"].apply(group_shot_situation)

    is_own_goal_mask = df["is_own_goal"].fillna(0).astype(int) == 1
    is_penalty_mask = (~is_own_goal_mask) & (
        df["situation"].fillna("").astype(str).str.lower() == "penalty"
    )
    valid_geom_mask = df["distance_m"].notna() & df["angle_rad"].notna()
    predict_mask = (~is_own_goal_mask) & (~is_penalty_mask) & valid_geom_mask

    calculated_xg = pd.Series([None] * len(df), index=df.index, dtype="object")
    calculated_xg.loc[is_own_goal_mask] = 0.0
    calculated_xg.loc[is_penalty_mask] = round(float(PENALTY_XG), 4)

    if predict_mask.any():
        if not os.path.exists(model_path):
            project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
            alt_model_path = os.path.join(project_root, "xg_model_pipeline.pkl")
            if os.path.exists(alt_model_path):
                model_path = alt_model_path
            else:
                logger.warning(
                    f"xG model file not found at '{model_path}' or '{alt_model_path}'. Skipping xG calculation."
                )
                return 0

        logger.info(f"Calculating xG for {len(rows)} shots using {model_path} (force_all={force_all})...")
        try:
            model = joblib.load(model_path)
            X_pred = df.loc[
                predict_mask,
                ["distance_m", "angle_rad", "body_part", "situation_grouped"],
            ]
            probs = model.predict_proba(X_pred)[:, 1]
            calculated_xg.loc[predict_mask] = [round(float(p), 4) for p in probs]
        except Exception as e:
            logger.error(f"Failed to calculate xG for shots: {e}")
            return 0
    else:
        logger.info(f"Calculating deterministic xG for {len(rows)} shots (no ML inference required).")

    now = datetime.utcnow().isoformat()
    records = [
        (
            int(shot_id),
            None if pd.isna(xg_val) else round(float(xg_val), 4),
            MODEL_VERSION,
            now,
        )
        for shot_id, xg_val in zip(df["shot_id"], calculated_xg)
    ]

    with conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at)
            VALUES (?, ?, ?, ?);
            """,
            records,
        )

    logger.info(f"Successfully calculated and stored xG for {len(records)} shots in player_shots_xg.")
    return len(records)