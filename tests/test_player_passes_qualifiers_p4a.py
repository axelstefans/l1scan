"""Offline unit tests for Sub-phase P4A (Backend exposure of player_passes qualifiers).

All tests run on in-memory SQLite (:memory:) with zero network calls and zero
writes to liga1.db. Verifies:
  1. Repository (`player_repo.get_player_passes`) and HTTP endpoints
     (`/api/v1/players/{id}/passes` and `/api/players/{id}/passes`) expose
     `event_action_type`, `is_key_pass`, `is_assist`, and `is_long_ball`
     with exact `True`/`False` and `'pass'`/`'cross'` values on backfilled rows
     (including combined cross + key pass + assist + long ball).
  2. Pre-existing unbackfilled rows (`NULL` in DB) strictly return `None`
     (`null` in JSON) rather than coercing `NULL` to `False`.
  3. Backward compatibility on pre-Migration-032 databases (migrations up to
     `031` only): repository and endpoint return HTTP 200 with `None` in all
     4 qualifier fields without error.
"""

from __future__ import annotations

import glob
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app
from api.repositories import player_repo
from scraper.db import run_migrations

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MIGRATIONS_DIR = os.path.join(PROJECT_ROOT, "migrations")

SEASON_ID = 88529
MATCH_1_ID = 16281109
MATCH_2_ID = 16281110
PLAYER_ID = 1090720
QUALIFIER_KEYS = ("event_action_type", "is_key_pass", "is_assist", "is_long_ball")

client = TestClient(app)


def _new_memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn


def _apply_migrations_up_to(conn: sqlite3.Connection, max_version: int) -> None:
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


def _seed_player_and_matches(conn: sqlite3.Connection) -> None:
    team_cols = {r[1] for r in conn.execute("PRAGMA table_info(teams)").fetchall()}
    if "primary_color" not in team_cols:
        conn.execute("ALTER TABLE teams ADD COLUMN primary_color TEXT")
    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (?, ?, ?, '2026-01-01')",
        [
            (2311, "Alianza Lima", "ALI"),
            (33895, "Sport Huancayo", "SHU"),
        ],
    )
    conn.execute(
        "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
        "VALUES (?, 2311, 'Marco Huaman', 'D', 'Defender', '2026-01-01')",
        (PLAYER_ID,),
    )
    conn.executemany(
        "INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, home_score, away_score, status, season_id, scraped_at) "
        "VALUES (?, 2311, 33895, ?, ?, 2, 1, 'played', ?, '2026-07-20')",
        [
            (MATCH_1_ID, "2026-07-20T00:00:00", 1, SEASON_ID),
            (MATCH_2_ID, "2026-07-27T00:00:00", 2, SEASON_ID),
        ],
    )


@contextmanager
def _override_db(conn: sqlite3.Connection) -> Iterator[None]:
    previous = app.dependency_overrides.get(get_db)

    def _yield_conn():
        yield conn

    app.dependency_overrides[get_db] = _yield_conn
    try:
        yield
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous


def test_passes_qualifiers_repo_and_endpoint_with_migration_032():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_player_and_matches(conn)

        # Populated rows covering combined cross+KP+assist+long_ball, regular passes,
        # inaccurate cross, omitted event_action_type, and pre-existing NULL rows.
        conn.executemany(
            """
            INSERT INTO player_passes (
                id, match_id, player_id, x_start, y_start, x_end, y_end,
                is_successful, created_at,
                event_action_type, is_key_pass, is_assist, is_long_ball
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                # 1: Combined cross + key pass + assist + long ball
                (1, MATCH_1_ID, PLAYER_ID, 76.2, 12.4, 92.8, 48.5, 1, "2026-07-21T00:00:01", "cross", 1, 1, 1),
                # 2: Key pass only (non-assist, non-long-ball)
                (2, MATCH_1_ID, PLAYER_ID, 71.0, 24.5, 85.2, 38.0, 1, "2026-07-21T00:00:02", "pass", 1, 0, 0),
                # 3: Regular accurate pass (all bool flags explicitly 0)
                (3, MATCH_1_ID, PLAYER_ID, 40.0, 50.0, 55.0, 48.0, 1, "2026-07-21T00:00:03", "pass", 0, 0, 0),
                # 4: Unsuccessful cross + long ball
                (4, MATCH_1_ID, PLAYER_ID, 68.0, 8.5, 91.5, 54.0, 0, "2026-07-21T00:00:04", "cross", 0, 0, 1),
                # 5: Backfilled pass with NULL event_action_type and explicit 0 flags
                (5, MATCH_1_ID, PLAYER_ID, 45.0, 50.0, None, None, 0, "2026-07-21T00:00:05", None, 0, 0, 0),
                # 6: Pre-existing unbackfilled row (all 4 qualifiers NULL)
                (6, MATCH_1_ID, PLAYER_ID, 30.0, 40.0, 48.0, 42.0, 1, "2026-07-21T00:00:06", None, None, None, None),
                # 7: Separate match row (unbackfilled NULL) to verify match_id filter
                (7, MATCH_2_ID, PLAYER_ID, 52.0, 35.0, 64.0, 39.0, 1, "2026-07-28T00:00:01", None, None, None, None),
            ],
        )

        expected = {
            1: ("cross", True, True, True, True),
            2: ("pass", True, False, False, True),
            3: ("pass", False, False, False, True),
            4: ("cross", False, False, True, False),
            5: (None, False, False, False, False),
            6: (None, None, None, None, True),
            7: (None, None, None, None, True),
        }

        def _assert_rows(items, expected_ids):
            assert [p["id"] for p in items] == expected_ids
            for item in items:
                exp_action, exp_kp, exp_assist, exp_lb, exp_succ = expected[item["id"]]
                assert item["event_action_type"] == exp_action
                assert item["is_key_pass"] is exp_kp
                assert item["is_assist"] is exp_assist
                assert item["is_long_ball"] is exp_lb
                assert item["is_successful"] is exp_succ

        # 1. Direct repository check (all matches + match_id filter)
        repo_all = player_repo.get_player_passes(conn, PLAYER_ID)
        _assert_rows(repo_all, [1, 2, 3, 4, 5, 6, 7])

        repo_m1 = player_repo.get_player_passes(conn, PLAYER_ID, match_id=MATCH_1_ID)
        _assert_rows(repo_m1, [1, 2, 3, 4, 5, 6])

        # 2. HTTP endpoint checks (/api/v1 and /api prefixes, with and without match_id)
        with _override_db(conn):
            for base_url in (f"/api/v1/players/{PLAYER_ID}/passes", f"/api/players/{PLAYER_ID}/passes"):
                resp = client.get(base_url)
                assert resp.status_code == 200
                _assert_rows(resp.json(), [1, 2, 3, 4, 5, 6, 7])

                resp_m1 = client.get(f"{base_url}?match_id={MATCH_1_ID}")
                assert resp_m1.status_code == 200
                _assert_rows(resp_m1.json(), [1, 2, 3, 4, 5, 6])

                resp_m2 = client.get(f"{base_url}?match_id={MATCH_2_ID}")
                assert resp_m2.status_code == 200
                _assert_rows(resp_m2.json(), [7])
    finally:
        conn.close()


def test_passes_endpoint_compatible_before_migration_032():
    conn = _new_memory_conn()
    try:
        _apply_migrations_up_to(conn, 31)
        _seed_player_and_matches(conn)

        cols = {r[1] for r in conn.execute("PRAGMA table_info(player_passes)").fetchall()}
        assert cols.isdisjoint(QUALIFIER_KEYS)

        conn.executemany(
            """
            INSERT INTO player_passes (
                id, match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (101, MATCH_1_ID, PLAYER_ID, 42.0, 51.0, 60.0, 49.0, 1, "2026-07-21T00:00:01"),
                (102, MATCH_1_ID, PLAYER_ID, 60.0, 49.0, 82.0, 35.0, 0, "2026-07-21T00:00:02"),
            ],
        )

        # Direct repository check
        repo_rows = player_repo.get_player_passes(conn, PLAYER_ID)
        assert [r["id"] for r in repo_rows] == [101, 102]
        assert [r["is_successful"] for r in repo_rows] == [True, False]
        for row in repo_rows:
            for key in QUALIFIER_KEYS:
                assert key in row
                assert row[key] is None

        # HTTP endpoint check under both /api/v1 and /api prefixes
        with _override_db(conn):
            for url in (f"/api/v1/players/{PLAYER_ID}/passes", f"/api/players/{PLAYER_ID}/passes"):
                resp = client.get(url)
                assert resp.status_code == 200
                payload = resp.json()
                assert [p["id"] for p in payload] == [101, 102]
                assert payload[0]["is_successful"] is True
                assert payload[1]["is_successful"] is False
                for item in payload:
                    for key in QUALIFIER_KEYS:
                        assert key in item
                        assert item[key] is None
    finally:
        conn.close()
