"""
scripts/backfill_positions_and_lineage.py
Backfill idempotente de was_substitute, position_source y replaced_player_id.
Preserva position_source = 'sub_incident' y reaplica la reparación de suplentes
desde match_substitution_incidents.
"""
import argparse
import sqlite3
import logging
from api.core.roles import refresh_player_role_groups

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("backfill")

REPAIR_SUB_INCIDENTS_SQL = """
UPDATE player_match_stats
SET position = pout.position,
    position_source = 'sub_incident',
    replaced_player_id = msi.player_out_id
FROM match_substitution_incidents msi
JOIN player_match_stats pout
  ON pout.match_id = msi.match_id
 AND pout.team_id = msi.team_id
 AND pout.player_id = msi.player_out_id
WHERE player_match_stats.was_substitute = 1
  AND player_match_stats.position_source = 'fallback'
  AND msi.match_id = player_match_stats.match_id
  AND msi.team_id = player_match_stats.team_id
  AND msi.player_in_id = player_match_stats.player_id
  AND pout.position IS NOT NULL
  AND pout.position NOT IN ('G', 'D', 'M', 'F', 'Unknown');
"""


def repair_sub_incidents(cur: sqlite3.Cursor, passes: int = 3) -> int:
    """Ejecuta pasadas sucesivas de herencia de posición para suplentes vía match_substitution_incidents."""
    total_repaired = 0
    for _ in range(passes):
        cur.execute(REPAIR_SUB_INCIDENTS_SQL)
        repaired = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        total_repaired += repaired
        if repaired == 0:
            break
    return total_repaired


def run_backfill(db_path: str, apply_changes: bool = False):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    logger.info(f"Conectando a {db_path} (Modo: {'APPLY' if apply_changes else 'DRY-RUN'})...")

    # 1. Reporte de línea base (Antes)
    baseline_query = """
        SELECT 
            COUNT(CASE WHEN was_substitute = 0 THEN 1 END) as was_sub_0,
            COUNT(CASE WHEN was_substitute = 1 THEN 1 END) as was_sub_1,
            COUNT(CASE WHEN was_substitute IS NULL THEN 1 END) as was_sub_null,
            COUNT(CASE WHEN position IN ('G', 'D', 'M', 'F') THEN 1 END) as generic_pos,
            COUNT(CASE WHEN position NOT IN ('G', 'D', 'M', 'F') AND position IS NOT NULL THEN 1 END) as tactical_pos,
            COUNT(CASE WHEN position_source = 'starting_xi' THEN 1 END) as src_starting_xi,
            COUNT(CASE WHEN position_source = 'sub_incident' THEN 1 END) as src_sub_incident,
            COUNT(CASE WHEN position_source = 'fallback' OR position_source IS NULL THEN 1 END) as src_fallback
        FROM player_match_stats
    """
    cur.execute(baseline_query)
    base = cur.fetchone()
    logger.info("=== REPORTE ANTES DEL BACKFILL ===")
    logger.info(f"was_substitute: 0={base[0]}, 1={base[1]}, NULL={base[2]}")
    logger.info(f"Posiciones: Genericas={base[3]}, Tacticas={base[4]}")
    logger.info(f"position_source: starting_xi={base[5]}, sub_incident={base[6]}, fallback={base[7]}")

    if not apply_changes:
        sim_query = """
        WITH ranked AS (
            SELECT 
                pms.id,
                ROW_NUMBER() OVER (
                    PARTITION BY pms.match_id, pms.team_id
                    ORDER BY 
                        CASE 
                            WHEN pms.position NOT IN ('G', 'D', 'M', 'F') AND pms.position IS NOT NULL THEN 0
                            ELSE 1
                        END ASC,
                        COALESCE(pms.minutes_played, 0) DESC,
                        (SELECT COUNT(*) FROM player_passes pp WHERE pp.match_id = pms.match_id AND pp.player_id = pms.player_id) DESC,
                        pms.player_id ASC
                ) as starter_rank,
                pms.position,
                pms.position_source
            FROM player_match_stats pms
        )
        SELECT 
            COUNT(CASE WHEN starter_rank <= 11 THEN 1 END) as proj_starters,
            COUNT(CASE WHEN starter_rank > 11 THEN 1 END) as proj_subs,
            COUNT(CASE WHEN starter_rank <= 11 AND position NOT IN ('G', 'D', 'M', 'F', 'Unknown') AND position IS NOT NULL THEN 1 END) as proj_src_starting_xi,
            COUNT(CASE WHEN starter_rank > 11 AND position_source = 'sub_incident' AND position NOT IN ('G', 'D', 'M', 'F', 'Unknown') AND position IS NOT NULL THEN 1 END) as proj_src_sub_incident,
            COUNT(CASE WHEN (starter_rank <= 11 AND (position IN ('G', 'D', 'M', 'F', 'Unknown') OR position IS NULL)) OR (starter_rank > 11 AND (position_source != 'sub_incident' OR position IN ('G', 'D', 'M', 'F', 'Unknown') OR position IS NULL)) THEN 1 END) as proj_src_fallback
        FROM ranked;
        """
        cur.execute(sim_query)
        sim = cur.fetchone()
        logger.info("=== PROYECCIÓN DRY-RUN ===")
        logger.info(f"was_substitute proyectado: 0={sim[0]}, 1={sim[1]}")
        logger.info(f"position_source proyectado: starting_xi={sim[2]}, sub_incident={sim[3]}, fallback={sim[4]}")
        logger.info("[DRY-RUN] No se realizaron modificaciones en la base de datos.")
        conn.close()
        return

    try:
        cur.execute("BEGIN TRANSACTION;")

        # 2. Actualización de titulares y suplentes preservando sub_incident
        update_sql = """
        WITH ranked AS (
            SELECT 
                pms.id,
                ROW_NUMBER() OVER (
                    PARTITION BY pms.match_id, pms.team_id
                    ORDER BY 
                        CASE 
                            WHEN pms.position NOT IN ('G', 'D', 'M', 'F') AND pms.position IS NOT NULL THEN 0
                            ELSE 1
                        END ASC,
                        COALESCE(pms.minutes_played, 0) DESC,
                        (SELECT COUNT(*) FROM player_passes pp WHERE pp.match_id = pms.match_id AND pp.player_id = pms.player_id) DESC,
                        pms.player_id ASC
                ) as starter_rank,
                pms.position
            FROM player_match_stats pms
        )
        UPDATE player_match_stats
        SET 
            was_substitute = CASE WHEN r.starter_rank <= 11 THEN 0 ELSE 1 END,
            position_source = CASE 
                WHEN r.starter_rank <= 11 AND r.position NOT IN ('G', 'D', 'M', 'F', 'Unknown') AND r.position IS NOT NULL THEN 'starting_xi'
                WHEN r.starter_rank > 11 AND player_match_stats.position_source = 'sub_incident' AND r.position NOT IN ('G', 'D', 'M', 'F', 'Unknown') AND r.position IS NOT NULL THEN 'sub_incident'
                ELSE 'fallback'
            END
        FROM ranked r
        WHERE player_match_stats.id = r.id;
        """
        cur.execute(update_sql)

        # 3. Reaplicar reparación determinista de suplentes desde match_substitution_incidents
        repaired_rows = repair_sub_incidents(cur, passes=3)
        logger.info(f"Suplentes reparados desde match_substitution_incidents: {repaired_rows}")

        # 4. Verificación de integridad de 11 titulares
        cur.execute("""
            SELECT count(*) FROM (
                SELECT match_id, team_id, count(*) as s_cnt
                FROM player_match_stats
                WHERE was_substitute = 0
                GROUP BY match_id, team_id
                HAVING s_cnt != 11
            )
        """)
        invalid_matches = cur.fetchone()[0]
        if invalid_matches > 0:
            raise ValueError(f"CRITERIO DE PARADA: Se encontraron {invalid_matches} partidos sin exactamente 11 titulares.")

        conn.commit()
        logger.info("Transacción confirmada exitosamente (COMMIT).")

        refreshed = refresh_player_role_groups(conn)
        logger.info(f"Tabla materializada player_role_groups refrescada ({refreshed} filas).")

        # 5. Reporte Después
        cur.execute(baseline_query)
        after = cur.fetchone()
        logger.info("=== REPORTE DESPUÉS DEL BACKFILL ===")
        logger.info(f"was_substitute: 0={after[0]}, 1={after[1]}, NULL={after[2]}")
        logger.info(f"Posiciones: Genericas={after[3]}, Tacticas={after[4]}")
        logger.info(f"position_source: starting_xi={after[5]}, sub_incident={after[6]}, fallback={after[7]}")

    except Exception as e:
        conn.rollback()
        logger.error(f"Error durante el backfill. Se aplicó ROLLBACK: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill de was_substitute y linaje táctico")
    parser.add_argument("--db", type=str, default="liga1.db", help="Ruta a la base de datos")
    parser.add_argument("--apply", action="store_true", help="Aplica los cambios a la BD")
    args = parser.parse_args()
    run_backfill(args.db, apply_changes=args.apply)
