"""Offline unit & regression tests for sub-phase S2A-1 (Backend Scouting: Profile, Shotmap & GK).

Covers:
  1. `get_player_shotmap` without `pandas`/`joblib`/`xg_model`, preserving NULLs in
     `goal_mouth_*`, `distance_m`, `angle_rad`, `calculated_xg`, including `situation IS NULL`,
     excluding penalties case-insensitively, and validating `PlayerShot` schema.
  2. `goal_conversion_percentage` in `PlayerSeasonStats` (populated with valid shots, `None` with 0/NULL shots).
  3. `cohort_size` in `get_player_season_stats` fallback `pos_group` (including GKs and
     `Attacking Mid` Apertura `< 25` vs Clausura `>= 25` using `player_tournament_role_groups`).
  4. `season_id` isolation in `get_player_match_stats` and tournament `team_match_metrics` subqueries.
  5. `team_id=None` protection in `get_goalkeeper_profile` (active & empty-tournament branches).
  6. Unified `/90` denominator (`max(minutes_played, 90.0)` when `> 0`, `None` when `<= 0`)
     including `sweeper_actions_p90` and `sweeper_p90`.
  7. GK percentiles alignment between `gk_repo.get_goalkeeper_profile` and S1D-2 batch percentiles
     (both batch-first and pure-Python `kind='mean'` fallback with sample minimums).
  8. Read-only witness verification on `liga1.db` (Andy Vidal, Ricardo Bettocchi, Ángel de la Cruz,
     Patrick Zubczuk, Marcos Lliuya).
"""

from __future__ import annotations

import ast
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app
from api.repositories import gk_percentiles, gk_repo, player_repo
from api.schemas.player import PlayerSeasonStats, PlayerShot
from scraper.db import run_migrations
from scraper.sources.percentiles import compute_and_store_percentiles

MIGRATIONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "migrations"))
PLAYER_REPO_PATH = Path(__file__).resolve().parent.parent / "api" / "repositories" / "player_repo.py"

requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


def _create_migrated_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    psp_cols = {r[1] for r in conn.execute("PRAGMA table_info(player_season_percentiles)").fetchall()}
    for col in ("shots_on_target_pct", "aerial_duels_won_pct"):
        if col not in psp_cols:
            conn.execute(f"ALTER TABLE player_season_percentiles ADD COLUMN {col} REAL DEFAULT NULL")
    team_cols = {r[1] for r in conn.execute("PRAGMA table_info(teams)").fetchall()}
    if "primary_color" not in team_cols:
        conn.execute("ALTER TABLE teams ADD COLUMN primary_color TEXT DEFAULT NULL")
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (1, 'Club Alfa', 'ALF', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (2, 'Club Beta', 'BET', '2026-01-01')"
    )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# 1. Shotmap without pandas/xg_model + mixed NULLs + situation IS NULL (SC-01, ML-04, ML-21)
# ---------------------------------------------------------------------------


def test_shotmap_pure_python_no_pandas_no_xg_model_null_safety():
    source = PLAYER_REPO_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])
    assert "pandas" not in imported_roots
    assert "joblib" not in imported_roots
    assert "xg_model_pipeline.pkl" not in source
    assert not hasattr(player_repo, "xg_model")

    conn = _create_migrated_db()
    conn.execute(
        "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
        "VALUES (10, 1, 'Delantero Test', 'ST', 'Forward', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
        "VALUES (101, 88529, '2026-03-01', 1, 1, 2, 2, 1, 'played', '2026-03-01')"
    )
    # Shot 1: full coordinates + precalculated xG
    # Shot 2: NULL goal_mouth_*, NULL distance_m, NULL angle_rad, NULL situation, NULL calculated_xg (no psx row)
    # Shot 3: lowercase penalty -> excluded
    # Shot 4: capitalized Penalty -> excluded
    conn.executemany(
        """
        INSERT INTO player_shots (
            shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part,
            coord_x, coord_y, distance_m, angle_rad, goal_mouth_x, goal_mouth_y, goal_mouth_z,
            goal_mouth_location, scraped_at
        ) VALUES (?, 10, 101, 88529, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        [
            (1, "goal", "assisted", "right-foot", 12.0, 50.0, 12.6, 0.52, 0.0, 49.5, 10.2, "low-centre"),
            (2, "miss", None, "head", 14.5, 48.0, None, None, None, None, None, None),
            (3, "goal", "penalty", "right-foot", 11.0, 50.0, 11.0, 0.65, 0.0, 48.0, 8.0, "low-right"),
            (4, "save", "Penalty", "right-foot", 11.0, 50.0, 11.0, 0.65, 0.0, 52.0, 8.0, "low-left"),
        ],
    )
    conn.execute(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) "
        "VALUES (1, 0.2346, 'v1.1-pipeline', '2026-03-01')"
    )
    conn.commit()

    shots = player_repo.get_player_shotmap(conn, 10, season_id=88529)
    assert [s["shot_id"] for s in shots] == [2, 1]
    by_id = {s["shot_id"]: s for s in shots}
    assert by_id[1]["calculated_xg"] == 0.235
    assert by_id[1]["goal_mouth_y"] == 49.5
    assert by_id[2]["situation"] is None
    assert by_id[2]["calculated_xg"] is None
    assert by_id[2]["distance_m"] is None
    assert by_id[2]["angle_rad"] is None
    assert by_id[2]["goal_mouth_x"] is None
    assert by_id[2]["goal_mouth_y"] is None
    assert by_id[2]["goal_mouth_z"] is None

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)
        resp = client.get("/api/players/10/shotmap?season_id=88529")
        assert resp.status_code == 200
        payload = resp.json()
        assert len(payload) == 2
        validated = [PlayerShot.model_validate(item) for item in payload]
        assert validated[0].shot_id == 2 and validated[0].calculated_xg is None
        assert validated[1].shot_id == 1 and validated[1].calculated_xg == 0.235
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()


# ---------------------------------------------------------------------------
# 2. goal_conversion_percentage in PlayerSeasonStats (SC-04)
# ---------------------------------------------------------------------------


def test_goal_conversion_percentage_populated_and_null_without_shots():
    conn = _create_migrated_db()
    try:
        players = [
            (1, "Striker WithCol", 5, 20, 25.0),
            (2, "Striker Derived", 2, 10, None),
            (3, "ZeroShots StoredZero", 0, 0, 0.0),
            (4, "NullShots", None, None, None),
        ]
        for pid, name, goals, total_shots, conv in players:
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'ST', 'Forward', '2026-01-01')",
                (pid, name),
            )
            conn.execute(
                """
                INSERT INTO player_season_stats (
                    player_id, team_id, appearances, minutes_played, goals, total_shots,
                    goal_conversion_percentage, scraped_at
                ) VALUES (?, 1, 10, 900, ?, ?, ?, '2026-06-01')
                """,
                (pid, goals, total_shots, conv),
            )
        conn.commit()

        s1 = PlayerSeasonStats.model_validate(player_repo.get_player_season_stats(conn, 1))
        s2 = PlayerSeasonStats.model_validate(player_repo.get_player_season_stats(conn, 2))
        s3 = PlayerSeasonStats.model_validate(player_repo.get_player_season_stats(conn, 3))
        s4 = PlayerSeasonStats.model_validate(player_repo.get_player_season_stats(conn, 4))

        assert s1.goal_conversion_percentage == 25.0
        assert s2.goal_conversion_percentage == 20.0
        assert s3.goal_conversion_percentage is None
        assert s4.goal_conversion_percentage is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. cohort_size fallback pos_group (GKs + Attacking Mid Apertura/Clausura) (SC-06)
# ---------------------------------------------------------------------------


def test_cohort_size_fallback_pos_group_gks_and_tournament_roles():
    conn = _create_migrated_db()
    try:
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (501, 88529, '2026-03-01', 1, 1, 2, 0, 0, 'played', '2026-03-01')"
        )

        # A. 3 qualified GKs (>= 450m) + 1 unqualified GK (180m), NO rows in player_season_role_percentiles
        for pid, mins in ((1, 900), (2, 720), (3, 450), (4, 180)):
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'G', 'Goalkeeper', '2026-01-01')",
                (pid, f"GK {pid}"),
            )
            conn.execute(
                "INSERT INTO player_season_stats (player_id, team_id, appearances, minutes_played, scraped_at) "
                "VALUES (?, 1, 10, ?, '2026-06-01')",
                (pid, mins),
            )

        # B. Attacking Mid in Apertura (N=21 < 25 -> fallback Midfielder N=31)
        #    vs Clausura (N=25 >= 25 -> role Attacking Mid N=25)
        for idx in range(25):
            pid = 100 + idx
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'CAM', 'Midfielder', '2026-01-01')",
                (pid, f"AM {idx}"),
            )
            conn.execute(
                "INSERT INTO player_role_groups (player_id, role_group, classified_minutes) VALUES (?, 'Attacking Mid', 900)",
                (pid,),
            )
            # Only first 21 qualify (>= 225m) in Apertura; all 25 qualify in Clausura
            ap_mins = 300 if idx < 21 else 90
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, appearances, minutes_played, calculated_at) "
                "VALUES (?, 88529, 'Apertura', 1, 4, ?, '2026-06-01')",
                (pid, ap_mins),
            )
            conn.execute(
                "INSERT INTO player_tournament_role_groups (player_id, season_id, tournament, role_group, classified_minutes) "
                "VALUES (?, 88529, 'Apertura', 'Attacking Mid', ?)",
                (pid, ap_mins),
            )
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, appearances, minutes_played, calculated_at) "
                "VALUES (?, 88529, 'Clausura', 1, 5, 450, '2026-10-01')",
                (pid,),
            )
            conn.execute(
                "INSERT INTO player_tournament_role_groups (player_id, season_id, tournament, role_group, classified_minutes) "
                "VALUES (?, 88529, 'Clausura', 'Attacking Mid', 450)",
                (pid,),
            )
            conn.execute(
                "INSERT INTO player_tournament_role_percentiles (player_id, season_id, tournament, role_group, cohort_size) "
                "VALUES (?, 88529, 'Clausura', 'Attacking Mid', 25)",
                (pid,),
            )

        # 10 extra Central Mids qualified in Apertura -> total qualified Midfielders in Apertura = 21 + 10 = 31
        for idx in range(10):
            pid = 200 + idx
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'CM', 'Midfielder', '2026-01-01')",
                (pid, f"CM {idx}"),
            )
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, appearances, minutes_played, calculated_at) "
                "VALUES (?, 88529, 'Apertura', 1, 5, 450, '2026-06-01')",
                (pid,),
            )
        conn.commit()

        # GK under percentile_basis='role' must get real qualified GK count (3), never None
        gk_stats = player_repo.get_player_season_stats(conn, 1, percentile_basis="role", tournament="all")
        assert gk_stats is not None
        assert gk_stats["cohort_role_group"] is None
        assert gk_stats["cohort_size"] == 3

        # Attacking Mid in Apertura (N=21 < 25) -> fallback to Midfielder (cohort_size=31)
        am_ap = player_repo.get_player_season_stats(conn, 100, percentile_basis="role", tournament="Apertura")
        assert am_ap is not None
        assert am_ap["cohort_role_group"] is None
        assert am_ap["cohort_size"] == 31

        # Attacking Mid in Clausura (N=25 >= 25) -> active Attacking Mid role (cohort_size=25)
        am_cl = player_repo.get_player_season_stats(conn, 100, percentile_basis="role", tournament="Clausura")
        assert am_cl is not None
        assert am_cl["cohort_role_group"] == "Attacking Mid"
        assert am_cl["cohort_size"] == 25
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Multi-season isolation in match_stats & tournament subqueries (SC-05, ML-16)
# ---------------------------------------------------------------------------


def test_season_id_isolation_match_stats_and_tournament_subqueries():
    conn = _create_migrated_db()
    try:
        conn.execute(
            "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
            "VALUES (77, 1, 'MultiSeason Mid', 'CM', 'Midfielder', '2026-01-01')"
        )
        # Old season 70962 (2025) vs Latest season 88529 (2026), both have Apertura in team_match_metrics
        conn.executemany(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (?, ?, ?, 1, 1, 2, 1, 0, 'played', '2026-01-01')",
            [
                (1001, 70962, "2025-03-01"),
                (2001, 88529, "2026-03-01"),
                (2002, 88529, "2026-08-01"),
            ],
        )
        tmm_zero_cols = (
            "opponent_team_id, is_home, goals_for, goals_against, result, points, "
            "shots_for, shots_against, shots_on_target_for, shots_on_target_against, "
            "shots_inside_box_for, shots_inside_box_against, shots_outside_box_for, shots_outside_box_against, "
            "xg_for, xg_against, npxg_for, npxg_against, shot_dist_sum_for, shot_dist_count_for, "
            "passes_total, passes_completed, opp_passes_total, opp_passes_completed, "
            "forward_passes, progressive_passes, final_third_passes_for, final_third_passes_against, "
            "passes_into_box, crosses_completed, progressive_carries, successful_dribbles, "
            "opp_passes_own_half, defensive_actions_high, high_recoveries, tackles, interceptions, "
            "clearances, defensive_actions"
        )
        tmm_zero_vals = (
            "2, 1, 1, 0, 'W', 3, 0, 0, 0, 0, 0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, "
            "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0"
        )
        conn.executemany(
            f"INSERT INTO team_match_metrics (match_id, season_id, team_id, match_date, round, tournament, {tmm_zero_cols}) "
            f"VALUES (?, ?, 1, ?, 1, ?, {tmm_zero_vals})",
            [
                (1001, 70962, "2025-03-01", "Apertura"),
                (2001, 88529, "2026-03-01", "Apertura"),
                (2002, 88529, "2026-08-01", "Clausura"),
            ],
        )
        conn.executemany(
            "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, position, scraped_at) "
            "VALUES (77, ?, 1, 90, 'CM', '2026-01-01')",
            [(1001,), (2001,), (2002,)],
        )
        conn.executemany(
            "INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m, angle_rad, scraped_at) "
            "VALUES (?, 77, ?, ?, 1, 'save', 'regular', 'right-foot', 15.0, 50.0, 15.0, 0.4, '2026-01-01')",
            [(11, 1001, 70962), (21, 2001, 88529), (22, 2002, 88529)],
        )
        conn.executemany(
            "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) "
            "VALUES (?, 77, 40.0, 50.0, 60.0, 50.0, 1, '2026-01-01')",
            [(1001,), (2001,), (2002,)],
        )
        conn.executemany(
            "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type, is_home, created_at) "
            "VALUES (?, 77, 50.0, 50.0, 'tackle', 1, '2026-01-01')",
            [(1001,), (2001,), (2002,)],
        )
        conn.executemany(
            "INSERT INTO player_dribbles (match_id, player_id, x, y, is_successful, created_at) "
            "VALUES (?, 77, 60.0, 50.0, 1, '2026-01-01')",
            [(1001,), (2001,), (2002,)],
        )
        conn.executemany(
            "INSERT INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home, created_at) "
            "VALUES (?, 77, ?, 40.0, 50.0, 55.0, 50.0, 1, '2026-01-01')",
            [(1001, 70962), (2001, 88529), (2002, 88529)],
        )
        conn.commit()

        # Match stats must exclude old season 70962
        ms_all = player_repo.get_player_match_stats(conn, 77, tournament="all")
        assert {m["match_id"] for m in ms_all} == {2001, 2002}
        ms_ap = player_repo.get_player_match_stats(conn, 77, tournament="Apertura")
        assert [m["match_id"] for m in ms_ap] == [2001]

        # Shotmap, passes, defending must only return latest season Apertura (2001)
        shots_ap = player_repo.get_player_shotmap(conn, 77, tournament="Apertura")
        assert [s["match_id"] for s in shots_ap] == [2001]

        passes_ap = player_repo.get_player_passes(conn, 77, tournament="Apertura")
        assert [p["match_id"] for p in passes_ap] == [2001]

        def_ap = player_repo.get_player_defending_stats(conn, 77, tournament="Apertura")
        assert [a["match_id"] for a in def_ap["defensive_actions"]] == [2001]
        assert [d["match_id"] for d in def_ap["dribbles"]] == [2001]
        assert [c["match_id"] for c in def_ap["ball_carries"]] == [2001]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. team_id=None protection in get_goalkeeper_profile (SC-05)
# ---------------------------------------------------------------------------


def test_gk_profile_handles_team_id_none():
    conn = _create_migrated_db()
    try:
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (601, 88529, '2026-03-01', 1, 1, 2, 0, 0, 'played', '2026-03-01')"
        )
        conn.execute(
            "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
            "VALUES (88, NULL, 'FreeAgent GK', 'G', 'Goalkeeper', '2026-01-01')"
        )
        conn.execute(
            """
            INSERT INTO player_season_stats (
                player_id, team_id, appearances, started, minutes_played, saves, clean_sheets,
                goals_conceded_inside_box, goals_conceded_outside_box, scraped_at
            ) VALUES (88, NULL, 5, 5, 450, 20, 2, 4, 1, '2026-06-01')
            """
        )
        conn.commit()

        prof_all = gk_repo.get_goalkeeper_profile(conn, 88, season_id=88529, tournament="all")
        assert prof_all is not None
        assert prof_all["meta"]["team_id"] is None
        assert prof_all["club_minutes"]["team_id"] is None
        assert prof_all["club_minutes"]["goalkeepers"] == []

        # Empty single-tournament path with team_id=None
        prof_cl = gk_repo.get_goalkeeper_profile(conn, 88, season_id=88529, tournament="Clausura")
        assert prof_cl is not None
        assert prof_cl["meta"]["team_id"] is None
        assert prof_cl["club_minutes"]["team_id"] is None
        assert prof_cl["sweeper_actions"]["summary"]["sweeper_p90"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 6. Unified /90 floor (<90m -> denom=90.0) & 0 minutes -> None (SC-08, ML-07)
# ---------------------------------------------------------------------------


def test_p90_floor_consistency_under_90_and_zero_minutes_null():
    conn = _create_migrated_db()
    try:
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (701, 88529, '2026-03-01', 1, 1, 2, 1, 1, 'played', '2026-03-01')"
        )
        # GK 1: 45 minutes (< 90), 1 goal conceded, 2 saves, 1 outside-box sweeper action
        # GK 2: 0 minutes, 0 appearances -> all /90 metrics MUST be None
        for pid, name, apps, mins, saves, gc_in, gc_out in [
            (1, "GK 45m", 1, 45, 2, 1, 0),
            (2, "GK 0m", 0, 0, 0, 0, 0),
        ]:
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'G', 'Goalkeeper', '2026-01-01')",
                (pid, name),
            )
            conn.execute(
                """
                INSERT INTO player_season_stats (
                    player_id, team_id, appearances, started, minutes_played, saves, clean_sheets,
                    goals_conceded_inside_box, goals_conceded_outside_box, high_claims, runs_out,
                    successful_runs_out, punches, scraped_at
                ) VALUES (?, 1, ?, 0, ?, ?, 0, ?, ?, 1, 1, 1, 1, '2026-06-01')
                """,
                (pid, apps, mins, saves, gc_in, gc_out),
            )
        # 1 outside-18yd defensive action for GK 1 (x=25.0 > 15.714)
        conn.execute(
            "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type, is_home, created_at) "
            "VALUES (701, 1, 25.0, 50.0, 'clearance', 1, '2026-03-01')"
        )
        conn.commit()

        # 45m GK: denom = max(45, 90) = 90.0 -> gc_p90 == 1.0 (consistent across player_repo & gk_repo)
        ss_45 = player_repo.get_player_season_stats(conn, 1)
        gp_45 = gk_repo.get_goalkeeper_profile(conn, 1, season_id=88529)
        assert ss_45 is not None and gp_45 is not None
        assert ss_45["goals_conceded_p90"] == 1.0
        assert gp_45["pillars"]["shot_stopping"]["goals_conceded_p90"] == 1.0
        assert gp_45["pillars"]["sweeping"]["sweeper_actions_p90"] == 1.0
        assert gp_45["sweeper_actions"]["summary"]["sweeper_p90"] == 1.0

        # 0m GK: all /90 metrics MUST be None (never 0.0)
        ss_0 = player_repo.get_player_season_stats(conn, 2)
        gp_0 = gk_repo.get_goalkeeper_profile(conn, 2, season_id=88529)
        assert ss_0 is not None and gp_0 is not None
        assert ss_0["goals_conceded_p90"] is None
        assert gp_0["pillars"]["shot_stopping"]["goals_conceded_p90"] is None
        assert gp_0["pillars"]["command_aerial"]["high_claims_p90"] is None
        assert gp_0["pillars"]["command_aerial"]["punches_p90"] is None
        assert gp_0["pillars"]["sweeping"]["runs_out_p90"] is None
        assert gp_0["pillars"]["sweeping"]["sweeper_actions_p90"] is None
        assert gp_0["sweeper_actions"]["summary"]["sweeper_p90"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 7. GK percentiles alignment with S1D-2 batch & pure-Python fallback (ML-07, ML-09)
# ---------------------------------------------------------------------------


def test_gk_percentiles_aligned_with_s1d2_batch_and_fallback_thresholds():
    # Empty cohort must return None, never synthetic 50.0
    assert gk_percentiles.percentile_score_mean(75.0, []) is None
    assert gk_percentiles.percentile_score_mean(None, [50.0, 80.0]) is None
    # Mid-rank kind='mean' check: [10, 20, 20, 30] -> value 20 has 1 less, 2 equal -> (1 + 1) / 4 * 100 = 50.0
    assert gk_percentiles.percentile_score_mean(20.0, [10.0, 20.0, 20.0, 30.0]) == 50.0
    assert gk_repo._percentile_score(10.0, [10.0, 20.0]) == 25.0

    conn = _create_migrated_db()
    try:
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (801, 88529, '2026-04-01', 1, 1, 2, 0, 0, 'played', '2026-04-01')"
        )
        # 3 qualified GKs + 1 Andy-Vidal-like GK (4 apps < 5, 26 shots >= 15, 100 passes < 150, 40 long balls >= 30)
        # + 1 tiny-sample GK (1 app < 5, 5 shots < 15, 20 passes < 150, 5 long balls < 30)
        gk_specs = [
            # (pid, name, mins, apps, saves, gc_in, gc_out, cs, hc, ro, sro, punch, pass_pct, lb_pct, tot_p, tot_lb)
            (1, "GK Elite", 900, 10, 40, 4, 1, 6, 15, 8, 6, 8, 82.0, 55.0, 260, 80),
            (2, "GK Mid", 900, 10, 30, 8, 2, 4, 10, 6, 4, 5, 72.0, 42.0, 220, 60),
            (3, "GK Low", 900, 10, 20, 14, 4, 2, 5, 4, 2, 2, 62.0, 30.0, 180, 45),
            (4, "GK AndyStyle", 292, 4, 18, 5, 3, 0, 3, 2, 1, 4, 71.0, 40.0, 100, 40),
            (5, "GK Tiny", 90, 1, 4, 1, 0, 0, 1, 0, 0, 1, 90.0, 80.0, 20, 5),
        ]
        for pid, name, mins, apps, saves, gc_in, gc_out, cs, hc, ro, sro, punch, pass_pct, lb_pct, tot_p, tot_lb in gk_specs:
            conn.execute(
                "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
                "VALUES (?, 1, ?, 'G', 'Goalkeeper', '2026-01-01')",
                (pid, name),
            )
            conn.execute(
                """
                INSERT INTO player_season_stats (
                    player_id, team_id, appearances, started, minutes_played, rating,
                    goals, assists, key_passes, successful_dribbles, tackles, interceptions,
                    saves, clean_sheets, saved_shots_inside_box, saved_shots_outside_box,
                    goals_conceded_inside_box, goals_conceded_outside_box,
                    high_claims, runs_out, successful_runs_out, punches,
                    accurate_passes_percentage, accurate_long_balls, accurate_long_balls_percentage,
                    accurate_final_third_passes, clearances, shots_on_target, aerial_duels_won,
                    ground_duels_won_percentage, expected_goals, scraped_at
                ) VALUES (?, 1, ?, ?, ?, 7.0, 0, 0, 0, 0, 0, 0, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, 20, ?, 5, 5, 0, 2, 50.0, 0.0, '2026-06-01')
                """,
                (pid, apps, apps, mins, saves, cs, saves, gc_in, gc_out, hc, ro, sro, punch, pass_pct, lb_pct),
            )
            conn.execute(
                "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, total_passes, total_long_balls, scraped_at) "
                "VALUES (?, 801, 1, 90, 0, 'G', ?, ?, '2026-04-01')",
                (pid, tot_p, tot_lb),
            )
        conn.commit()

        # 1. Run S1D-2 batch percentiles and capture batch-first profiles + batch rows
        compute_and_store_percentiles(conn)
        psp_rows = {
            pid: dict(conn.execute("SELECT * FROM player_season_percentiles WHERE player_id = ?", (pid,)).fetchone())
            for pid in (1, 2, 3, 4, 5)
        }
        batch_profiles = {
            pid: gk_repo.get_goalkeeper_profile(conn, pid, season_id=88529)
            for pid in (1, 2, 3, 4, 5)
        }

        # 2. Clear player_season_percentiles to exercise pure-Python S1D-2 fallback on identical stats
        conn.execute("DELETE FROM player_season_percentiles")
        conn.commit()
        fallback_profiles = {
            pid: gk_repo.get_goalkeeper_profile(conn, pid, season_id=88529)
            for pid in (1, 2, 3, 4, 5)
        }

        for pid in (1, 2, 3, 4, 5):
            fb = fallback_profiles[pid]
            bt = batch_profiles[pid]
            assert fb is not None and bt is not None
            # Exact parity between fallback and S1D-2 batch path
            for pillar in ("shot_stopping", "command_aerial", "distribution", "sweeping"):
                assert fb["pillars"][pillar]["score"] == bt["pillars"][pillar]["score"], (
                    f"Mismatch for pid={pid} pillar={pillar}: fb={fb['pillars'][pillar]['score']} vs bt={bt['pillars'][pillar]['score']}"
                )
            for k in ("runs_out_pct", "high_claims_pct", "punches_pct"):
                assert fb["exits_aerial"][k] == bt["exits_aerial"][k]

            # Exact parity with player_season_percentiles batch table
            psp = psp_rows[pid]
            assert bt["exits_aerial"]["high_claims_pct"] == round(psp["high_claims_pct"], 1)
            assert bt["exits_aerial"]["punches_pct"] == round(psp["punches_pct"], 1)
            assert bt["exits_aerial"]["runs_out_pct"] == round(psp["successful_runs_out_pct"], 1)

            ss_parts = [
                psp[c] for c in ("save_pct_pct", "goals_conceded_p90_pct", "clean_sheets_pct") if psp[c] is not None
            ]
            expected_ss = int(round(sum(ss_parts) / len(ss_parts))) if ss_parts else 0
            assert bt["pillars"]["shot_stopping"]["score"] == expected_ss

        # Tiny-sample GK (pid=5): save_pct_pct, clean_sheets_pct, pass_pct, lb_pct all NULL in batch & fallback!
        psp5 = psp_rows[5]
        assert psp5["save_pct_pct"] is None
        assert psp5["clean_sheets_pct"] is None
        assert psp5["accurate_passes_percentage_pct"] is None
        assert psp5["accurate_long_balls_percentage_pct"] is None
        assert batch_profiles[5]["pillars"]["distribution"]["score"] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 8. Live read-only witness check on liga1.db
# ---------------------------------------------------------------------------


@requires_db
def test_live_liga1_s2a1_witness_alignment():
    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # Witness GKs: Andy Vidal (312282), Ricardo Bettocchi (1017767), Ángel de la Cruz (1387040), Patrick Zubczuk (846373)
        for pid in (312282, 1017767, 1387040, 846373):
            ss = player_repo.get_player_season_stats(conn, pid, percentile_basis="role", tournament="all")
            gp = gk_repo.get_goalkeeper_profile(conn, pid, tournament="all")
            assert ss is not None and gp is not None
            assert ss["cohort_size"] == 26
            assert ss["goals_conceded_p90"] == gp["pillars"]["shot_stopping"]["goals_conceded_p90"]
            assert gp["exits_aerial"]["high_claims_pct"] == round(ss["high_claims_pct"], 1)
            assert gp["exits_aerial"]["punches_pct"] == round(ss["punches_pct"], 1)
            assert gp["exits_aerial"]["runs_out_pct"] == round(ss["successful_runs_out_pct"], 1)

            ss_parts = [
                ss[c] for c in ("save_pct_pct", "goals_conceded_p90_pct", "clean_sheets_pct") if ss[c] is not None
            ]
            assert gp["pillars"]["shot_stopping"]["score"] == int(round(sum(ss_parts) / len(ss_parts)))

        # Tournament alignment on Patrick Zubczuk (846373) & Andy Vidal (312282)
        for pid, tourn, expected_cohort in ((846373, "Apertura", 26), (846373, "Clausura", 25), (312282, "Clausura", 25)):
            ss_t = player_repo.get_player_season_stats(conn, pid, percentile_basis="role", tournament=tourn)
            gp_t = gk_repo.get_goalkeeper_profile(conn, pid, tournament=tourn)
            assert ss_t is not None and gp_t is not None
            assert ss_t["cohort_size"] == expected_cohort
            assert gp_t["exits_aerial"]["high_claims_pct"] == round(ss_t["high_claims_pct"], 1)
            assert gp_t["exits_aerial"]["runs_out_pct"] == round(ss_t["successful_runs_out_pct"], 1)

        # Attacking Mid Apertura (< 25) vs Clausura (>= 25): Marcos Lliuya (846742)
        ll_ap = player_repo.get_player_season_stats(conn, 846742, percentile_basis="role", tournament="Apertura")
        ll_cl = player_repo.get_player_season_stats(conn, 846742, percentile_basis="role", tournament="Clausura")
        ll_all = player_repo.get_player_season_stats(conn, 846742, percentile_basis="role", tournament="all")
        assert ll_ap is not None and ll_cl is not None and ll_all is not None
        assert ll_ap["cohort_role_group"] is None
        assert ll_ap["cohort_size"] == 137
        assert ll_cl["cohort_role_group"] == "Attacking Mid"
        assert ll_cl["cohort_size"] == 28
        assert ll_all["cohort_role_group"] == "Attacking Mid"
        assert ll_all["goal_conversion_percentage"] is not None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 9. Own-goal exclusion in SQL inside get_player_shotmap (P2)
# ---------------------------------------------------------------------------


def test_shotmap_excludes_own_goals_in_sql_and_endpoint():
    conn = _create_migrated_db()
    try:
        conn.executemany(
            "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) "
            "VALUES (?, ?, ?, 'D', 'Defender', '2026-01-01')",
            [
                (11, 1, "Defensa Local"),
                (22, 2, "Defensa Visita"),
            ],
        )
        conn.executemany(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) "
            "VALUES (?, 88529, '2026-04-01', ?, 1, 2, 2, 1, 'played', '2026-04-01')",
            [(201, 1), (202, 2)],
        )
        # Match 201 has player_match_stats for both players; Match 202 has NO pms row (NULL-safe historical case)
        conn.executemany(
            "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, scraped_at) "
            "VALUES (201, ?, ?, 90, '2026-04-01')",
            [(11, 1), (22, 2)],
        )
        conn.executemany(
            """
            INSERT INTO player_shots (
                shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part,
                coord_x, coord_y, distance_m, angle_rad, scraped_at
            ) VALUES (?, ?, ?, 88529, ?, ?, ?, 'right-foot', 10.0, 50.0, 10.5, 0.5, '2026-04-01')
            """,
            [
                # Player 11 (home team 1): regular own shot, historical shot without pms, penalty, and own goal (is_home=0)
                (1001, 11, 201, 1, "save", "regular"),
                (1002, 11, 202, 1, "miss", None),
                (1003, 11, 201, 1, "goal", "penalty"),
                (1004, 11, 201, 0, "goal", "regular"),  # Own goal benefiting away (team 2)
                # Player 22 (away team 2): regular own shot and own goal (is_home=1)
                (2001, 22, 201, 0, "goal", "corner"),
                (2002, 22, 201, 1, "goal", "regular"),  # Own goal benefiting home (team 1)
            ],
        )
        conn.executemany(
            "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) "
            "VALUES (?, ?, 'v1.1-pipeline', '2026-04-01')",
            [(1001, 0.18), (1002, 0.09), (1004, 0.0), (2001, 0.14), (2002, 0.0)],
        )
        conn.commit()

        shots_home_p = player_repo.get_player_shotmap(conn, 11, season_id=88529)
        assert [s["shot_id"] for s in shots_home_p] == [1002, 1001]

        shots_away_p = player_repo.get_player_shotmap(conn, 22, season_id=88529)
        assert [s["shot_id"] for s in shots_away_p] == [2001]

        def _override():
            yield conn

        app.dependency_overrides[get_db] = _override
        try:
            client = TestClient(app)
            r1 = client.get("/api/players/11/shotmap?season_id=88529")
            assert r1.status_code == 200
            assert [s["shot_id"] for s in r1.json()] == [1002, 1001]

            r2 = client.get("/api/players/22/shotmap?season_id=88529")
            assert r2.status_code == 200
            assert [s["shot_id"] for s in r2.json()] == [2001]
        finally:
            app.dependency_overrides.pop(get_db, None)
    finally:
        conn.close()


@requires_db
def test_live_liga1_shotmap_excludes_own_goals():
    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # Joaquín Pereyra (1113533) has own goal shot_id=9412469 in 2026 (season 88529)
        jp_shots = player_repo.get_player_shotmap(conn, 1113533, season_id=88529)
        assert 9412469 not in {s["shot_id"] for s in jp_shots}

        # Ángel Zamudio (805333): only player_shots row in 2026 is own goal 8188478
        az_shots = player_repo.get_player_shotmap(conn, 805333, season_id=88529)
        assert az_shots == []
    finally:
        conn.close()

    client = TestClient(app)
    r_jp = client.get("/api/players/1113533/shotmap?season_id=88529")
    assert r_jp.status_code == 200
    assert 9412469 not in {s["shot_id"] for s in r_jp.json()}

    r_az = client.get("/api/players/805333/shotmap?season_id=88529")
    assert r_az.status_code == 200
    assert r_az.json() == []

