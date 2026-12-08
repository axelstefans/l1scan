import os
import sqlite3
import sys
import pytest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from api.core.roles import init_roles_schema, refresh_player_role_groups
from scraper.db import get_connection, run_migrations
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
    """Creates a clean temporary SQLite database with migrations 001..027 applied."""
    db_file = tmp_path / "test_roles_027.db"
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


def test_1_migrations_026_and_027_apply_cleanly(migrated_db):
    """1. Las migraciones 026 y 027 aplican limpiamente (schema_version = 27)."""
    row = migrated_db.execute("SELECT MAX(version) AS max_v FROM schema_version").fetchone()
    v26 = migrated_db.execute("SELECT version FROM schema_version WHERE version = 26").fetchone()
    v27 = migrated_db.execute("SELECT version FROM schema_version WHERE version = 27").fetchone()
    assert row is not None
    assert row["max_v"] >= 27
    assert v26 is not None and v27 is not None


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
    refresh_player_role_groups(migrated_db)

    prg = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 101"
    ).fetchone()
    assert prg["role_group"] == "Striker"
    assert prg["classified_minutes"] == 200


def test_3_sub_incident_inheritance_direct_chained_and_idempotency(migrated_db):
    """3. Reparación: directa, en cadena de 2 niveles y cadena desde titular genérico (no se repara). 2a corrida = 0."""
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

    for pid_gen, orig_pos in [(205, "F"), (206, "M")]:
        row_g = migrated_db.execute(
            "SELECT position, position_source, replaced_player_id FROM player_match_stats WHERE player_id = ?",
            (pid_gen,),
        ).fetchone()
        assert (row_g["position"], row_g["position_source"], row_g["replaced_player_id"]) == (orig_pos, "fallback", None)

    repaired_second = repair_sub_incidents(cur, passes=3)
    assert repaired_second == 0


def test_4_unlock_position_group(migrated_db):
    """4. Desbloqueo: Midfielder con 500 min de RB recibe Full Back; Defender con minutos de RM se evalúa sin candado."""
    _seed_player(migrated_db, 301, "Midfielder", "M")
    _seed_match_stat(migrated_db, 301, 1001, 500, "RB", 0, "starting_xi")

    _seed_player(migrated_db, 302, "Defender", "D")
    _seed_match_stat(migrated_db, 302, 1001, 250, "RM", 0, "starting_xi")
    _seed_match_stat(migrated_db, 302, 1002, 100, "RB", 0, "starting_xi")
    migrated_db.commit()
    refresh_player_role_groups(migrated_db)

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
    """5. R1_50: LAM con pf=65% -> Winger; LAM con pf=35% y ay=19 -> Attacking Mid; <15 eventos -> Winger."""
    _seed_player(migrated_db, 401, "Midfielder")
    _seed_match_stat(migrated_db, 401, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 401, [10.0] * 13 + [50.0] * 7)

    _seed_player(migrated_db, 402, "Midfielder")
    _seed_match_stat(migrated_db, 402, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 402, [18.0] * 7 + [38.0] * 13)

    _seed_player(migrated_db, 403, "Midfielder")
    _seed_match_stat(migrated_db, 403, 1001, 200, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 403, [50.0] * 10)
    migrated_db.commit()
    refresh_player_role_groups(migrated_db)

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
    refresh_player_role_groups(migrated_db)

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


def test_7_equivalence_between_migration_027_and_init_roles_schema(migrated_db):
    """7. Equivalencia e idempotencia: tras migración 027 y tras init_roles_schema (x2), resultados idénticos."""
    _seed_player(migrated_db, 601, "Midfielder")
    _seed_match_stat(migrated_db, 601, 1001, 300, "LAM", 0, "starting_xi")
    _seed_passes(migrated_db, 601, [50.0] * 20)

    _seed_player(migrated_db, 602, "Midfielder")
    _seed_match_stat(migrated_db, 602, 1001, 300, "RB", 0, "starting_xi")
    migrated_db.commit()
    refresh_player_role_groups(migrated_db)

    before_map = [
        dict(r) for r in migrated_db.execute("SELECT * FROM position_role_map ORDER BY code").fetchall()
    ]
    before_table = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]
    before_view = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups_v ORDER BY player_id").fetchall()
    ]

    # Ejecutar init_roles_schema dos veces sobre una BD ya migrada no falla ni altera datos
    init_roles_schema(migrated_db)
    init_roles_schema(migrated_db)

    after_map = [
        dict(r) for r in migrated_db.execute("SELECT * FROM position_role_map ORDER BY code").fetchall()
    ]
    after_table = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]
    after_view = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups_v ORDER BY player_id").fetchall()
    ]

    assert before_map == after_map
    assert before_table == before_view
    assert before_table == after_table
    assert before_view == after_view


def test_8_role_metric_quality_20_metrics_order_independence_and_boundary_24_25(migrated_db):
    """8. Calidad: 20 métricas por rol activo, orden independiente, sin Wide/AM, y borde c_size = 24 vs 25."""
    assert EXPECTED_ROLE_QUALITY_METRICS == 20
    assert compute_low_confidence_flag(0.0, 24) == 1
    assert compute_low_confidence_flag(0.0, 25) == 0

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
        xt_p90 = 0.05 + 0.005 * (pid - 700)
        migrated_db.execute(
            """
            INSERT INTO player_season_xt (
                player_id, season_id, team_id, minutes_played,
                xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
                xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
                xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
                prog_xt_passes, prog_xt_carries, model_version, calculated_at
            ) VALUES (?, 88529, 1, ?, 0.5, 0.4, 0.1, 0.3, 0.2, 0.8, 0.6, ?, ?, ?, ?, 3, 2, 'v1.1-xt', '2026-03-01')
            """,
            (pid, mins, xt_p90, xt_p90 * 0.6, xt_p90 * 0.4, xt_p90 * 0.8),
        )

    for i in range(1, 25):
        _seed_full_player(700 + i, "Defender", "CB")
    migrated_db.commit()

    compute_and_store_role_percentiles(migrated_db)
    compute_and_store_xt_percentiles(migrated_db)

    cb_cnt_24 = migrated_db.execute(
        "SELECT COUNT(*) c FROM role_metric_quality WHERE role_group = 'Centre Back'"
    ).fetchone()["c"]
    assert cb_cnt_24 == 0

    def_lc_24 = migrated_db.execute(
        "SELECT low_confidence FROM role_metric_quality WHERE role_group = 'Defender' AND metric = 'xt_total_pos'"
    ).fetchone()["low_confidence"]
    assert def_lc_24 == 1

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

    obsolete = migrated_db.execute(
        "SELECT COUNT(*) c FROM role_metric_quality WHERE role_group = 'Wide/AM'"
    ).fetchone()["c"]
    assert obsolete == 0


def test_9_sqlite_master_types_and_index(migrated_db):
    """9. Tipos en sqlite_master: player_role_groups = table, player_role_groups_v = view, índice en role_group."""
    prg_obj = migrated_db.execute(
        "SELECT type FROM sqlite_master WHERE name = 'player_role_groups'"
    ).fetchone()
    view_obj = migrated_db.execute(
        "SELECT type FROM sqlite_master WHERE name = 'player_role_groups_v'"
    ).fetchone()
    idx_obj = migrated_db.execute(
        "SELECT type, tbl_name FROM sqlite_master WHERE name = 'idx_player_role_groups_role'"
    ).fetchone()

    assert prg_obj is not None and prg_obj["type"] == "table"
    assert view_obj is not None and view_obj["type"] == "view"
    assert idx_obj is not None and idx_obj["type"] == "index" and idx_obj["tbl_name"] == "player_role_groups"


def test_10_staleness_and_refresh_consistency(migrated_db):
    """10. Obsolescencia: tras modificar datos fuente, la tabla NO cambia hasta refresh y luego EXCEPT = 0."""
    _seed_player(migrated_db, 801, "Midfielder")
    _seed_match_stat(migrated_db, 801, 1001, 200, "CDM", 0, "starting_xi")
    migrated_db.commit()

    inserted = refresh_player_role_groups(migrated_db)
    assert inserted == 1
    assert migrated_db.execute(
        "SELECT role_group FROM player_role_groups WHERE player_id = 801"
    ).fetchone()["role_group"] == "Defensive Mid"

    # Mutar datos fuente: ahora 300 min en CAM (> 200 min en CDM)
    _seed_match_stat(migrated_db, 801, 1002, 300, "CAM", 0, "starting_xi")
    migrated_db.commit()

    # Antes de refresh: la tabla materializada mantiene el valor anterior, mientras la vista ya refleja el cambio
    assert migrated_db.execute(
        "SELECT role_group FROM player_role_groups WHERE player_id = 801"
    ).fetchone()["role_group"] == "Defensive Mid"
    assert migrated_db.execute(
        "SELECT role_group FROM player_role_groups_v WHERE player_id = 801"
    ).fetchone()["role_group"] == "Attacking Mid"

    # Tras refresh: tabla y vista idénticas (EXCEPT en ambos sentidos = 0)
    refreshed = refresh_player_role_groups(migrated_db)
    assert refreshed == 1

    diff_a = migrated_db.execute(
        """
        SELECT player_id, role_group, classified_minutes FROM player_role_groups
        EXCEPT
        SELECT player_id, role_group, classified_minutes FROM player_role_groups_v
        """
    ).fetchall()
    diff_b = migrated_db.execute(
        """
        SELECT player_id, role_group, classified_minutes FROM player_role_groups_v
        EXCEPT
        SELECT player_id, role_group, classified_minutes FROM player_role_groups
        """
    ).fetchall()
    assert len(diff_a) == 0
    assert len(diff_b) == 0
    assert migrated_db.execute(
        "SELECT role_group FROM player_role_groups WHERE player_id = 801"
    ).fetchone()["role_group"] == "Attacking Mid"


def test_11_refresh_rollback_preserves_existing_rows_on_failure(migrated_db):
    """11. Rollback atómico: si refresh falla a mitad de INSERT tras DELETE, no deja la tabla vacía ni parcial."""
    _seed_player(migrated_db, 901, "Defender")
    _seed_match_stat(migrated_db, 901, 1001, 270, "CB", 0, "starting_xi")
    _seed_player(migrated_db, 902, "Forward")
    _seed_match_stat(migrated_db, 902, 1001, 270, "ST", 0, "starting_xi")
    migrated_db.commit()

    assert refresh_player_role_groups(migrated_db) == 2
    snapshot_before = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]

    # Simular un fallo a mitad del INSERT (en la segunda fila) tras haberse ejecutado DELETE
    migrated_db.execute(
        """
        CREATE TRIGGER trg_fail_second_insert
        BEFORE INSERT ON player_role_groups
        WHEN NEW.player_id = 902
        BEGIN
            SELECT RAISE(ABORT, 'simulated mid-refresh failure');
        END;
        """
    )
    migrated_db.commit()

    with pytest.raises(sqlite3.IntegrityError, match="simulated mid-refresh failure"):
        refresh_player_role_groups(migrated_db)

    # Verificar que el ROLLBACK restauró intactas las 2 filas originales (ni 0 ni 1)
    snapshot_after = [
        dict(r) for r in migrated_db.execute("SELECT * FROM player_role_groups ORDER BY player_id").fetchall()
    ]
    assert snapshot_after == snapshot_before
    assert len(snapshot_after) == 2
