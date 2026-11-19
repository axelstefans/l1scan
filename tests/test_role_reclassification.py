import os
import sqlite3
import sys
import pytest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from api.core.roles import init_roles_schema
from scraper.db import get_connection, run_migrations
from scraper.sources.percentiles import compute_and_store_percentiles
from scraper.sources.role_percentiles import (
    EXPECTED_ROLE_QUALITY_METRICS,
    compute_and_store_role_percentiles,
    compute_low_confidence_flag,
)
from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles
from scripts.backfill_positions_and_lineage import repair_sub_incidents

MIGRATIONS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "migrations")
)


@pytest.fixture
def migrated_db(tmp_path):
    """Creates a clean temporary SQLite database with migrations 001..026 applied."""
    db_file = tmp_path / "test_roles_026.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) VALUES (1, 'Club Test', 'CLT', 'PE', '2026-01-01')"
    )
    conn.execute(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES
            (1001, 1, 1, '2026-03-01', 1, 1, 0, 'played', 88529, '2026-03-01'),
            (1002, 1, 1, '2026-03-08', 2, 2, 1, 'played', 88529, '2026-03-08')
        """
    )
    conn.commit()
    yield conn
    conn.close()


def _seed_player(conn: sqlite3.Connection, player_id: int, position_group: str, pos_default: str = "M"):
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at)
        VALUES (?, 1, ?, ?, ?, '2026-01-01')
        """,
        (player_id, f"Player {player_id}", pos_default, position_group),
    )


def _seed_match_stat(
    conn: sqlite3.Connection,
    player_id: int,
    match_id: int,
    minutes_played: int,
    position: str,
    was_substitute: int = 0,
    position_source: str = "starting_xi",
):
    conn.execute(
        """
        INSERT INTO player_match_stats (
            player_id, match_id, team_id, minutes_played, was_substitute,
            position, position_source, scraped_at
        ) VALUES (?, ?, 1, ?, ?, ?, ?, '2026-03-01')
        """,
        (player_id, match_id, minutes_played, was_substitute, position, position_source),
    )


def _seed_passes(conn: sqlite3.Connection, player_id: int, y_values: list[float], match_id: int = 1001):
    for y_val in y_values:
        conn.execute(
            """
            INSERT INTO player_passes (
                match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at
            ) VALUES (?, ?, 50.0, ?, 60.0, ?, 1, '2026-03-01')
            """,
            (match_id, player_id, float(y_val), float(y_val)),
        )


def test_1_migration_026_applies_cleanly(migrated_db):
    """1. La migración 026 aplica limpiamente (schema_version = 26)."""
    row = migrated_db.execute("SELECT MAX(version) AS max_v FROM schema_version").fetchone()
    assert row is not None
    assert row["max_v"] == 26


def test_2_position_role_map_uniqueness_and_no_double_counting(migrated_db):
    """2. position_role_map tiene un role_group por code (PK code) y códigos sin mapeo no duplican minutos."""
    cols = [r["name"] for r in migrated_db.execute("PRAGMA table_info(position_role_map)").fetchall()]
    assert cols == ["code", "role_group"]

    dup_codes = migrated_db.execute(
        "SELECT code, COUNT(*) c FROM position_role_map GROUP BY code HAVING c > 1"
    ).fetchall()
    assert len(dup_codes) == 0

    wide_am = migrated_db.execute(
        "SELECT COUNT(*) c FROM position_role_map WHERE role_group = 'Wide/AM'"
    ).fetchone()["c"]
    assert wide_am == 0

    # Verificar que LW y ST (antes duplicados por Forward/Midfielder) no duplican minutos
    _seed_player(migrated_db, 101, "Forward", "F")
    _seed_match_stat(migrated_db, 101, 1001, 200, "ST", 0, "starting_xi")
    _seed_match_stat(migrated_db, 101, 1002, 90, "F", 1, "fallback")
    migrated_db.commit()

    prg = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 101"
    ).fetchone()
    assert prg["role_group"] == "Striker"
    assert prg["classified_minutes"] == 200


def test_3_sub_incident_inheritance_direct_chained_and_idempotency(migrated_db):
    """3. Reparación: directa, en cadena de 2 niveles y cadena desde titular genérico (no se repara). 2a corrida = 0."""
    # Cadena 2 niveles desde titular específico: Starter 201 (CAM) -> Sub 202 (M, fallback) -> Sub 203 (F, fallback)
    _seed_player(migrated_db, 201, "Midfielder")
    _seed_player(migrated_db, 202, "Midfielder")
    _seed_player(migrated_db, 203, "Forward")
    _seed_match_stat(migrated_db, 201, 1001, 60, "CAM", 0, "starting_xi")
    _seed_match_stat(migrated_db, 202, 1001, 15, "M", 1, "fallback")
    _seed_match_stat(migrated_db, 203, 1001, 15, "F", 1, "fallback")

    migrated_db.execute(
        """
        INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_out_id, minute)
        VALUES (1001, 1, 202, 201, 60), (1001, 1, 203, 202, 75)
        """
    )

    # Cadena desde titular genérico: Starter 204 (F, fallback) -> Sub 205 (F, fallback) -> Sub 206 (M, fallback)
    _seed_player(migrated_db, 204, "Forward")
    _seed_player(migrated_db, 205, "Forward")
    _seed_player(migrated_db, 206, "Midfielder")
    _seed_match_stat(migrated_db, 204, 1001, 60, "F", 0, "fallback")
    _seed_match_stat(migrated_db, 205, 1001, 15, "F", 1, "fallback")
    _seed_match_stat(migrated_db, 206, 1001, 15, "M", 1, "fallback")
    migrated_db.execute(
        """
        INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_out_id, minute)
        VALUES (1001, 1, 205, 204, 60), (1001, 1, 206, 205, 75)
        """
    )
    migrated_db.commit()

    cur = migrated_db.cursor()
    repaired_first = repair_sub_incidents(cur, passes=3)
    migrated_db.commit()
    assert repaired_first == 2

    r202 = migrated_db.execute(
        "SELECT position, position_source, replaced_player_id FROM player_match_stats WHERE player_id = 202"
    ).fetchone()
    r203 = migrated_db.execute(
        "SELECT position, position_source, replaced_player_id FROM player_match_stats WHERE player_id = 203"
    ).fetchone()
    assert (r202["position"], r202["position_source"], r202["replaced_player_id"]) == ("CAM", "sub_incident", 201)
    assert (r203["position"], r203["position_source"], r203["replaced_player_id"]) == ("CAM", "sub_incident", 202)

    # Los que partieron de titular genérico siguen en fallback
    for pid_gen, orig_pos in [(205, "F"), (206, "M")]:
        row_g = migrated_db.execute(
            "SELECT position, position_source, replaced_player_id FROM player_match_stats WHERE player_id = ?",
            (pid_gen,),
        ).fetchone()
        assert (row_g["position"], row_g["position_source"], row_g["replaced_player_id"]) == (orig_pos, "fallback", None)

    # Segunda ejecución actualiza 0 filas
    repaired_second = repair_sub_incidents(cur, passes=3)
    assert repaired_second == 0


def test_4_unlock_position_group(migrated_db):
    """4. Desbloqueo: Midfielder con 500 min de RB recibe Full Back; Defender con minutos de RM se evalúa sin candado."""
    _seed_player(migrated_db, 301, "Midfielder", "M")
    _seed_match_stat(migrated_db, 301, 1001, 500, "RB", 0, "starting_xi")

    # Defender con 250 min de RM y 100 min de RB
    _seed_player(migrated_db, 302, "Defender", "D")
    _seed_match_stat(migrated_db, 302, 1001, 250, "RM", 0, "starting_xi")
    _seed_match_stat(migrated_db, 302, 1002, 100, "RB", 0, "starting_xi")
    migrated_db.commit()

    r301 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 301"
    ).fetchone()
    assert r301["role_group"] == "Full Back"
    assert r301["classified_minutes"] == 500

    r302 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 302"
    ).fetchone()
    assert r302["classified_minutes"] == 350
    assert r302["role_group"] is not None


def test_5_r1_50_spatial_disambiguation_for_lam_ram(migrated_db):
    """5. R1_50: LAM con pf=65% -> Winger; LAM con pf=35% y ay=20 -> Attacking Mid; <15 eventos -> Winger."""
    # Jugador 401: LAM 200 min, 20 eventos con 13 en banda (pf = 13/20 = 65%) -> Winger
    _seed_player(migrated_db, 401, "Midfielder")
    _seed_match_stat(migrated_db, 401, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 401, [10.0] * 13 + [50.0] * 7)

    # Jugador 402: LAM 200 min, 20 eventos con 7 en banda (pf = 35%, y=18 -> |y-50|=32) y 13 en y=39.23 (|y-50|=10.77) -> ay = 20.0 -> Attacking Mid
    _seed_player(migrated_db, 402, "Midfielder")
    _seed_match_stat(migrated_db, 402, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 402, [18.0] * 7 + [38.0] * 13)  # pf=0.35, ay=(7*32 + 13*12)/20 = 19.0 < 27.5

    # Jugador 403: LAM 200 min, solo 10 eventos (< 15) todos centrales (y=50) -> Winger por muestra < 15
    _seed_player(migrated_db, 403, "Midfielder")
    _seed_match_stat(migrated_db, 403, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 403, [50.0] * 10)
    migrated_db.commit()

    r401 = migrated_db.execute("SELECT role_group FROM player_role_groups WHERE player_id = 401").fetchone()
    r402 = migrated_db.execute("SELECT role_group FROM player_role_groups WHERE player_id = 402").fetchone()
    r403 = migrated_db.execute("SELECT role_group FROM player_role_groups WHERE player_id = 403").fetchone()

    assert r401["role_group"] == "Winger"
    assert r402["role_group"] == "Attacking Mid"
    assert r403["role_group"] == "Winger"


def test_6_threshold_180_classified_minutes_without_level_2(migrated_db):
    """6. Umbral de 180 min: 179 min clasificados dan NULL (aun con >=450 min totales) y 180 dan rol."""
    _seed_player(migrated_db, 501, "Forward")
    _seed_match_stat(migrated_db, 501, 1001, 179, "ST", 0, "starting_xi")
    _seed_match_stat(migrated_db, 501, 1002, 350, "F", 0, "fallback")

    _seed_player(migrated_db, 502, "Forward")
    _seed_match_stat(migrated_db, 502, 1001, 180, "ST", 0, "starting_xi")
    _seed_match_stat(migrated_db, 502, 1002, 350, "F", 0, "fallback")
    migrated_db.commit()

    r501 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 501"
    ).fetchone()
    r502 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 502"
    ).fetchone()

    assert r501["classified_minutes"] == 179
    assert r501["role_group"] is None
    assert r502["classified_minutes"] == 180
    assert r502["role_group"] == "Striker"


def test_7_equivalence_between_migration_026_and_init_roles_schema(migrated_db):
    """7. Equivalencia: tras la migración y tras init_roles_schema, player_role_groups devuelve resultados idénticos."""
    _seed_player(migrated_db, 601, "Midfielder")
    _seed_match_stat(migrated_db, 601, 1001, 300, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 601, [50.0] * 20)

    _seed_player(migrated_db, 602, "Midfielder")
    _seed_match_stat(migrated_db, 602, 1001, 300, "RB", 0, "starting_xi")
    migrated_db.commit()

    before_map = [
        dict(r) for r in migrated_db.execute("SELECT * FROM position_role_map ORDER BY code").fetchall()
    ]
    before_view = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]

    init_roles_schema(migrated_db)

    after_map = [
        dict(r) for r in migrated_db.execute("SELECT * FROM position_role_map ORDER BY code").fetchall()
    ]
    after_view = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]

    assert before_map == after_map
    assert before_view == after_view


def test_8_role_metric_quality_20_metrics_order_independence_and_boundary_24_25(migrated_db):
    """8. Calidad: 20 métricas por rol activo, orden independiente, sin Wide/AM, y borde c_size = 24 vs 25."""
    assert EXPECTED_ROLE_QUALITY_METRICS == 20
    assert compute_low_confidence_flag(0.0, 24) == 1
    assert compute_low_confidence_flag(0.0, 25) == 0

    # Insertar fila obsoleta 'Wide/AM' para verificar que se limpia
    migrated_db.execute(
        """
        INSERT INTO role_metric_quality (role_group, metric, cohort_size, zero_share, tie_share, low_confidence)
        VALUES ('Wide/AM', 'goals', 50, 0.1, 0.1, 0)
        """
    )

    def _seed_full_player(pid: int, pos_group: str, pos_code: str, mins: int = 900):
        _seed_player(migrated_db, pid, pos_group)
        _seed_match_stat(migrated_db, pid, 1001, mins, pos_code, 0, "starting_xi")
        migrated_db.execute(
            """
            INSERT INTO player_season_stats (
                player_id, appearances, started, minutes_played, rating,
                goals, assists, key_passes, successful_dribbles, tackles, interceptions,
                saves, clean_sheets, expected_goals, accurate_final_third_passes,
                clearances, shots_on_target, aerial_duels_won,
                accurate_passes_percentage, ground_duels_won_percentage, scraped_at
            ) VALUES (?, 10, 10, ?, 7.0, 2, 1, 5, 4, 8, 6, 0, 0, 1.5, 20, 10, 4, 5, 80.0, 55.0, '2026-03-01')
            """,
            (pid, mins),
        )
        migrated_db.execute(
            """
            INSERT INTO player_season_xt (
                player_id, season_id, team_id, minutes_played,
                xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
                xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
                xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
                prog_xt_passes, prog_xt_carries, model_version, calculated_at
            ) VALUES (?, 88529, 1, ?, 0.5, 0.4, 0.1, 0.3, 0.2, 0.8, 0.6, 0.08, 0.05, 0.03, 0.06, 3, 2, 'v1.0-xt', '2026-03-01')
            """,
            (pid, mins),
        )

    # Caso borde c_size = 24 en 'Centre Back' (Defender)
    for i in range(1, 25):
        _seed_full_player(700 + i, "Defender", "CB")
    migrated_db.commit()

    compute_and_store_role_percentiles(migrated_db)
    compute_and_store_xt_percentiles(migrated_db)

    # Con 24 jugadores, 'Centre Back' (< 25) no es rol táctico activo; el grupo fallback 'Defender' tiene c_size=24 -> low_confidence=1
    cb_cnt_24 = migrated_db.execute(
        "SELECT COUNT(*) c FROM role_metric_quality WHERE role_group = 'Centre Back'"
    ).fetchone()["c"]
    assert cb_cnt_24 == 0

    def_lc_24 = migrated_db.execute(
        "SELECT low_confidence FROM role_metric_quality WHERE role_group = 'Defender' AND metric = 'xt_total_pos'"
    ).fetchone()["low_confidence"]
    assert def_lc_24 == 1

    # Agregar el jugador #25 en 'Centre Back' -> c_size = 25 (activo y low_confidence = 0 en métricas con zero_share < 0.30)
    _seed_full_player(725, "Defender", "CB")
    migrated_db.commit()

    # Orden 1: role_percentiles -> xt_percentiles
    compute_and_store_role_percentiles(migrated_db)
    compute_and_store_xt_percentiles(migrated_db)

    cb_rows_order1 = migrated_db.execute(
        "SELECT metric, cohort_size, low_confidence FROM role_metric_quality WHERE role_group = 'Centre Back' ORDER BY metric"
    ).fetchall()
    assert len(cb_rows_order1) == EXPECTED_ROLE_QUALITY_METRICS
    xt_row = [r for r in cb_rows_order1 if r["metric"] == "xt_total_pos"][0]
    assert xt_row["cohort_size"] == 25
    assert xt_row["low_confidence"] == 0

    # Orden 2 (inverso): xt_percentiles -> role_percentiles (no debe perder las 3 filas xT)
    compute_and_store_xt_percentiles(migrated_db)
    compute_and_store_role_percentiles(migrated_db)

    cb_rows_order2 = migrated_db.execute(
        "SELECT metric, cohort_size, low_confidence FROM role_metric_quality WHERE role_group = 'Centre Back' ORDER BY metric"
    ).fetchall()
    assert len(cb_rows_order2) == EXPECTED_ROLE_QUALITY_METRICS
    assert [dict(r) for r in cb_rows_order1] == [dict(r) for r in cb_rows_order2]

    # Verificar que no queda 'Wide/AM'
    obsolete = migrated_db.execute(
        "SELECT COUNT(*) c FROM role_metric_quality WHERE role_group = 'Wide/AM'"
    ).fetchone()["c"]
    assert obsolete == 0
