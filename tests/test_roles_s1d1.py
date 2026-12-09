"""
Pruebas unitarias offline para Sub-fase S1D-1:
  - Migración 031 (player_tournament_role_groups + vistas saneadas)
  - Códigos DM y AM en position_role_map
  - Aislamiento de season_id y m.status = 'played'
  - Regla R1_50 restringida a partidos LAM/RAM y exclusión de córners
  - Desempate determinista de top_role_count > 1 (titularidades -> rol más reciente)
  - Roles diferenciados Apertura vs. Clausura y refresco atómico por temporada
  - get_cohort_role_group(..., tournament=...)
  - Arranque de api/main.py sin conexiones de escritura ni DDL/DML
  - Enganche batch en tournament_stats.py y unified_runner.py
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import api.main as api_main
from api.core.config import settings
from api.core.roles import (
    MIN_COHORT_SIZE,
    ROLE_MAPPINGS,
    TOURNAMENT_MIN_CLASSIFIED_MINUTES,
    get_cohort_role_group,
    init_roles_schema,
    refresh_player_role_groups,
    refresh_player_tournament_role_groups,
)
from scraper.db import get_connection, run_migrations
from scraper.sources.tournament_stats import compute_all_tournament_tables
from scraper.unified_runner import parse_args, run_pipeline

MIGRATIONS_DIR = os.path.join(PROJECT_ROOT, "migrations")
SEASON_2026 = 88529
SEASON_2025 = 70962


@pytest.fixture
def migrated_db(tmp_path):
    db_file = tmp_path / "test_s1d1.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) "
        "VALUES (1, 'Club A', 'CLA', 'PE', '2026-01-01'), (2, 'Club B', 'CLB', 'PE', '2026-01-01')"
    )
    conn.commit()
    yield conn
    conn.close()


def _seed_match(
    conn: sqlite3.Connection,
    match_id: int,
    match_date: str,
    tournament: str | None = "Apertura",
    season_id: int = SEASON_2026,
    status: str = "played",
    round_num: int = 1,
) -> None:
    conn.execute(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES (?, 1, 2, ?, ?, 1, 0, ?, ?, '2026-01-01')
        """,
        (match_id, match_date, round_num, status, season_id),
    )
    if tournament is not None:
        conn.execute(
            """
            INSERT INTO team_match_metrics (
                match_id, season_id, tournament, match_date, round,
                team_id, opponent_team_id, is_home, goals_for, goals_against,
                result, points,
                shots_for, shots_against, shots_on_target_for, shots_on_target_against,
                shots_inside_box_for, shots_inside_box_against, shots_outside_box_for, shots_outside_box_against,
                xg_for, xg_against, npxg_for, npxg_against, shot_dist_sum_for, shot_dist_count_for,
                passes_total, passes_completed, opp_passes_total, opp_passes_completed,
                forward_passes, progressive_passes, final_third_passes_for, final_third_passes_against,
                passes_into_box, crosses_completed, progressive_carries, successful_dribbles,
                opp_passes_own_half, defensive_actions_high, high_recoveries,
                tackles, interceptions, clearances, defensive_actions
            ) VALUES (
                ?, ?, ?, ?, ?,
                1, 2, 1, 1, 0,
                'W', 3,
                0, 0, 0, 0,
                0, 0, 0, 0,
                0.0, 0.0, 0.0, 0.0, 0.0, 0,
                0, 0, 0, 0,
                0, 0, 0, 0,
                0, 0, 0, 0,
                0, 0, 0,
                0, 0, 0, 0
            )
            """,
            (match_id, season_id, tournament, match_date, round_num),
        )


def _seed_player(
    conn: sqlite3.Connection,
    player_id: int,
    position_group: str = "Midfielder",
    pos_default: str = "M",
) -> None:
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at)
        VALUES (?, 1, ?, ?, ?, '2026-01-01')
        """,
        (player_id, f"Player {player_id}", pos_default, position_group),
    )


def _seed_pms(
    conn: sqlite3.Connection,
    player_id: int,
    match_id: int,
    minutes_played: int,
    position: str,
    was_substitute: int = 0,
) -> None:
    conn.execute(
        """
        INSERT INTO player_match_stats (
            player_id, match_id, team_id, minutes_played, was_substitute,
            position, position_source, scraped_at
        ) VALUES (?, ?, 1, ?, ?, ?, 'starting_xi', '2026-01-01')
        """,
        (player_id, match_id, minutes_played, was_substitute, position),
    )


def _seed_passes(
    conn: sqlite3.Connection,
    match_id: int,
    player_id: int,
    coords: list[tuple[float, float]],
) -> None:
    for idx, (x_s, y_s) in enumerate(coords):
        # Slight unique shift in x_end/y_end so idx_unique_passes allows multiple events
        x_e = min(100.0, max(0.0, 50.0 + (idx % 40) * 0.5))
        y_e = min(100.0, max(0.0, 50.0 + ((idx // 40) % 20) * 0.5))
        conn.execute(
            """
            INSERT INTO player_passes (
                match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, '2026-03-01')
            """,
            (match_id, player_id, float(x_s), float(y_s), x_e, y_e),
        )


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(8192):
            h.update(chunk)
    return h.hexdigest()


# =============================================================================
# 1. Migración 031: esquema, índices, vistas e idempotencia
# =============================================================================


def test_migration_031_schema_indexes_and_idempotency(migrated_db):
    max_v = migrated_db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    v31 = migrated_db.execute("SELECT version FROM schema_version WHERE version = 31").fetchone()
    assert max_v >= 31
    assert v31 is not None

    obj_types = {
        r["name"]: r["type"]
        for r in migrated_db.execute(
            "SELECT name, type FROM sqlite_master WHERE name IN "
            "('player_role_groups', 'player_role_groups_v', "
            "'player_tournament_role_groups', 'player_tournament_role_groups_v')"
        ).fetchall()
    }
    assert obj_types == {
        "player_role_groups": "table",
        "player_role_groups_v": "view",
        "player_tournament_role_groups": "table",
        "player_tournament_role_groups_v": "view",
    }

    cols = [
        (r["name"], r["pk"])
        for r in migrated_db.execute("PRAGMA table_info(player_tournament_role_groups)").fetchall()
    ]
    assert cols == [
        ("player_id", 1),
        ("season_id", 2),
        ("tournament", 3),
        ("role_group", 0),
        ("classified_minutes", 0),
    ]

    indexes = {
        r["name"]
        for r in migrated_db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'player_tournament_role_groups'"
        ).fetchall()
    }
    assert {
        "idx_player_tournament_role_groups_lookup",
        "idx_player_tournament_role_groups_role",
    }.issubset(indexes)

    # Idempotencia de segunda corrida de migraciones e init_roles_schema
    run_migrations(migrated_db, MIGRATIONS_DIR)
    init_roles_schema(migrated_db)
    assert migrated_db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == max_v


# =============================================================================
# 2. Códigos DM y AM en position_role_map (ML-23)
# =============================================================================


def test_dm_and_am_in_position_role_map_and_classification(migrated_db):
    prm = {
        r["code"]: r["role_group"]
        for r in migrated_db.execute("SELECT code, role_group FROM position_role_map").fetchall()
    }
    assert prm["DM"] == "Defensive Mid"
    assert prm["AM"] == "Attacking Mid"
    assert len(prm) == len(ROLE_MAPPINGS) == 33

    _seed_match(migrated_db, 1001, "2026-03-01", "Apertura")
    _seed_match(migrated_db, 1002, "2026-03-08", "Apertura")
    _seed_player(migrated_db, 10)
    _seed_player(migrated_db, 11)
    _seed_pms(migrated_db, 10, 1001, 90, "DM")
    _seed_pms(migrated_db, 10, 1002, 90, "DM")
    _seed_pms(migrated_db, 11, 1001, 90, "AM")
    _seed_pms(migrated_db, 11, 1002, 90, "AM")
    migrated_db.commit()

    refresh_player_role_groups(migrated_db)
    refresh_player_tournament_role_groups(migrated_db, season_id=SEASON_2026)

    annual = {
        r["player_id"]: (r["role_group"], r["classified_minutes"])
        for r in migrated_db.execute("SELECT player_id, role_group, classified_minutes FROM player_role_groups")
    }
    tourn = {
        r["player_id"]: (r["role_group"], r["classified_minutes"])
        for r in migrated_db.execute(
            "SELECT player_id, role_group, classified_minutes FROM player_tournament_role_groups "
            "WHERE season_id = ? AND tournament = 'Apertura'",
            (SEASON_2026,),
        )
    }
    assert annual[10] == ("Defensive Mid", 180)
    assert annual[11] == ("Attacking Mid", 180)
    assert tourn[10] == ("Defensive Mid", 180)
    assert tourn[11] == ("Attacking Mid", 180)


# =============================================================================
# 3. Aislamiento por season_id y m.status = 'played' (ML-10)
# =============================================================================


def test_season_isolation_and_played_status_filter(migrated_db):
    _seed_match(migrated_db, 2001, "2025-05-01", "Apertura", season_id=SEASON_2025, status="played")
    _seed_match(migrated_db, 2002, "2026-03-01", "Apertura", season_id=SEASON_2026, status="cancelled")
    _seed_match(migrated_db, 2003, "2026-03-08", "Apertura", season_id=SEASON_2026, status="postponed")
    _seed_match(migrated_db, 2004, "2026-03-15", "Apertura", season_id=SEASON_2026, status="played")
    _seed_match(migrated_db, 2005, "2026-03-22", "Apertura", season_id=SEASON_2026, status="played")

    _seed_player(migrated_db, 20)
    # 500 min en temporada anterior (2025) como ST -> NO debe contaminar anual 2026
    _seed_pms(migrated_db, 20, 2001, 500, "ST")
    # 400 min en partidos no jugados de 2026 como CB -> NO deben contar
    _seed_pms(migrated_db, 20, 2002, 200, "CB")
    _seed_pms(migrated_db, 20, 2003, 200, "CB")
    # 180 min en partidos jugados de 2026 como CM -> único aporte válido en 2026
    _seed_pms(migrated_db, 20, 2004, 90, "CM")
    _seed_pms(migrated_db, 20, 2005, 90, "CM")
    migrated_db.commit()

    refresh_player_role_groups(migrated_db)
    refresh_player_tournament_role_groups(migrated_db)

    annual_20 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = 20"
    ).fetchone()
    assert (annual_20["role_group"], annual_20["classified_minutes"]) == ("Central Mid", 180)

    tourn_2026 = migrated_db.execute(
        "SELECT role_group, classified_minutes FROM player_tournament_role_groups "
        "WHERE player_id = 20 AND season_id = ? AND tournament = 'Apertura'",
        (SEASON_2026,),
    ).fetchone()
    assert (tourn_2026["role_group"], tourn_2026["classified_minutes"]) == ("Central Mid", 180)


# =============================================================================
# 4. Regla R1_50: filtro de partidos LAM/RAM y exclusión de córners (ML-18)
# =============================================================================


def test_r1_50_filters_to_lam_ram_matches_and_excludes_corners(migrated_db):
    _seed_match(migrated_db, 3001, "2026-03-01", "Apertura")
    _seed_match(migrated_db, 3002, "2026-03-08", "Apertura")
    _seed_match(migrated_db, 3003, "2026-03-15", "Apertura")

    # Jugador 30: juega LAM en 3001/3002 (180m) con 20 pases interiores,
    # y LW en 3003 (90m) con 60 pases pegados a la banda.
    # Sin el filtro de partidos LAM/RAM, sus 60 pases de LW lo sesgarían a Winger.
    _seed_player(migrated_db, 30)
    _seed_pms(migrated_db, 30, 3001, 90, "LAM")
    _seed_pms(migrated_db, 30, 3002, 90, "LAM")
    _seed_pms(migrated_db, 30, 3003, 90, "LW")
    _seed_passes(migrated_db, 3001, 30, [(55.0, 48.0)] * 20)
    _seed_passes(migrated_db, 3003, 30, [(50.0, 5.0)] * 60)

    # Jugador 31: juega LAM en 3001/3002 (180m) con 20 pases interiores
    # MÁS 30 saques de esquina (x>=95, y<=5 o y>=95). Sin exclusión de córners,
    # 30/50 = 60% flank -> Winger; con exclusión -> Attacking Mid.
    _seed_player(migrated_db, 31)
    _seed_pms(migrated_db, 31, 3001, 90, "LAM")
    _seed_pms(migrated_db, 31, 3002, 90, "LAM")
    _seed_passes(migrated_db, 3001, 31, [(60.0, 46.0)] * 20)
    _seed_passes(migrated_db, 3002, 31, [(99.0, 1.0)] * 15 + [(95.0, 95.0)] * 15)
    migrated_db.commit()

    refresh_player_role_groups(migrated_db)
    refresh_player_tournament_role_groups(migrated_db, season_id=SEASON_2026)

    for pid in (30, 31):
        a_row = migrated_db.execute(
            "SELECT role_group FROM player_role_groups WHERE player_id = ?", (pid,)
        ).fetchone()
        t_row = migrated_db.execute(
            "SELECT role_group FROM player_tournament_role_groups "
            "WHERE player_id = ? AND season_id = ? AND tournament = 'Apertura'",
            (pid, SEASON_2026),
        ).fetchone()
        assert a_row["role_group"] == "Attacking Mid"
        assert t_row["role_group"] == "Attacking Mid"


# =============================================================================
# 5. Desempate determinista ante top_role_count > 1 (ML-18)
# =============================================================================


def test_deterministic_tiebreak_by_starts_then_recency(migrated_db):
    _seed_match(migrated_db, 4001, "2026-02-01", "Apertura")
    _seed_match(migrated_db, 4002, "2026-02-08", "Apertura")
    _seed_match(migrated_db, 4003, "2026-03-01", "Apertura")
    _seed_match(migrated_db, 4004, "2026-03-08", "Apertura")
    _seed_match(migrated_db, 4005, "2026-03-15", "Apertura")

    # Jugador 40: empate exacto 180m Central Mid (2 titularidades) vs 180m Defensive Mid (1 titular + 2 suplencias más recientes)
    # Debe ganar Central Mid por mayor número de titularidades (2 > 1).
    _seed_player(migrated_db, 40)
    _seed_pms(migrated_db, 40, 4001, 90, "CM", was_substitute=0)
    _seed_pms(migrated_db, 40, 4002, 90, "CM", was_substitute=0)
    _seed_pms(migrated_db, 40, 4003, 90, "CDM", was_substitute=0)
    _seed_pms(migrated_db, 40, 4004, 45, "CDM", was_substitute=1)
    _seed_pms(migrated_db, 40, 4005, 45, "CDM", was_substitute=1)

    # Jugador 41: empate exacto en minutos (180m) Y en titularidades (2 vs 2)
    # Central Mid en febrero vs Attacking Mid en marzo -> debe ganar Attacking Mid (más reciente).
    _seed_player(migrated_db, 41)
    _seed_pms(migrated_db, 41, 4001, 90, "CM", was_substitute=0)
    _seed_pms(migrated_db, 41, 4002, 90, "CM", was_substitute=0)
    _seed_pms(migrated_db, 41, 4003, 90, "CAM", was_substitute=0)
    _seed_pms(migrated_db, 41, 4004, 90, "CAM", was_substitute=0)
    migrated_db.commit()

    refresh_player_role_groups(migrated_db)
    refresh_player_tournament_role_groups(migrated_db, season_id=SEASON_2026)

    r40_a = migrated_db.execute("SELECT role_group FROM player_role_groups WHERE player_id = 40").fetchone()
    r41_a = migrated_db.execute("SELECT role_group FROM player_role_groups WHERE player_id = 41").fetchone()
    r40_t = migrated_db.execute(
        "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 40 AND tournament = 'Apertura'"
    ).fetchone()
    r41_t = migrated_db.execute(
        "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 41 AND tournament = 'Apertura'"
    ).fetchone()

    assert r40_a["role_group"] == "Central Mid"
    assert r41_a["role_group"] == "Attacking Mid"
    assert r40_t["role_group"] == "Central Mid"
    assert r41_t["role_group"] == "Attacking Mid"


# =============================================================================
# 6. Roles diferenciados Apertura vs. Clausura y refresco atómico (ML-10)
# =============================================================================


def test_differentiated_apertura_clausura_threshold_and_atomic_refresh(migrated_db):
    assert TOURNAMENT_MIN_CLASSIFIED_MINUTES == 90

    _seed_match(migrated_db, 5001, "2026-03-01", "Apertura", season_id=SEASON_2026)
    _seed_match(migrated_db, 5002, "2026-03-08", "Apertura", season_id=SEASON_2026)
    _seed_match(migrated_db, 5003, "2026-08-01", "Clausura", season_id=SEASON_2026)
    _seed_match(migrated_db, 5004, "2026-08-08", "Clausura", season_id=SEASON_2026)
    _seed_match(migrated_db, 5005, "2025-03-01", "Apertura", season_id=SEASON_2025)

    # Jugador 50: Central Mid en Apertura (180m) -> Defensive Mid en Clausura (180m)
    _seed_player(migrated_db, 50)
    _seed_pms(migrated_db, 50, 5001, 90, "LCM")
    _seed_pms(migrated_db, 50, 5002, 90, "LCM")
    _seed_pms(migrated_db, 50, 5003, 90, "LDM")
    _seed_pms(migrated_db, 50, 5004, 90, "LDM")
    _seed_pms(migrated_db, 50, 5005, 90, "ST")

    # Jugador 51: 89m clasificados en Apertura (<90 -> NULL) y 90m en Clausura (>=90 -> Striker)
    _seed_player(migrated_db, 51, "Forward", "F")
    _seed_pms(migrated_db, 51, 5001, 89, "ST")
    _seed_pms(migrated_db, 51, 5002, 90, "F")  # genérico sin mapeo
    _seed_pms(migrated_db, 51, 5003, 90, "ST")
    migrated_db.commit()

    inserted_all = refresh_player_tournament_role_groups(migrated_db)
    assert inserted_all == 5

    rows_50 = {
        (r["season_id"], r["tournament"]): (r["role_group"], r["classified_minutes"])
        for r in migrated_db.execute(
            "SELECT season_id, tournament, role_group, classified_minutes "
            "FROM player_tournament_role_groups WHERE player_id = 50"
        )
    }
    assert rows_50[(SEASON_2026, "Apertura")] == ("Central Mid", 180)
    assert rows_50[(SEASON_2026, "Clausura")] == ("Defensive Mid", 180)
    assert rows_50[(SEASON_2025, "Apertura")] == ("Striker", 90)

    rows_51 = {
        r["tournament"]: (r["role_group"], r["classified_minutes"])
        for r in migrated_db.execute(
            "SELECT tournament, role_group, classified_minutes "
            "FROM player_tournament_role_groups WHERE player_id = 51 AND season_id = ?",
            (SEASON_2026,),
        )
    }
    assert rows_51["Apertura"] == (None, 89)
    assert rows_51["Clausura"] == ("Striker", 90)

    # Refresco acotado a season_id=88529 no borra temporada 70962
    migrated_db.execute("UPDATE player_match_stats SET position = 'CAM' WHERE player_id = 50 AND match_id IN (5003, 5004)")
    migrated_db.commit()
    refreshed_2026 = refresh_player_tournament_role_groups(migrated_db, season_id=SEASON_2026)
    assert refreshed_2026 == 4
    still_2025 = migrated_db.execute(
        "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 50 AND season_id = ?",
        (SEASON_2025,),
    ).fetchone()
    assert still_2025["role_group"] == "Striker"
    updated_cl = migrated_db.execute(
        "SELECT role_group FROM player_tournament_role_groups "
        "WHERE player_id = 50 AND season_id = ? AND tournament = 'Clausura'",
        (SEASON_2026,),
    ).fetchone()
    assert updated_cl["role_group"] == "Attacking Mid"

    # Rollback atómico ante fallo a mitad del INSERT
    snapshot_before = [
        dict(r)
        for r in migrated_db.execute(
            "SELECT * FROM player_tournament_role_groups ORDER BY player_id, season_id, tournament"
        ).fetchall()
    ]
    migrated_db.execute(
        """
        CREATE TRIGGER trg_fail_ptrg_insert
        BEFORE INSERT ON player_tournament_role_groups
        WHEN NEW.player_id = 51
        BEGIN
            SELECT RAISE(ABORT, 'simulated tournament role refresh failure');
        END;
        """
    )
    migrated_db.commit()

    with pytest.raises(sqlite3.IntegrityError, match="simulated tournament role refresh failure"):
        refresh_player_tournament_role_groups(migrated_db, season_id=SEASON_2026)

    snapshot_after = [
        dict(r)
        for r in migrated_db.execute(
            "SELECT * FROM player_tournament_role_groups ORDER BY player_id, season_id, tournament"
        ).fetchall()
    ]
    assert snapshot_after == snapshot_before


# =============================================================================
# 7. get_cohort_role_group(..., tournament=...) (ML-10)
# =============================================================================


def test_get_cohort_role_group_annual_and_tournament(migrated_db):
    _seed_match(migrated_db, 6001, "2026-03-01", "Apertura", season_id=SEASON_2026)

    # Sembrar 25 jugadores en Central Mid y 21 en Attacking Mid con:
    #   - 300 min en Apertura (>= 225 calificado en torneo, pero < 450 en anual)
    #   - 500 min anuales solo para Central Mid (25) y 24 para Defensive Mid
    for idx in range(MIN_COHORT_SIZE):
        pid = 6000 + idx
        _seed_player(migrated_db, pid)
        migrated_db.execute(
            "INSERT INTO player_role_groups (player_id, role_group, classified_minutes) VALUES (?, 'Central Mid', 450)",
            (pid,),
        )
        migrated_db.execute(
            "INSERT INTO player_season_stats (player_id, appearances, minutes_played, scraped_at) VALUES (?, 6, 500, '2026-03-01')",
            (pid,),
        )
        migrated_db.execute(
            "INSERT INTO player_tournament_role_groups (player_id, season_id, tournament, role_group, classified_minutes) "
            "VALUES (?, ?, 'Apertura', 'Central Mid', 270)",
            (pid, SEASON_2026),
        )
        migrated_db.execute(
            "INSERT INTO player_tournament_stats (player_id, season_id, tournament, appearances, minutes_played, calculated_at) "
            "VALUES (?, ?, 'Apertura', 4, 300, '2026-03-01')",
            (pid, SEASON_2026),
        )

    # 21 Attacking Mid en Apertura (N = 21 < 25 -> debe retornar None en Apertura)
    for idx in range(21):
        pid = 7000 + idx
        _seed_player(migrated_db, pid)
        migrated_db.execute(
            "INSERT INTO player_tournament_role_groups (player_id, season_id, tournament, role_group, classified_minutes) "
            "VALUES (?, ?, 'Apertura', 'Attacking Mid', 270)",
            (pid, SEASON_2026),
        )
        migrated_db.execute(
            "INSERT INTO player_tournament_stats (player_id, season_id, tournament, appearances, minutes_played, calculated_at) "
            "VALUES (?, ?, 'Apertura', 4, 300, '2026-03-01')",
            (pid, SEASON_2026),
        )

    # 25 Wingers en Apertura con solo 300 min totales (<450 anual, >=225 torneo)
    # Prueba que tournament='Apertura' usa el umbral de torneo (225) y NO el anual (450).
    for idx in range(MIN_COHORT_SIZE):
        pid = 8000 + idx
        _seed_player(migrated_db, pid)
        migrated_db.execute(
            "INSERT INTO player_role_groups (player_id, role_group, classified_minutes) VALUES (?, 'Winger', 270)",
            (pid,),
        )
        migrated_db.execute(
            "INSERT INTO player_season_stats (player_id, appearances, minutes_played, scraped_at) VALUES (?, 4, 300, '2026-03-01')",
            (pid,),
        )
        migrated_db.execute(
            "INSERT INTO player_tournament_role_groups (player_id, season_id, tournament, role_group, classified_minutes) "
            "VALUES (?, ?, 'Apertura', 'Winger', 270)",
            (pid, SEASON_2026),
        )
        migrated_db.execute(
            "INSERT INTO player_tournament_stats (player_id, season_id, tournament, appearances, minutes_played, calculated_at) "
            "VALUES (?, ?, 'Apertura', 4, 300, '2026-03-01')",
            (pid, SEASON_2026),
        )
    migrated_db.commit()

    # Compatibilidad con firma previa (tournament='all' por defecto)
    assert get_cohort_role_group(migrated_db, "Central Mid") == "Central Mid"
    assert get_cohort_role_group(migrated_db, "Winger") is None  # 300m < 450m anual
    assert get_cohort_role_group(migrated_db, None) is None

    # Modo torneo: usa player_tournament_role_groups y umbral 225m
    assert get_cohort_role_group(migrated_db, "Central Mid", tournament="Apertura") == "Central Mid"
    assert get_cohort_role_group(migrated_db, "Winger", tournament="Apertura") == "Winger"
    assert get_cohort_role_group(migrated_db, "Attacking Mid", tournament="Apertura") is None
    assert get_cohort_role_group(migrated_db, "Central Mid", tournament="Clausura") is None
    assert get_cohort_role_group(migrated_db, "Central Mid", tournament="Invalid") is None


# =============================================================================
# 8. Startup de api/main.py sin escrituras ni DDL/DML (DB-11)
# =============================================================================


def test_api_main_startup_has_no_writes_or_ddl(tmp_path, monkeypatch):
    assert not hasattr(api_main, "on_startup")
    assert not hasattr(api_main, "init_roles_schema")

    db_file = tmp_path / "readonly_startup.db"
    conn = get_connection(str(db_file))
    run_migrations(conn, MIGRATIONS_DIR)
    conn.close()

    checksum_before = _file_sha256(str(db_file))
    monkeypatch.setattr(settings, "DB_PATH", str(db_file))

    connect_calls: list[tuple[tuple, dict]] = []
    real_connect = sqlite3.connect

    def _spy_connect(*args, **kwargs):
        connect_calls.append((args, kwargs))
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _spy_connect)

    with TestClient(api_main.app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"

    # Ninguna conexión SQLite abierta al arrancar FastAPI ni al consultar /health
    assert connect_calls == []
    assert _file_sha256(str(db_file)) == checksum_before


# =============================================================================
# 9. Enganche batch: tournament_stats.py y unified_runner.py (ML-23)
# =============================================================================


def test_batch_hooks_refresh_roles_in_tournament_stats_and_unified_runner(tmp_path):
    db_file = tmp_path / "batch_roles_hook.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) "
        "VALUES (1, 'Club A', 'CLA', 'PE', '2026-01-01'), (2, 'Club B', 'CLB', 'PE', '2026-01-01')"
    )
    _seed_match(conn, 9001, "2026-03-01T20:00:00", "Apertura", season_id=SEASON_2026, round_num=1)
    _seed_match(conn, 9002, "2026-08-01T20:00:00", "Clausura", season_id=SEASON_2026, round_num=1)
    _seed_player(conn, 90)
    _seed_pms(conn, 90, 9001, 90, "LCM")
    _seed_pms(conn, 90, 9002, 90, "LDM")
    conn.commit()

    # 1) compute_all_tournament_tables refresca player_role_groups y player_tournament_role_groups
    with patch(
        "scraper.sources.tournament_stats.compute_and_store_tournament_percentiles",
        return_value={"rows": 1},
    ):
        report = compute_all_tournament_tables(
            conn,
            season_id=SEASON_2026,
            cache_dir=tmp_path / "empty_cache",
            require_lineups_cache=False,
        )
    assert report["roles_refreshed"]["annual"] == 1
    assert report["roles_refreshed"]["tournament"] == 2
    ap_role = conn.execute(
        "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 90 AND tournament = 'Apertura'"
    ).fetchone()
    cl_role = conn.execute(
        "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 90 AND tournament = 'Clausura'"
    ).fetchone()
    assert ap_role["role_group"] == "Central Mid"
    assert cl_role["role_group"] == "Defensive Mid"

    # Mutar posición de Clausura a CAM y dejar tablas desactualizadas
    conn.execute("UPDATE player_match_stats SET position = 'CAM' WHERE player_id = 90 AND match_id = 9002")
    conn.commit()
    conn.close()

    # 2) unified_runner (--only aggregates) refresca ambas tablas al cerrar
    lock_file = str(tmp_path / ".s1d1.lock")
    args = parse_args([
        "--round", "1",
        "--tournament", "Clausura",
        "--only", "aggregates",
        "--db-path", str(db_file),
        "--lock-file", lock_file,
    ])
    with patch("scraper.unified_runner.create_snapshot_backup", return_value=str(tmp_path / "snap.db")), \
         patch("scraper.unified_runner.recompute_match_team_metrics", return_value=2), \
         patch("scraper.unified_runner.compute_and_store_xt", return_value={"cells": 96, "player_seasons": 1}), \
         patch("scraper.unified_runner.compute_and_store_xt_percentiles", return_value={}), \
         patch("scraper.unified_runner.compute_all_tournament_tables", return_value={"tournaments": {}}):
        exit_code = run_pipeline(args)
    assert exit_code == 0

    check_conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    check_conn.row_factory = sqlite3.Row
    try:
        updated_cl = check_conn.execute(
            "SELECT role_group FROM player_tournament_role_groups WHERE player_id = 90 AND tournament = 'Clausura'"
        ).fetchone()
        assert updated_cl["role_group"] == "Attacking Mid"
    finally:
        check_conn.close()
