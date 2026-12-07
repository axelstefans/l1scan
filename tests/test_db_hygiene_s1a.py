"""
Pruebas unitarias offline para Sub-fase S1A (Migracion 030, limpieza offline y blindaje scraper/).
Todas las pruebas corren sobre bases de datos SQLite en memoria (:memory:), sin red ni liga1.db.
"""

from __future__ import annotations

import glob
import os
import sqlite3
from unittest.mock import patch

import pytest

from scraper import config
from scraper.db import run_migrations
from scraper.flashscore_parser import (
    ALL_STAT_COLUMNS,
    CORRUPT_ZERO_NULLIFY_COLUMNS,
    insert_flashscore_team_stats,
    parse_flashscore_team_stats,
    process_and_save_flashscore_stats,
    sanitize_corrupt_all_rows,
)
from scraper.sources.spatial import scrape_and_store_spatial_events
from scripts.clean_db_audit_s1a import (
    clean_corrupt_flashscore_stats,
    clean_ghost_duplicate_players,
    clean_non_played_match_shots,
    diagnose_orphan_players_offline,
)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MIGRATIONS_DIR = os.path.join(PROJECT_ROOT, "migrations")


def _new_memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _apply_migrations_up_to(conn: sqlite3.Connection, max_version: int) -> None:
    """Aplica migraciones SQL en orden numerico hasta max_version inclusive."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """
    )
    for file_path in sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql"))):
        filename = os.path.basename(file_path)
        version = int(filename.split("_")[0])
        if version <= max_version:
            with open(file_path, "r", encoding="utf-8") as f:
                conn.executescript(f.read())
            conn.execute(
                "INSERT OR REPLACE INTO schema_version (version, applied_at) VALUES (?, '2026-01-01T00:00:00')",
                (version,),
            )


def _seed_minimal_entities(conn: sqlite3.Connection) -> None:
    """Inserta 2 clubes, 2 jugadores y 1 partido jugado base."""
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (100, 'Club A', 'CLA', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (200, 'Club B', 'CLB', '2026-01-01')"
    )
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
        VALUES (10, 100, 'Jugador Uno', '2000-01-10', 'M', 178, '2026-01-01')
        """
    )
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
        VALUES (20, 200, 'Jugador Dos', '1999-05-20', 'D', 182, '2026-01-01')
        """
    )
    conn.execute(
        """
        INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, home_score, away_score, status, season_id, scraped_at)
        VALUES (5001, 100, 200, '2026-03-01T20:00:00', 1, 2, 1, 'played', ?, '2026-01-01')
        """,
        (config.SEASON_ID,),
    )


# =============================================================================
# 1. Migracion 030: deduplicacion, indices UNIQUE/compuestos y objetos muertos
# =============================================================================


def test_migration_030_dedup_indexes_and_dead_objects():
    conn = _new_memory_conn()
    try:
        _apply_migrations_up_to(conn, 29)
        _seed_minimal_entities(conn)

        # Sembrar duplicados exactos antes de aplicar 030
        # 1) player_ball_carries (2 duplicados exactos + 1 distinto)
        conn.execute(
            """
            INSERT INTO player_ball_carries (id, match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home, created_at)
            VALUES
                (1, 5001, 10, 88529, 40.0, 50.0, 55.0, 52.0, 1, '2026-03-01'),
                (2, 5001, 10, 88529, 40.0, 50.0, 55.0, 52.0, 1, '2026-03-02'),
                (3, 5001, 10, 88529, 45.0, 50.0, 60.0, 52.0, 1, '2026-03-02')
            """
        )

        # 2) player_defensive_actions (duplicados con NULL en action_type, end_x, end_y)
        conn.execute(
            """
            INSERT INTO player_defensive_actions (id, match_id, player_id, x, y, created_at, action_type, end_x, end_y, is_home)
            VALUES
                (10, 5001, 10, 30.0, 40.0, '2026-03-01', NULL, NULL, NULL, 1),
                (11, 5001, 10, 30.0, 40.0, '2026-03-02', NULL, NULL, NULL, 1),
                (12, 5001, 10, 35.0, 45.0, '2026-03-01', 'tackle', NULL, NULL, 1),
                (13, 5001, 10, 35.0, 45.0, '2026-03-02', 'tackle', NULL, NULL, 1),
                (14, 5001, 10, 35.0, 45.0, '2026-03-01', 'clearance', 60.0, 50.0, 1),
                (15, 5001, 10, 35.0, 45.0, '2026-03-02', 'clearance', 60.0, 50.0, 1)
            """
        )

        # 3) player_dribbles (duplicado exacto + distinto is_successful)
        conn.execute(
            """
            INSERT INTO player_dribbles (id, match_id, player_id, x, y, is_successful, created_at)
            VALUES
                (20, 5001, 10, 70.0, 20.0, 1, '2026-03-01'),
                (21, 5001, 10, 70.0, 20.0, 1, '2026-03-02'),
                (22, 5001, 10, 70.0, 20.0, 0, '2026-03-02')
            """
        )

        # Aplicar Migracion 030 via runner oficial
        run_migrations(conn, MIGRATIONS_DIR)

        max_ver = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        assert max_ver >= 30
        assert conn.execute("SELECT 1 FROM schema_version WHERE version = 30").fetchone() is not None

        # Verificar conservacion exacta de MIN(id) tras deduplicacion
        pbc_ids = [r[0] for r in conn.execute("SELECT id FROM player_ball_carries ORDER BY id").fetchall()]
        assert pbc_ids == [1, 3]

        pda_ids = [r[0] for r in conn.execute("SELECT id FROM player_defensive_actions ORDER BY id").fetchall()]
        assert pda_ids == [10, 12, 14]

        pdrib_ids = [r[0] for r in conn.execute("SELECT id FROM player_dribbles ORDER BY id").fetchall()]
        assert pdrib_ids == [20, 22]

        # Verificar retiro de 9 indices redundantes (DB-09)
        all_indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
        }
        dropped_indexes = {
            "idx_unique_player_pass",
            "idx_player_passes_match",
            "idx_player_ball_carries_player",
            "idx_pms_match",
            "idx_pms_player",
            "idx_mps_match",
            "idx_fmts_event_id",
            "idx_player_heatmap_lookup",
            "idx_teams_flashscore_id",
        }
        assert dropped_indexes.isdisjoint(all_indexes)

        # Verificar creacion de 3 indices UNIQUE (DB-04) + 7 indices compuestos (DB-10)
        required_indexes = {
            "idx_unique_player_ball_carries",
            "idx_unique_player_defensive_actions",
            "idx_unique_player_dribbles",
            "idx_matches_season_status",
            "idx_matches_season_referee",
            "idx_tmm_season_tourn_match",
            "idx_pda_match_player",
            "idx_pbc_match_player",
            "idx_pdrib_match_player",
            "idx_player_shots_season_match",
        }
        assert required_indexes.issubset(all_indexes)

        # Verificar deprecacion de 4 objetos muertos (DB-13) y preservacion de player_market_values
        objects = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        assert {"player_heatmap", "transfer_history", "vw_team_metrics", "vw_fuerza_ataque_xg90"}.isdisjoint(objects)
        assert "player_market_values" in objects

        # Idempotencia en segunda corrida
        run_migrations(conn, MIGRATIONS_DIR)
        assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == max_ver
    finally:
        conn.close()


# =============================================================================
# 2. Blindaje spatial.py: INSERT OR IGNORE frente a UNIQUE (incluyendo NULLs)
# =============================================================================


class _FakeSpatialApiClient:
    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = 0

    def get_player_rating_breakdown(self, match_id: int, player_id: int) -> dict:
        self.calls += 1
        return self.payload


def test_spatial_insert_or_ignore_rejects_duplicates_including_nulls():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_minimal_entities(conn)
        conn.execute(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, sofascore_rating, scraped_at)
            VALUES (10, 5001, 100, 90, 7.2, '2026-03-01')
            """
        )

        # Payload con duplicados internos y campos NULL en action_type / end_x / end_y
        payload = {
            "passes": [],
            "defensive": [
                # action_type=None, end_x=None, end_y=None (repetido 2 veces en el mismo payload)
                {"playerCoordinates": {"x": 31.5, "y": 42.0}, "eventActionType": None, "isHome": True, "passEndCoordinates": {}},
                {"playerCoordinates": {"x": 31.5, "y": 42.0}, "eventActionType": None, "isHome": True, "passEndCoordinates": {}},
                # action_type='tackle', end_x=None, end_y=None
                {"playerCoordinates": {"x": 44.0, "y": 51.0}, "eventActionType": "tackle", "isHome": True, "passEndCoordinates": {}},
                # action_type='clearance' con destino poblado
                {"playerCoordinates": {"x": 20.0, "y": 50.0}, "eventActionType": "clearance", "isHome": True, "passEndCoordinates": {"x": 55.0, "y": 60.0}},
            ],
            "dribbles": [
                {"playerCoordinates": {"x": 72.0, "y": 25.0}, "outcome": "Successful"},
                {"playerCoordinates": {"x": 72.0, "y": 25.0}, "outcome": "Successful"},
            ],
            "ball-carries": [
                {"playerCoordinates": {"x": 50.0, "y": 50.0}, "passEndCoordinates": {"x": 65.0, "y": 55.0}, "isHome": True},
                {"playerCoordinates": {"x": 50.0, "y": 50.0}, "passEndCoordinates": {"x": 65.0, "y": 55.0}, "isHome": True},
            ],
        }
        fake_client = _FakeSpatialApiClient(payload)
        matches = [{"match_id": 5001, "season_id": config.SEASON_ID, "status": "played"}]

        # Ejecutar dos veces seguidas (p. ej. reintento por partido sin spatial_match flag)
        with patch("scraper.sources.spatial.time.sleep", return_value=None):
            scrape_and_store_spatial_events(conn, fake_client, matches)
            scrape_and_store_spatial_events(conn, fake_client, matches)

        assert fake_client.calls == 2
        assert conn.execute("SELECT COUNT(*) FROM player_defensive_actions").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM player_dribbles").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM player_ball_carries").fetchone()[0] == 1
    finally:
        conn.close()


# =============================================================================
# 3. Saneamiento offline scripts/clean_db_audit_s1a.py (DB-02, DB-05, DB-07, DB-01)
# =============================================================================


def test_clean_db02_flashscore_corrupt_all_rows_and_idempotency():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_minimal_entities(conn)

        # Partido con goles (16280843: 2-1) con fila ALL corrupta en 0.0
        conn.execute(
            """
            INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, home_score, away_score, status, season_id, scraped_at)
            VALUES
                (16280843, 100, 200, '2026-04-01', 5, 2, 1, 'played', 88529, '2026-04-01'),
                (16280845, 100, 200, '2026-04-08', 6, 0, 0, 'played', 88529, '2026-04-08')
            """
        )
        conn.execute(
            """
            INSERT INTO flashscore_match_team_stats
                (match_id, flashscore_event_id, team_id, flashscore_team_id, period, xg, xgot, xgot_faced, goals_conceded, goals_prevented, saves)
            VALUES
                (16280843, 'ev1', 100, 'fs100', 'ALL', 0.0, 0.0, 0.0, 0, 0.0, 0),
                (16280843, 'ev1', 200, 'fs200', 'ALL', 0.0, 0.0, 0.0, 0, 0.0, 0),
                -- 0-0 legitimo: NO debe tocarse
                (16280845, 'ev2', 100, 'fs100', 'ALL', 0.0, 0.0, 0.0, 0, 0.0, 0),
                -- Partido con datos reales: NO debe tocarse
                (5001, 'ev3', 100, 'fs100', 'ALL', 1.45, 1.20, 0.80, 1, -0.20, 3)
            """
        )

        res1 = clean_corrupt_flashscore_stats(conn)
        assert res1["rows_matched"] == 2
        assert res1["rows_updated"] == 2
        assert res1["affected_matches"] == [16280843]

        corrupt_rows = conn.execute(
            "SELECT xg, xgot, xgot_faced, goals_conceded, goals_prevented, saves FROM flashscore_match_team_stats WHERE match_id = 16280843"
        ).fetchall()
        for r in corrupt_rows:
            assert all(r[c] is None for c in CORRUPT_ZERO_NULLIFY_COLUMNS)

        # Partido 0-0 preservado
        draw_row = conn.execute(
            "SELECT xg, saves FROM flashscore_match_team_stats WHERE match_id = 16280845"
        ).fetchone()
        assert draw_row["xg"] == 0.0 and draw_row["saves"] == 0

        # Idempotencia
        res2 = clean_corrupt_flashscore_stats(conn)
        assert res2["rows_matched"] == 0
        assert res2["rows_updated"] == 0
    finally:
        conn.close()


def test_clean_db05_ghost_duplicate_players_safety_and_priority():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_minimal_entities(conn)

        # Grupo 1: hermano activo + fantasma con acento distinto y misma DOB -> borrar fantasma 102
        conn.execute(
            """
            INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
            VALUES
                (101, 100, 'César Inga', '2002-04-30', 'D', 176, '2026-01-01'),
                (102, 100, 'Cesar Inga', '2002-04-30', 'D', NULL, '2026-01-01')
            """
        )
        conn.execute(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at)
            VALUES (101, 5001, 100, 90, '2026-03-01')
            """
        )

        # Grupo 2: par 0/0 con DOB compatible -> conservar el que tiene DOB+height (202), borrar 201
        conn.execute(
            """
            INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
            VALUES
                (201, 100, 'Brayan Rivera', NULL, 'D', NULL, '2026-01-01'),
                (202, 100, 'Brayan Rivera', '2003-10-13', 'D', 180, '2026-01-01')
            """
        )

        # Grupo 3: par con DOB incompatible (>1 dia) -> conservar AMBOS
        conn.execute(
            """
            INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
            VALUES
                (301, 100, 'Carlos Pérez', '1995-06-15', 'D', 181, '2026-01-01'),
                (302, 100, 'Carlos Pérez', '2002-05-01', 'D', 179, '2026-01-01')
            """
        )

        # Grupo 4: ambos con referencias (uno en replaced_player_id) -> NO borrar ninguno
        conn.execute(
            """
            INSERT INTO players (player_id, team_id, name, date_of_birth, position, height, scraped_at)
            VALUES
                (401, 200, 'Luis Ramos', '2000-02-02', 'F', 180, '2026-01-01'),
                (402, 200, 'Luis Ramos', '2000-02-02', 'F', 180, '2026-01-01')
            """
        )
        conn.execute(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, replaced_player_id, scraped_at)
            VALUES (401, 5001, 200, 15, 402, '2026-03-01')
            """
        )

        # Materializar player_role_groups espejo (como en produccion)
        conn.execute(
            """
            INSERT INTO player_role_groups (player_id, role_group, classified_minutes)
            SELECT player_id, NULL, 0 FROM players
            """
        )

        res1 = clean_ghost_duplicate_players(conn)
        removed_ids = {r["ghost_player_id"] for r in res1["removed"]}
        assert removed_ids == {102, 201}
        assert res1["removed_count"] == 2
        assert res1["role_groups_removed"] == 2
        assert len(res1["skipped_incompatible_dob"]) == 1
        assert res1["skipped_incompatible_dob"][0]["normalized_name"] == "carlos perez"

        remaining_players = {r[0] for r in conn.execute("SELECT player_id FROM players").fetchall()}
        assert {101, 202, 301, 302, 401, 402}.issubset(remaining_players)
        assert {102, 201}.isdisjoint(remaining_players)

        remaining_prg = {r[0] for r in conn.execute("SELECT player_id FROM player_role_groups").fetchall()}
        assert {102, 201}.isdisjoint(remaining_prg)

        # Idempotencia
        res2 = clean_ghost_duplicate_players(conn)
        assert res2["removed_count"] == 0
    finally:
        conn.close()


def test_clean_db07_non_played_shots_and_idempotency():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_minimal_entities(conn)

        conn.execute(
            """
            INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, status, season_id, scraped_at)
            VALUES
                (6001, 100, 200, '2025-05-01', 10, 'postponed', 70962, '2025-05-01'),
                (6002, 100, 200, '2025-06-01', 12, 'cancelled', 70962, '2025-06-01')
            """
        )
        conn.execute(
            """
            INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, coord_x, coord_y, scraped_at)
            VALUES
                (1, 10, 5001, 88529, 1, 'goal', 'assisted', 90.0, 50.0, '2026-03-01'),
                (2, 10, 6001, 70962, 1, 'miss', 'assisted', 85.0, 45.0, '2025-05-01'),
                (3, 10, 6002, 70962, 1, 'save', 'regular', 80.0, 55.0, '2025-06-01')
            """
        )
        conn.execute(
            """
            INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at)
            VALUES
                (1, 0.35, 'v1.0-pipeline', '2026-03-01'),
                (2, 0.12, 'v1.0-pipeline', '2025-05-01'),
                (3, 0.08, 'v1.0-pipeline', '2025-06-01')
            """
        )

        res1 = clean_non_played_match_shots(conn)
        assert res1["shots_matched"] == 2
        assert res1["shots_xg_deleted"] == 2
        assert res1["shots_deleted"] == 2
        assert conn.execute("SELECT shot_id FROM player_shots").fetchall()[0][0] == 1
        assert conn.execute("SELECT shot_id FROM player_shots_xg").fetchall()[0][0] == 1

        # Idempotencia
        res2 = clean_non_played_match_shots(conn)
        assert res2["shots_matched"] == 0
        assert res2["shots_deleted"] == 0
    finally:
        conn.close()


def test_db01_offline_orphan_diagnosis_read_only():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_minimal_entities(conn)

        # Insertar huerfano con FK desactivado temporalmente (simulando datos historicos)
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at)
            VALUES (999001, 5001, 100, 45, '2026-03-01')
            """
        )
        conn.execute(
            """
            INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_in_name, player_out_id, player_out_name, minute, extra_minute)
            VALUES (5001, 100, 999001, 'Juan Ospina', 10, 'Jugador Uno', 46, 0)
            """
        )
        conn.execute("PRAGMA foreign_keys = ON;")

        before_players = conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
        orphans = diagnose_orphan_players_offline(conn)
        after_players = conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]

        assert before_players == after_players
        assert len(orphans) == 1
        assert orphans[0]["player_id"] == 999001
        assert orphans[0]["minutes_played"] == 45
        assert orphans[0]["local_names"] == ["Juan Ospina"]
    finally:
        conn.close()


# =============================================================================
# 4. Guarda de scraper/flashscore_parser.py contra filas ALL en 0.0 con goles
# =============================================================================


def _build_flashscore_zero_payload(event_id: str = "EVZERO") -> dict:
    entries = []
    for fs_tid in ("zDuHd68m", "tSWpiWmI"):
        for type_id, val in (
            ("expected_goals", 0.0),
            ("xg_on_target", 0.0),
            ("xgot_faced", 0.0),
            ("result_against", 0),
            ("goals_prevented", 0.0),
            ("goalkeeper_saves", 0),
            ("ball_possession", 50.0),
        ):
            entries.append(
                {
                    "eventStageId": 74,  # ALL
                    "teamId": fs_tid,
                    "typeId": type_id,
                    "rawValue": val,
                }
            )
    return {"eventId": event_id, "entries": entries}


def test_flashscore_parser_guard_nullifies_corrupt_all_rows_when_match_has_goals():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        conn.execute(
            "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (63760, 'Cusco FC', 'Cusco', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (2311, 'Alianza Lima', 'Alianza', '2026-01-01')"
        )
        # Partido con goles (2-1) y partido 0-0
        conn.execute(
            """
            INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, home_score, away_score, status, season_id, scraped_at)
            VALUES
                (7001, 63760, 2311, '2026-05-01', 10, 2, 1, 'played', 88529, '2026-05-01'),
                (7002, 63760, 2311, '2026-05-08', 11, 0, 0, 'played', 88529, '2026-05-08')
            """
        )

        raw = _build_flashscore_zero_payload("EV_GOALS")

        # 1) parse + save en partido con goles -> 6 columnas convertidas a None/NULL
        saved = process_and_save_flashscore_stats(
            db_conn=conn,
            raw_data=raw,
            match_id=7001,
            flashscore_event_id="EV_GOALS",
        )
        assert len(saved) == 2
        for row in saved:
            for col in CORRUPT_ZERO_NULLIFY_COLUMNS:
                assert row[col] is None

        db_rows = conn.execute(
            "SELECT xg, xgot, xgot_faced, goals_conceded, goals_prevented, saves FROM flashscore_match_team_stats WHERE match_id = 7001"
        ).fetchall()
        assert len(db_rows) == 2
        for r in db_rows:
            assert all(r[col] is None for col in CORRUPT_ZERO_NULLIFY_COLUMNS)

        # 2) Tambien protege insert_flashscore_team_stats si se parseo sin db_conn
        parsed_offline = parse_flashscore_team_stats(
            raw_data=_build_flashscore_zero_payload("EV_DIRECT"),
            match_id=7001,
            flashscore_event_id="EV_DIRECT",
            db_conn=None,
        )
        assert parsed_offline[0]["xg"] == 0.0  # sin db_conn no conoce el marcador
        insert_flashscore_team_stats(conn, parsed_offline)
        direct_row = conn.execute(
            "SELECT xg, xgot, xgot_faced, goals_conceded, goals_prevented, saves FROM flashscore_match_team_stats WHERE flashscore_event_id = 'EV_DIRECT' LIMIT 1"
        ).fetchone()
        assert all(direct_row[col] is None for col in CORRUPT_ZERO_NULLIFY_COLUMNS)

        # 3) Partido 0-0 -> NO anula ceros legitimos
        saved_draw = process_and_save_flashscore_stats(
            db_conn=conn,
            raw_data=_build_flashscore_zero_payload("EV_DRAW"),
            match_id=7002,
            flashscore_event_id="EV_DRAW",
        )
        assert saved_draw[0]["xg"] == 0.0
        assert saved_draw[0]["saves"] == 0

        # 4) Fila con datos reales en partido con goles -> intacta
        valid_row = {c: None for c in ALL_STAT_COLUMNS}
        valid_row.update(
            {
                "match_id": 7001,
                "flashscore_event_id": "EV_VALID",
                "team_id": 63760,
                "flashscore_team_id": "zDuHd68m",
                "period": "ALL",
                "xg": 1.32,
                "xgot": 0.95,
                "xgot_faced": 0.60,
                "goals_conceded": 1,
                "goals_prevented": -0.40,
                "saves": 2,
            }
        )
        checked = sanitize_corrupt_all_rows(conn, [valid_row])
        assert checked[0]["xg"] == pytest.approx(1.32)
        assert checked[0]["saves"] == 2
    finally:
        conn.close()
