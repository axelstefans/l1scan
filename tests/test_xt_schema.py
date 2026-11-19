import os
import sqlite3
import sys
import pytest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scraper.db import get_connection, run_migrations

MIGRATIONS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "migrations")
)


@pytest.fixture
def migrated_conn(tmp_path):
    """Creates a clean temporary SQLite database and applies migrations 001..025."""
    db_file = tmp_path / "test_xt_schema.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    yield conn
    conn.close()


def _get_table_info(conn: sqlite3.Connection, table_name: str):
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"]: dict(row) for row in rows}


def test_migrations_apply_cleanly_to_version_25(migrated_conn):
    """1. Aplicar migraciones sobre una BD limpia sin errores; version 25 presente en schema_version."""
    row = migrated_conn.execute(
        "SELECT MAX(version) AS max_version FROM schema_version"
    ).fetchone()
    v25 = migrated_conn.execute(
        "SELECT version FROM schema_version WHERE version = 25"
    ).fetchone()
    assert row is not None
    assert row["max_version"] >= 25
    assert v25 is not None and v25["version"] == 25


def test_xt_grid_cells_schema_and_pk(migrated_conn):
    """2a. Verifica columnas, tipos, NOT NULL y clave primaria compuesta de xt_grid_cells."""
    info = _get_table_info(migrated_conn, "xt_grid_cells")
    expected_columns = [
        ("season_id", "INTEGER", 1, 1),
        ("model_version", "TEXT", 1, 2),
        ("col_idx", "INTEGER", 1, 3),
        ("row_idx", "INTEGER", 1, 4),
        ("x_min", "REAL", 1, 0),
        ("x_max", "REAL", 1, 0),
        ("y_min", "REAL", 1, 0),
        ("y_max", "REAL", 1, 0),
        ("shots_count", "INTEGER", 1, 0),
        ("move_succ_count", "INTEGER", 1, 0),
        ("move_fail_count", "INTEGER", 1, 0),
        ("total_actions", "INTEGER", 1, 0),
        ("shot_prob", "REAL", 1, 0),
        ("shot_value", "REAL", 1, 0),
        ("xt_value", "REAL", 1, 0),
        ("calculated_at", "TEXT", 1, 0),
    ]
    assert list(info.keys()) == [c[0] for c in expected_columns]
    for col_name, col_type, notnull_flag, pk_idx in expected_columns:
        col = info[col_name]
        assert col["type"] == col_type, f"Mismatch type on {col_name}"
        assert col["notnull"] == notnull_flag, f"Mismatch notnull on {col_name}"
        assert col["pk"] == pk_idx, f"Mismatch pk on {col_name}"


def test_player_match_xt_schema_pk_and_no_strict_player_fk(migrated_conn):
    """2b. Verifica columnas, PK (match_id, player_id) y ausencia de FK estricto a players en player_match_xt."""
    info = _get_table_info(migrated_conn, "player_match_xt")
    expected_columns = [
        ("match_id", "INTEGER", 1, 1),
        ("player_id", "INTEGER", 1, 2),
        ("team_id", "INTEGER", 1, 0),
        ("season_id", "INTEGER", 1, 0),
        ("minutes_played", "INTEGER", 1, 0),
        ("xt_pass_pos", "REAL", 1, 0),
        ("xt_pass_net", "REAL", 1, 0),
        ("xt_pass_loss_origin", "REAL", 1, 0),
        ("xt_carry_pos", "REAL", 1, 0),
        ("xt_carry_net", "REAL", 1, 0),
        ("xt_total_pos", "REAL", 1, 0),
        ("xt_total_net", "REAL", 1, 0),
        ("prog_xt_passes", "INTEGER", 1, 0),
        ("prog_xt_carries", "INTEGER", 1, 0),
        ("model_version", "TEXT", 1, 0),
        ("calculated_at", "TEXT", 1, 0),
    ]
    assert list(info.keys()) == [c[0] for c in expected_columns]
    assert "xt_received_pos" not in info
    assert "xt_received_net" not in info
    for col_name, col_type, notnull_flag, pk_idx in expected_columns:
        col = info[col_name]
        assert col["type"] == col_type, f"Mismatch type on {col_name}"
        assert col["notnull"] == notnull_flag, f"Mismatch notnull on {col_name}"
        assert col["pk"] == pk_idx, f"Mismatch pk on {col_name}"

    fks = migrated_conn.execute("PRAGMA foreign_key_list(player_match_xt)").fetchall()
    assert len(fks) == 0


def test_player_season_xt_schema_and_pk(migrated_conn):
    """2c. Verifica columnas, tipos, nulabilidad de team_id y PK (player_id, season_id) en player_season_xt."""
    info = _get_table_info(migrated_conn, "player_season_xt")
    expected_columns = [
        ("player_id", "INTEGER", 1, 1),
        ("season_id", "INTEGER", 1, 2),
        ("team_id", "INTEGER", 0, 0),
        ("minutes_played", "INTEGER", 1, 0),
        ("xt_pass_pos", "REAL", 1, 0),
        ("xt_pass_net", "REAL", 1, 0),
        ("xt_pass_loss_origin", "REAL", 1, 0),
        ("xt_carry_pos", "REAL", 1, 0),
        ("xt_carry_net", "REAL", 1, 0),
        ("xt_total_pos", "REAL", 1, 0),
        ("xt_total_net", "REAL", 1, 0),
        ("xt_total_pos_p90", "REAL", 1, 0),
        ("xt_pass_pos_p90", "REAL", 1, 0),
        ("xt_carry_pos_p90", "REAL", 1, 0),
        ("xt_total_net_p90", "REAL", 1, 0),
        ("prog_xt_passes", "INTEGER", 1, 0),
        ("prog_xt_carries", "INTEGER", 1, 0),
        ("model_version", "TEXT", 1, 0),
        ("calculated_at", "TEXT", 1, 0),
    ]
    assert list(info.keys()) == [c[0] for c in expected_columns]
    assert "xt_received_pos" not in info
    assert "xt_received_net" not in info
    for col_name, col_type, notnull_flag, pk_idx in expected_columns:
        col = info[col_name]
        assert col["type"] == col_type, f"Mismatch type on {col_name}"
        assert col["notnull"] == notnull_flag, f"Mismatch notnull on {col_name}"
        assert col["pk"] == pk_idx, f"Mismatch pk on {col_name}"


def test_additive_alter_columns_and_defaults(migrated_conn):
    """3. Verifica columnas ALTER en team_match_metrics, player_season_percentiles y player_season_role_percentiles."""
    tmm_info = _get_table_info(migrated_conn, "team_match_metrics")
    expected_tmm_cols = [
        "xt_pass_pos",
        "xt_carry_pos",
        "xt_total_pos",
        "xt_total_net",
        "xt_against_pos",
        "xt_against_net",
    ]
    for col_name in expected_tmm_cols:
        assert col_name in tmm_info, f"Missing {col_name} in team_match_metrics"
        assert tmm_info[col_name]["type"] == "REAL"
        assert float(tmm_info[col_name]["dflt_value"]) == 0.0

    expected_pct_cols = ["xt_total_pos_pct", "xt_pass_pos_pct", "xt_carry_pos_pct"]
    for table_name in ("player_season_percentiles", "player_season_role_percentiles"):
        pct_info = _get_table_info(migrated_conn, table_name)
        for col_name in expected_pct_cols:
            assert col_name in pct_info, f"Missing {col_name} in {table_name}"
            assert pct_info[col_name]["type"] == "REAL"
            assert pct_info[col_name]["dflt_value"] is None


def test_player_match_xt_indexes(migrated_conn):
    """4. Verifica que existen los índices (player_id, season_id) y (match_id, team_id) en player_match_xt."""
    idx_list = migrated_conn.execute("PRAGMA index_list(player_match_xt)").fetchall()
    indexed_col_tuples = set()
    for idx in idx_list:
        idx_name = idx["name"]
        cols = migrated_conn.execute(f"PRAGMA index_info({idx_name})").fetchall()
        col_names = tuple(c["name"] for c in sorted(cols, key=lambda r: r["seqno"]))
        indexed_col_tuples.add(col_names)

    assert ("player_id", "season_id") in indexed_col_tuples
    assert ("match_id", "team_id") in indexed_col_tuples


def test_run_migrations_idempotent_on_second_call(migrated_conn):
    """5. Llamar run_migrations por segunda vez no falla ni cambia la versión."""
    before = migrated_conn.execute(
        "SELECT MAX(version) AS max_version FROM schema_version"
    ).fetchone()["max_version"]
    run_migrations(migrated_conn, MIGRATIONS_DIR)
    row = migrated_conn.execute(
        "SELECT MAX(version) AS max_version FROM schema_version"
    ).fetchone()
    assert row["max_version"] == before
    assert row["max_version"] >= 25
