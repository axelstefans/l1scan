"""100% offline unit tests for Sub-phase P3 (Pass Qualifiers: Migration 032,
spatial.py parser, and scripts/backfill_pass_qualifiers.py).

All tests run on in-memory SQLite (:memory:) with zero network calls and zero
writes to liga1.db. Fixture derived from Marco Huaman (16281109 / 1090720):
  65 passes = 62 'pass' + 3 'cross' (56 accurate, 9 inaccurate)
  1 is_assist, 2 is_key_pass, 3 is_long_ball, including 1 pass combining
  cross + keypass + isAssist + isLongBall.
"""

from __future__ import annotations

import glob
import os
import sqlite3
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from scraper import config
from scraper.db import run_migrations
from scraper.sources.spatial import (
    extract_pass_qualifiers,
    scrape_and_store_spatial_events,
)
from scripts.backfill_pass_qualifiers import (
    has_qualifier_columns,
    match_and_update_player_passes,
    parse_args,
    run_backfill,
    run_dry_run,
    select_pending_pairs,
)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MIGRATIONS_DIR = os.path.join(PROJECT_ROOT, "migrations")

MARCO_MATCH_ID = 16281109
MARCO_PLAYER_ID = 1090720


def _new_memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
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


def _seed_marco_match(conn: sqlite3.Connection) -> None:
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
        (MARCO_PLAYER_ID,),
    )
    conn.execute(
        "INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, home_score, away_score, status, season_id, scraped_at) "
        "VALUES (?, 2311, 33895, '2026-07-20T00:00:00', 1, 2, 1, 'played', ?, '2026-07-20')",
        (MARCO_MATCH_ID, config.SEASON_ID),
    )
    conn.execute(
        """
        INSERT INTO player_match_stats (
            player_id, match_id, team_id, minutes_played, sofascore_rating,
            assists, key_passes, total_passes, accurate_passes,
            total_crosses, accurate_crosses, total_long_balls, accurate_long_balls, scraped_at
        ) VALUES (?, ?, 2311, 90, 7.1, 1, 3, 62, 55, 3, 1, 2, 1, '2026-07-20')
        """,
        (MARCO_PLAYER_ID, MARCO_MATCH_ID),
    )


def _build_marco_huaman_65_passes() -> List[Dict[str, Any]]:
    """
    Synthetic Sofascore passes[] fixture matching Marco Huaman (16281109 / 1090720):
      - 65 total = 62 'pass' + 3 'cross'
      - 56 accurate (55 pass + 1 cross), 9 inaccurate (7 pass + 2 cross)
      - 1 is_assist, 2 is_key_pass, 3 is_long_ball
      - Pass #0 combines cross + keypass + isAssist + isLongBall
      - Absent isAssist / isLongBall keys represent real Sofascore omissions
    """
    passes: List[Dict[str, Any]] = []

    # 0: Combined cross + keypass + isAssist + isLongBall (accurate cross #1)
    passes.append(
        {
            "playerCoordinates": {"x": 76.2, "y": 12.4},
            "passEndCoordinates": {"x": 92.8, "y": 48.5},
            "outcome": "Successful",
            "eventActionType": "cross",
            "keypass": True,
            "isAssist": True,
            "isLongBall": True,
        }
    )
    # 1: Key pass (non-assist, isAssist/isLongBall omitted) -> accurate pass #1
    passes.append(
        {
            "playerCoordinates": {"x": 71.0, "y": 24.5},
            "passEndCoordinates": {"x": 85.2, "y": 38.0},
            "outcome": "Successful",
            "eventActionType": "pass",
            "keypass": True,
        }
    )
    # 2-3: 2 long balls (1 accurate, 1 inaccurate; isAssist omitted) -> pass #2, #3
    passes.append(
        {
            "playerCoordinates": {"x": 34.5, "y": 18.2},
            "passEndCoordinates": {"x": 74.0, "y": 65.5},
            "outcome": "Successful",
            "eventActionType": "pass",
            "keypass": False,
            "isLongBall": True,
        }
    )
    passes.append(
        {
            "playerCoordinates": {"x": 38.1, "y": 21.0},
            "passEndCoordinates": {"x": 78.4, "y": 72.1},
            "outcome": "Unsuccessful",
            "eventActionType": "pass",
            "keypass": False,
            "isLongBall": True,
        }
    )
    # 4-5: 2 inaccurate crosses (isAssist/isLongBall omitted) -> cross #2, #3
    for i in range(2):
        passes.append(
            {
                "playerCoordinates": {"x": 82.0 + i, "y": 8.5 + i},
                "passEndCoordinates": {"x": 91.5 + i, "y": 54.0 + i},
                "outcome": "Unsuccessful",
                "eventActionType": "cross",
                "keypass": False,
            }
        )
    # 6-58: 53 accurate regular passes (total accurate passes = 1 + 1 + 53 = 55)
    for i in range(53):
        item: Dict[str, Any] = {
            "playerCoordinates": {"x": round(20.0 + (i % 10) * 5.1, 1), "y": round(10.0 + (i // 10) * 12.3, 1)},
            "passEndCoordinates": {"x": round(26.0 + (i % 10) * 5.1, 1), "y": round(15.0 + (i // 10) * 12.3, 1)},
            "outcome": "Successful",
            "eventActionType": "pass",
            "keypass": False,
        }
        if i % 3 == 0:
            item["isAssist"] = False
            item["isLongBall"] = False
        passes.append(item)
    # 59-64: 6 inaccurate regular passes (total inaccurate passes = 1 + 6 = 7)
    for i in range(6):
        passes.append(
            {
                "playerCoordinates": {"x": round(55.0 + i * 2.5, 1), "y": round(22.0 + i * 4.0, 1)},
                "passEndCoordinates": {"x": round(70.0 + i * 2.5, 1), "y": round(30.0 + i * 4.0, 1)},
                "outcome": "Unsuccessful",
                "eventActionType": "pass",
                "keypass": False,
            }
        )

    assert len(passes) == 65
    return passes


class _FakeClient:
    def __init__(self, payloads: Dict[tuple, Any]):
        self.payloads = payloads
        self.calls: List[tuple] = []
        self.closed = False

    def get_player_rating_breakdown(self, match_id: int, player_id: int) -> Any:
        self.calls.append((match_id, player_id))
        return self.payloads.get((match_id, player_id))

    def close(self) -> None:
        self.closed = True


# =============================================================================
# 1. Migration 032: additive columns, NULL preservation, partial index
# =============================================================================


def test_migration_032_adds_nullable_columns_preserves_nulls_and_partial_index():
    conn = _new_memory_conn()
    try:
        _apply_migrations_up_to(conn, 31)
        assert not has_qualifier_columns(conn)
        _seed_marco_match(conn)

        # Pre-existing row prior to migration 032
        conn.execute(
            """
            INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
            VALUES (?, ?, 42.0, 51.0, 60.0, 49.0, 1, '2026-07-21T00:00:00')
            """,
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        )

        run_migrations(conn, MIGRATIONS_DIR)
        assert has_qualifier_columns(conn)
        max_v = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        v32 = conn.execute("SELECT version FROM schema_version WHERE version = 32").fetchone()
        assert max_v >= 32
        assert v32 is not None

        row = conn.execute(
            "SELECT event_action_type, is_key_pass, is_assist, is_long_ball FROM player_passes"
        ).fetchone()
        assert row["event_action_type"] is None
        assert row["is_key_pass"] is None
        assert row["is_assist"] is None
        assert row["is_long_ball"] is None

        idx_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = 'idx_player_passes_player_chances'"
        ).fetchone()
        assert idx_sql is not None
        assert "WHERE is_key_pass = 1 OR is_assist = 1" in idx_sql["sql"]

        # Idempotent re-run
        run_migrations(conn, MIGRATIONS_DIR)
        assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == max_v
    finally:
        conn.close()


# =============================================================================
# 2. spatial.py parser extraction on Marco Huaman 65-pass fixture
# =============================================================================


def test_spatial_parser_extracts_all_four_qualifiers_from_marco_huaman_fixture():
    # Direct helper check for absent keys and normalization
    assert extract_pass_qualifiers({"eventActionType": "Cross", "keypass": True, "isAssist": True, "isLongBall": True}) == (
        "cross",
        1,
        1,
        1,
    )
    assert extract_pass_qualifiers({"eventActionType": "pass", "keypass": False}) == ("pass", 0, 0, 0)
    assert extract_pass_qualifiers({"keypass": True}) == (None, 1, 0, 0)

    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_marco_match(conn)
        fixture_passes = _build_marco_huaman_65_passes()
        client = _FakeClient({(MARCO_MATCH_ID, MARCO_PLAYER_ID): {"passes": fixture_passes}})
        matches = [{"match_id": MARCO_MATCH_ID, "season_id": config.SEASON_ID, "status": "played"}]

        with patch("scraper.sources.spatial.time.sleep", return_value=None):
            scrape_and_store_spatial_events(conn, client, matches)

        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN is_successful = 1 THEN 1 ELSE 0 END) AS accurate,
                SUM(CASE WHEN is_successful = 0 THEN 1 ELSE 0 END) AS inaccurate,
                SUM(CASE WHEN event_action_type = 'pass' THEN 1 ELSE 0 END) AS cnt_pass,
                SUM(CASE WHEN event_action_type = 'cross' THEN 1 ELSE 0 END) AS cnt_cross,
                SUM(is_assist) AS cnt_assist,
                SUM(is_key_pass) AS cnt_kp,
                SUM(is_long_ball) AS cnt_lb
            FROM player_passes
            WHERE match_id = ? AND player_id = ?
            """,
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        ).fetchone()
        assert dict(agg) == {
            "total": 65,
            "accurate": 56,
            "inaccurate": 9,
            "cnt_pass": 62,
            "cnt_cross": 3,
            "cnt_assist": 1,
            "cnt_kp": 2,
            "cnt_lb": 3,
        }

        combined = conn.execute(
            """
            SELECT event_action_type, is_key_pass, is_assist, is_long_ball, is_successful
            FROM player_passes
            WHERE match_id = ? AND player_id = ? AND is_assist = 1
            """,
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        ).fetchone()
        assert dict(combined) == {
            "event_action_type": "cross",
            "is_key_pass": 1,
            "is_assist": 1,
            "is_long_ball": 1,
            "is_successful": 1,
        }
    finally:
        conn.close()


# =============================================================================
# 3. Backfill idempotency, preservation of existing/derived columns & resumption
# =============================================================================


def test_backfill_idempotent_update_preserves_existing_and_derived_columns():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_marco_match(conn)

        # Simulate a derived column (e.g. xt_value) to guarantee UPDATE-only never drops/alters it
        conn.execute("ALTER TABLE player_passes ADD COLUMN xt_value REAL DEFAULT NULL")

        fixture_passes = _build_marco_huaman_65_passes()
        for idx, p in enumerate(fixture_passes):
            sc = p["playerCoordinates"]
            ec = p["passEndCoordinates"]
            is_succ = 1 if p["outcome"] == "Successful" else 0
            conn.execute(
                """
                INSERT INTO player_passes
                    (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at, xt_value)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    MARCO_MATCH_ID,
                    MARCO_PLAYER_ID,
                    sc["x"],
                    sc["y"],
                    ec["x"],
                    ec["y"],
                    is_succ,
                    f"2026-07-21T00:00:{idx:02d}",
                    round(0.01 * (idx + 1), 4),
                ),
            )

        before_snapshot = [
            dict(r)
            for r in conn.execute(
                "SELECT id, x_start, y_start, x_end, y_end, is_successful, created_at, xt_value "
                "FROM player_passes ORDER BY id ASC"
            ).fetchall()
        ]
        assert len(before_snapshot) == 65
        assert len(select_pending_pairs(conn, season_id=config.SEASON_ID, scope="chances")) == 1

        # First backfill run
        s1 = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, fixture_passes, dry_run=False)
        assert s1["db_rows"] == 65
        assert s1["matched"] == 65
        assert s1["updated"] == 65
        assert s1["unmatched_api"] == 0
        assert s1["unmatched_db"] == 0
        assert s1["resynced"] is False
        assert s1["rows_resynced"] == 0

        # Resumption skips already-backfilled pair automatically
        assert select_pending_pairs(conn, season_id=config.SEASON_ID, scope="chances") == []

        # Second run is 100% idempotent (0 rows rewritten, 0 duplicates)
        s2 = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, fixture_passes, dry_run=False)
        assert s2["matched"] == 65
        assert s2["updated"] == 0
        assert s2["unchanged"] == 65
        assert s2["resynced"] is False
        assert s2["rows_resynced"] == 0

        after_snapshot = [
            dict(r)
            for r in conn.execute(
                "SELECT id, x_start, y_start, x_end, y_end, is_successful, created_at, xt_value "
                "FROM player_passes ORDER BY id ASC"
            ).fetchall()
        ]
        assert after_snapshot == before_snapshot

        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN event_action_type = 'pass' THEN 1 ELSE 0 END) AS cnt_pass,
                SUM(CASE WHEN event_action_type = 'cross' THEN 1 ELSE 0 END) AS cnt_cross,
                SUM(is_assist) AS cnt_assist,
                SUM(is_key_pass) AS cnt_kp,
                SUM(is_long_ball) AS cnt_lb
            FROM player_passes
            WHERE match_id = ? AND player_id = ?
            """,
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        ).fetchone()
        assert dict(agg) == {
            "total": 65,
            "cnt_pass": 62,
            "cnt_cross": 3,
            "cnt_assist": 1,
            "cnt_kp": 2,
            "cnt_lb": 3,
        }
    finally:
        conn.close()


# =============================================================================
# 4. Exact matching: duplicate coords, NULL end coords, float drift & omitted action
# =============================================================================


def test_backfill_exact_matching_duplicates_null_ends_and_omitted_action():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_marco_match(conn)

        # Two identical passes with NULL end coords (allowed by SQLite UNIQUE since NULL != NULL)
        # + one normal pass with slight float drift (< 0.01) -> exact 3-to-3 match stays UPDATE-only
        conn.executemany(
            """
            INSERT INTO player_passes (id, match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '2026-07-21')
            """,
            [
                (10, MARCO_MATCH_ID, MARCO_PLAYER_ID, 45.0, 50.0, None, None, 0),
                (11, MARCO_MATCH_ID, MARCO_PLAYER_ID, 45.0, 50.0, None, None, 0),
                (12, MARCO_MATCH_ID, MARCO_PLAYER_ID, 60.004, 30.0, 75.0, 40.0, 1),
            ],
        )

        api_passes = [
            # First duplicate -> matched to id=10 (omits eventActionType to verify NULL-action resumption!)
            {"playerCoordinates": {"x": 45.0, "y": 50.0}, "passEndCoordinates": {}, "outcome": "Unsuccessful", "keypass": False},
            # Second duplicate -> matched to id=11 (cross + long ball)
            {"playerCoordinates": {"x": 45.0, "y": 50.0}, "passEndCoordinates": {}, "outcome": "Unsuccessful", "eventActionType": "cross", "keypass": False, "isLongBall": True},
            # Slight float drift < 0.01 -> matched to id=12 in Pass 2
            {"playerCoordinates": {"x": 60.0, "y": 30.0}, "passEndCoordinates": {"x": 75.0, "y": 40.0}, "outcome": "Successful", "eventActionType": "pass", "keypass": True},
        ]

        stats = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, api_passes, dry_run=False)
        assert stats["matched"] == 3
        assert stats["updated"] == 3
        assert stats["unmatched_api"] == 0
        assert stats["unmatched_db"] == 0
        assert stats["resynced"] is False
        assert stats["rows_resynced"] == 0

        rows = {
            r["id"]: dict(r)
            for r in conn.execute(
                "SELECT id, event_action_type, is_key_pass, is_assist, is_long_ball FROM player_passes ORDER BY id"
            ).fetchall()
        }
        assert list(rows.keys()) == [10, 11, 12]
        assert (rows[10]["event_action_type"], rows[10]["is_key_pass"], rows[10]["is_assist"], rows[10]["is_long_ball"]) == (None, 0, 0, 0)
        assert (rows[11]["event_action_type"], rows[11]["is_key_pass"], rows[11]["is_assist"], rows[11]["is_long_ball"]) == ("cross", 0, 0, 1)
        assert (rows[12]["event_action_type"], rows[12]["is_key_pass"], rows[12]["is_assist"], rows[12]["is_long_ball"]) == ("pass", 1, 0, 0)

        # Row #10 has event_action_type=NULL but flags are 0/1 -> MUST NOT loop infinitely on resume!
        assert select_pending_pairs(conn, season_id=config.SEASON_ID, scope="all") == []
    finally:
        conn.close()


# =============================================================================
# 5. Scopes, priority ordering, early schema validation & dry-run offline safety
# =============================================================================


def test_backfill_scopes_priority_ordering_schema_guard_and_dry_run():
    conn = _new_memory_conn()
    try:
        # First verify pre-032 behavior: dry-run works safely, real run aborts BEFORE client_factory!
        _apply_migrations_up_to(conn, 31)
        _seed_marco_match(conn)
        conn.execute(
            "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) "
            "VALUES (?, ?, 40.0, 50.0, 55.0, 50.0, 1, '2026-07-21')",
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        )

        dry_args = parse_args(["--scope", "chances", "--dry-run"])
        dry_res = run_dry_run(conn, dry_args)
        assert dry_res["summary"]["schema_ready"] is False
        assert dry_res["summary"]["pending_pairs"] == 1

        factory_called = False

        def _should_not_be_called():
            nonlocal factory_called
            factory_called = True
            return _FakeClient({})

        real_args = parse_args(["--scope", "chances"])
        with pytest.raises(RuntimeError, match="migracion 032"):
            run_backfill(conn, real_args, client_factory=_should_not_be_called)
        assert factory_called is False

        # Apply migration 032 and add 3 more players to test scopes + priority ordering
        run_migrations(conn, MIGRATIONS_DIR)
        conn.executemany(
            "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
            "VALUES (?, 2311, ?, 'M', 'Midfielder', '2026-01-01')",
            [
                (100, "KeyPass Only"),
                (200, "Crosses Only"),
                (300, "No Chances"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, assists, key_passes, total_crosses, scraped_at)
            VALUES (?, ?, 2311, 90, ?, ?, ?, '2026-07-20')
            """,
            [
                (100, MARCO_MATCH_ID, 0, 2, 0),
                (200, MARCO_MATCH_ID, 0, 0, 4),
                (300, MARCO_MATCH_ID, 0, 0, 0),
            ],
        )
        for pid in (100, 200, 300):
            conn.execute(
                "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) "
                "VALUES (?, ?, 50.0, 50.0, 60.0, 50.0, 1, '2026-07-21')",
                (MARCO_MATCH_ID, pid),
            )

        # Scope counts + deterministic priority order (assists > key_passes > match_id > player_id)
        akp = select_pending_pairs(conn, season_id=config.SEASON_ID, scope="assists-kp")
        assert [p["player_id"] for p in akp] == [MARCO_PLAYER_ID, 100]

        chances = select_pending_pairs(conn, season_id=config.SEASON_ID, scope="chances")
        assert [p["player_id"] for p in chances] == [MARCO_PLAYER_ID, 100, 200]

        all_p = select_pending_pairs(conn, season_id=config.SEASON_ID, scope="all")
        assert [p["player_id"] for p in all_p] == [MARCO_PLAYER_ID, 100, 200, 300]

        # --limit & --player-id filters
        lim = select_pending_pairs(conn, season_id=config.SEASON_ID, scope="all", limit=2)
        assert [p["player_id"] for p in lim] == [MARCO_PLAYER_ID, 100]

        single = select_pending_pairs(conn, season_id=config.SEASON_ID, scope="all", match_id=MARCO_MATCH_ID, player_id=200)
        assert [p["player_id"] for p in single] == [200]

        # run_backfill with fake client processes limited batch and closes client
        fake_client = _FakeClient(
            {
                (MARCO_MATCH_ID, MARCO_PLAYER_ID): {
                    "passes": [
                        {
                            "playerCoordinates": {"x": 40.0, "y": 50.0},
                            "passEndCoordinates": {"x": 55.0, "y": 50.0},
                            "outcome": "Successful",
                            "eventActionType": "pass",
                            "keypass": True,
                            "isAssist": True,
                        }
                    ]
                }
            }
        )
        run_args = parse_args(["--scope", "chances", "--limit", "1", "--delay-min", "0", "--delay-max", "0"])
        res = run_backfill(conn, run_args, client_factory=lambda: fake_client)
        assert res["pairs_processed"] == 1
        assert res["pairs_resynced"] == 0
        assert res["rows_updated"] == 1
        assert res["rows_resynced"] == 0
        assert fake_client.closed is True
        assert [p["player_id"] for p in select_pending_pairs(conn, season_id=config.SEASON_ID, scope="chances")] == [100, 200]
    finally:
        conn.close()


# =============================================================================
# 6. Atomic resync on post-match revisions (shifted coords & count mismatches)
# =============================================================================


def _make_synthetic_passes(count: int, x_offset: float = 0.0, assists: int = 1, key_passes: int = 2) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for i in range(count):
        is_ast = i < assists
        is_kp = i < key_passes
        items.append({
            "playerCoordinates": {"x": round(10.0 + (i % 15) * 4.5 + x_offset, 2), "y": round(12.0 + (i // 15) * 14.0, 2)},
            "passEndCoordinates": {"x": round(18.0 + (i % 15) * 4.5 + x_offset, 2), "y": round(16.0 + (i // 15) * 14.0, 2)},
            "outcome": "Successful" if i % 5 != 0 else "Unsuccessful",
            "eventActionType": "cross" if is_ast else "pass",
            "keypass": is_kp,
            "isAssist": is_ast,
            "isLongBall": i % 7 == 0,
        })
    return items


def _insert_raw_passes(conn: sqlite3.Connection, match_id: int, player_id: int, passes: List[Dict[str, Any]]) -> None:
    for idx, p in enumerate(passes):
        sc, ec = p["playerCoordinates"], p["passEndCoordinates"]
        conn.execute(
            """
            INSERT INTO player_passes
                (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (match_id, player_id, sc["x"], sc["y"], ec["x"], ec["y"], 1 if p["outcome"] == "Successful" else 0, f"2026-07-21T00:00:{idx % 60:02d}"),
        )


def test_backfill_atomic_resync_on_shifted_coords_and_count_mismatches():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_marco_match(conn)
        conn.executemany(
            "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) VALUES (?, 2311, ?, 'M', 'Midfielder', '2026-01-01')",
            [(46988, "Expanded API"), (846742, "Contracted API"), (999999, "Bystander")],
        )
        conn.executemany(
            "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, assists, key_passes, total_crosses, scraped_at) VALUES (?, ?, 2311, 90, ?, ?, ?, '2026-07-20')",
            [(46988, MARCO_MATCH_ID, 1, 3, 2), (846742, MARCO_MATCH_ID, 1, 2, 2), (999999, MARCO_MATCH_ID, 0, 0, 0)],
        )

        # Case A: Same count (10 vs 10) but coords shifted > 0.01 (direct match_and_update)
        _insert_raw_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, _make_synthetic_passes(10, x_offset=0.0))
        shifted_api = _make_synthetic_passes(10, x_offset=1.5, assists=1, key_passes=3)
        st_shift = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, shifted_api, dry_run=False)
        assert st_shift["resynced"] is True
        assert st_shift["rows_resynced"] == 10
        assert st_shift["updated"] == 0
        agg_a = conn.execute(
            "SELECT COUNT(*) AS n, SUM(CASE WHEN is_key_pass IS NULL OR is_assist IS NULL OR is_long_ball IS NULL THEN 1 ELSE 0 END) AS nulls, SUM(is_assist) AS a, SUM(is_key_pass) AS kp FROM player_passes WHERE match_id = ? AND player_id = ?",
            (MARCO_MATCH_ID, MARCO_PLAYER_ID),
        ).fetchone()
        assert dict(agg_a) == {"n": 10, "nulls": 0, "a": 1, "kp": 3}

        # Case B: api=63 vs db=55 AND Case C: api=24 vs db=29 via run_backfill + bystander untouched
        _insert_raw_passes(conn, MARCO_MATCH_ID, 46988, _make_synthetic_passes(55, x_offset=0.0))
        _insert_raw_passes(conn, MARCO_MATCH_ID, 846742, _make_synthetic_passes(29, x_offset=0.0))
        _insert_raw_passes(conn, MARCO_MATCH_ID, 999999, _make_synthetic_passes(4, x_offset=0.0))
        bystander_before = [dict(r) for r in conn.execute("SELECT * FROM player_passes WHERE player_id = 999999 ORDER BY id").fetchall()]

        api_63 = _make_synthetic_passes(63, x_offset=0.4, assists=2, key_passes=4)
        api_24 = _make_synthetic_passes(24, x_offset=0.8, assists=1, key_passes=2)
        client = _FakeClient({(MARCO_MATCH_ID, 46988): {"passes": api_63}, (MARCO_MATCH_ID, 846742): {"passes": api_24}})
        args = parse_args(["--scope", "chances", "--delay-min", "0", "--delay-max", "0"])
        res = run_backfill(conn, args, client_factory=lambda: client)

        assert res["pairs_processed"] == 2
        assert res["pairs_resynced"] == 2
        assert res["rows_resynced"] == 63 + 24
        assert res["rows_updated"] == 0
        assert res["unmatched_api"] == 0
        assert res["unmatched_db"] == 0

        for pid, exp_n, exp_a, exp_kp in [(46988, 63, 2, 4), (846742, 24, 1, 2)]:
            row = conn.execute(
                "SELECT COUNT(*) AS n, SUM(CASE WHEN is_key_pass IS NULL OR is_assist IS NULL OR is_long_ball IS NULL THEN 1 ELSE 0 END) AS nulls, SUM(is_assist) AS a, SUM(is_key_pass) AS kp FROM player_passes WHERE match_id = ? AND player_id = ?",
                (MARCO_MATCH_ID, pid),
            ).fetchone()
            assert dict(row) == {"n": exp_n, "nulls": 0, "a": exp_a, "kp": exp_kp}

        # Resynced pairs must never be selected again on resume; bystander untouched
        assert select_pending_pairs(conn, season_id=config.SEASON_ID, scope="chances") == []
        bystander_after = [dict(r) for r in conn.execute("SELECT * FROM player_passes WHERE player_id = 999999 ORDER BY id").fetchall()]
        assert bystander_after == bystander_before
    finally:
        conn.close()


# =============================================================================
# 7. Safety guards: empty/None/invalid API payloads & dry-run on discrepancies
# =============================================================================


def test_backfill_empty_invalid_payload_guards_and_dry_run_on_discrepancy():
    conn = _new_memory_conn()
    try:
        run_migrations(conn, MIGRATIONS_DIR)
        _seed_marco_match(conn)
        _insert_raw_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, _make_synthetic_passes(55, x_offset=0.0))

        before = [dict(r) for r in conn.execute("SELECT * FROM player_passes ORDER BY id").fetchall()]
        assert len(before) == 55

        # Guard 1: direct empty list [] -> preserves all DB rows, 0 modifications
        st_empty = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, [], dry_run=False)
        assert st_empty["api_events"] == 0
        assert st_empty["updated"] == 0
        assert st_empty["resynced"] is False
        assert st_empty["rows_resynced"] == 0
        assert [dict(r) for r in conn.execute("SELECT * FROM player_passes ORDER BY id").fetchall()] == before

        # Guard 2: non-empty list with 0 valid coordinates -> preserves all DB rows, 0 modifications
        malformed = [{"foo": "bar"}, {"playerCoordinates": {}}, {"playerCoordinates": {"x": None, "y": 10.0}}]
        st_bad = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, malformed, dry_run=False)
        assert st_bad["api_events"] == 0
        assert st_bad["updated"] == 0
        assert st_bad["resynced"] is False
        assert st_bad["rows_resynced"] == 0
        assert [dict(r) for r in conn.execute("SELECT * FROM player_passes ORDER BY id").fetchall()] == before

        # Guard 3: run_backfill with empty passes[], None (404), and malformed payload -> never deletes
        args = parse_args(["--scope", "chances", "--delay-min", "0", "--delay-max", "0"])
        for payload in ({"passes": []}, None, {"passes": malformed}):
            res = run_backfill(conn, args, client_factory=lambda p=payload: _FakeClient({(MARCO_MATCH_ID, MARCO_PLAYER_ID): p}))
            assert res["pairs_empty_or_404"] == 1
            assert res["pairs_processed"] == 0
            assert res["pairs_resynced"] == 0
            assert res["rows_resynced"] == 0
            assert [dict(r) for r in conn.execute("SELECT * FROM player_passes ORDER BY id").fetchall()] == before

        # Guard 4: dry_run=True with discrepant payload (api=63 vs db=55) + run_dry_run -> zero DB writes
        st_dry = match_and_update_player_passes(conn, MARCO_MATCH_ID, MARCO_PLAYER_ID, _make_synthetic_passes(63, x_offset=1.0), dry_run=True)
        assert st_dry["resynced"] is False
        assert st_dry["rows_resynced"] == 0
        assert st_dry["updated"] == 0
        assert st_dry["unmatched_api"] > 0
        run_dry_run(conn, parse_args(["--scope", "chances", "--dry-run"]))
        assert [dict(r) for r in conn.execute("SELECT * FROM player_passes ORDER BY id").fetchall()] == before
    finally:
        conn.close()
