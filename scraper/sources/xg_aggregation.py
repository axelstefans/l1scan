import logging
import sqlite3
from scraper.sources.shotmap import MODEL_VERSION, PENALTY_XG, calculate_and_store_pending_xg
from scraper.sources.team_metrics import recompute_all_team_metrics
from scraper.sources.percentiles import compute_and_store_percentiles
from scraper.sources.role_percentiles import compute_and_store_role_percentiles

logger = logging.getLogger(__name__)


def backfill_xg(
    conn: sqlite3.Connection,
    force_all: bool = True,
    recompute_downstream: bool = True,
    model_path: str = "xg_model_pipeline.pkl",
) -> None:
    """
    Recalculates xG across player_shots_xg using xg_model_pipeline.pkl
    (with PENALTY_XG = 0.79 for penalties, 0.0 for own goals, and m.status = 'played')
    and synchronizes all derived tables with consistent 4-decimal precision:
      1. player_shots_xg (model_version = MODEL_VERSION)
      2. player_match_stats.expected_goals
      3. player_season_stats.expected_goals
      4. team_match_metrics (xg_for, xg_against, npxg_for, npxg_against; preserves xt_*)
      5. player_season_percentiles & player_season_role_percentiles (when recompute_downstream=True)
      6. xT model, aggregations, and percentiles (when recompute_downstream=True)
    """
    logger.info(
        "Starting unified xG backfill across database (model_version=%s, penalty_xg=%.2f)...",
        MODEL_VERSION,
        PENALTY_XG,
    )

    # 1. Recalculate shot-level xG in player_shots_xg (status='played', 0.0 own goals, 0.79 penalties)
    updated_shots = calculate_and_store_pending_xg(conn, model_path=model_path, force_all=force_all)
    logger.info(f"Shot-level xG synchronized ({updated_shots} shots processed).")

    cursor = conn.cursor()

    # 2. Synchronize player_match_stats.expected_goals from player_shots_xg (played only, no own goals)
    logger.info("Synchronizing player_match_stats.expected_goals from player_shots_xg...")
    cursor.execute("""
        UPDATE player_match_stats
        SET expected_goals = COALESCE(
            (
                SELECT ROUND(SUM(psx.calculated_xg), 4)
                FROM player_shots ps
                JOIN matches m ON ps.match_id = m.match_id
                JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
                WHERE ps.match_id = player_match_stats.match_id
                  AND ps.player_id = player_match_stats.player_id
                  AND m.status = 'played'
                  AND NOT (
                      (ps.is_home = 1 AND player_match_stats.team_id = m.away_team_id)
                      OR (ps.is_home = 0 AND player_match_stats.team_id = m.home_team_id)
                  )
            ),
            0.0
        )
        WHERE expected_goals IS NOT NULL
           OR EXISTS (
                SELECT 1
                FROM player_shots ps
                JOIN matches m ON ps.match_id = m.match_id
                WHERE ps.match_id = player_match_stats.match_id
                  AND ps.player_id = player_match_stats.player_id
                  AND m.status = 'played'
           );
    """)

    # 3. Synchronize player_season_stats.expected_goals for the active season (played only, no own goals)
    logger.info("Synchronizing player_season_stats.expected_goals for latest season...")
    cursor.execute("UPDATE player_season_stats SET expected_goals = 0.0")
    cursor.execute("""
        UPDATE player_season_stats
        SET expected_goals = COALESCE(
            (
                SELECT ROUND(SUM(psx.calculated_xg), 4)
                FROM player_shots ps
                JOIN matches m ON ps.match_id = m.match_id
                JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
                LEFT JOIN player_match_stats pms
                       ON ps.match_id = pms.match_id
                      AND ps.player_id = pms.player_id
                WHERE ps.player_id = player_season_stats.player_id
                  AND m.season_id = (SELECT MAX(season_id) FROM matches WHERE status = 'played')
                  AND m.status = 'played'
                  AND COALESCE(
                      (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                      OR (ps.is_home = 0 AND pms.team_id = m.home_team_id),
                      0
                  ) = 0
            ),
            0.0
        );
    """)
    conn.commit()

    # 4. Recompute team_match_metrics for the active season (preserving xt_* columns)
    logger.info("Recomputing team_match_metrics...")
    recompute_all_team_metrics(conn)

    if recompute_downstream:
        # 5. Recompute player percentiles (group and tactical role)
        logger.info("Recomputing player season percentiles and role percentiles...")
        compute_and_store_percentiles(conn)
        compute_and_store_role_percentiles(conn)

        # 6. Recompute Expected Threat (xT) model, aggregations, and percentiles
        from scraper.sources.xt_aggregation import compute_and_store_xt
        from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles

        logger.info("Recomputing Expected Threat (xT) model and percentiles...")
        compute_and_store_xt(conn)
        compute_and_store_xt_percentiles(conn)

    logger.info("Unified xG backfill complete.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    db_conn = sqlite3.connect("liga1.db")
    db_conn.row_factory = sqlite3.Row
    try:
        backfill_xg(db_conn, force_all=True)
    finally:
        db_conn.close()
