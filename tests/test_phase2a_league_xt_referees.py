"""
Dedicated unit & contract tests for Phase 2A (League Metrics, Shot Zones, Referees, and xT API).

Covers:
1. `get_team_metrics`: `season_id=88529`, hyphenated `set_piece_xg` situations,
   `defensive_resistance_ratio` with `goals_against=0`, `/pj` normalized metrics,
   `npxg_per_shot` (excluding penalties), `npxg_xt_pg` vs `npxg_per_match`, and NULL preservation.
2. `get_team_shot_zones`: default penalty exclusion (`include_penalties=False` vs `True`),
   rectangular FIFA `pct_inside_box`, and real-meter depth binning (`x_m = coord_x * 1.05`).
3. `referees`: `min_matches` default (3) & override (1) with coherent `is_sample_sufficient`,
   `tournament`/`scope` synchronization in `GET /api/referees/{id}`, and zero dilution
   when `match_period_stats` coverage is partial or missing.
4. `xT`: per-cell `xt_total_pos_p90`, `total_actions`/`shots_count`/`shrinkage_m` in `xt-zones`,
   `psx.minutes_played` filtering/reporting and `exclude_goalkeepers` in `/api/rankings/players`.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app

client = TestClient(app)
requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


def _create_phase2a_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            short_name TEXT,
            primary_color TEXT,
            logo_url TEXT
        );

        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER,
            name TEXT NOT NULL,
            date_of_birth TEXT,
            nationality TEXT,
            position TEXT,
            position_group TEXT,
            shirt_number INTEGER,
            height REAL,
            preferred_foot TEXT
        );

        CREATE TABLE player_role_groups (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            classified_minutes INTEGER DEFAULT 0
        );

        CREATE TABLE referees (
            referee_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            slug TEXT,
            country TEXT DEFAULT 'Peru'
        );

        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            season_id INTEGER NOT NULL,
            match_date TEXT NOT NULL,
            round INTEGER,
            home_team_id INTEGER NOT NULL,
            away_team_id INTEGER NOT NULL,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT NOT NULL,
            referee_id INTEGER
        );

        CREATE TABLE match_period_stats (
            match_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            period TEXT NOT NULL,
            possession REAL,
            corner_kicks INTEGER,
            fouls INTEGER,
            yellow_cards INTEGER,
            red_cards INTEGER,
            goals INTEGER,
            PRIMARY KEY (match_id, team_id, period)
        );

        CREATE TABLE team_match_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            tournament TEXT NOT NULL,
            match_date TEXT NOT NULL,
            round INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            opponent_team_id INTEGER NOT NULL,
            is_home INTEGER NOT NULL,
            goals_for INTEGER DEFAULT 0,
            goals_against INTEGER DEFAULT 0,
            result TEXT DEFAULT 'W',
            points INTEGER DEFAULT 3,
            shots_for INTEGER,
            shots_against INTEGER,
            shots_on_target_for INTEGER DEFAULT 0,
            shots_on_target_against INTEGER DEFAULT 0,
            shots_inside_box_for INTEGER DEFAULT 0,
            shots_inside_box_against INTEGER DEFAULT 0,
            shots_outside_box_for INTEGER DEFAULT 0,
            shots_outside_box_against INTEGER DEFAULT 0,
            xg_for REAL,
            xg_against REAL,
            npxg_for REAL,
            npxg_against REAL,
            shot_dist_sum_for REAL DEFAULT 0.0,
            shot_dist_count_for INTEGER DEFAULT 0,
            passes_total INTEGER DEFAULT 0,
            passes_completed INTEGER DEFAULT 0,
            opp_passes_total INTEGER DEFAULT 0,
            opp_passes_completed INTEGER DEFAULT 0,
            forward_passes INTEGER DEFAULT 0,
            progressive_passes INTEGER DEFAULT 0,
            final_third_passes_for INTEGER DEFAULT 0,
            final_third_passes_against INTEGER DEFAULT 0,
            passes_into_box INTEGER,
            crosses_completed INTEGER DEFAULT 0,
            progressive_carries INTEGER DEFAULT 0,
            successful_dribbles INTEGER DEFAULT 0,
            opp_passes_own_half INTEGER DEFAULT 0,
            defensive_actions_high INTEGER DEFAULT 0,
            high_recoveries INTEGER,
            tackles INTEGER DEFAULT 0,
            interceptions INTEGER DEFAULT 0,
            clearances INTEGER DEFAULT 0,
            defensive_actions INTEGER,
            xt_pass_pos REAL DEFAULT 0.0,
            xt_carry_pos REAL DEFAULT 0.0,
            xt_total_pos REAL DEFAULT 0.0,
            xt_total_net REAL DEFAULT 0.0,
            xt_against_pos REAL DEFAULT 0.0,
            xt_against_net REAL DEFAULT 0.0
        );

        CREATE TABLE player_shots (
            shot_id INTEGER PRIMARY KEY,
            match_id INTEGER NOT NULL,
            player_id INTEGER,
            season_id INTEGER,
            is_home INTEGER NOT NULL,
            coord_x REAL,
            coord_y REAL,
            distance_m REAL,
            situation TEXT,
            shot_type TEXT
        );

        CREATE TABLE player_shots_xg (
            shot_id INTEGER PRIMARY KEY,
            calculated_xg REAL
        );

        CREATE TABLE player_match_stats (
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            minutes_played INTEGER
        );

        CREATE TABLE player_season_stats (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER,
            minutes_played INTEGER,
            goals INTEGER,
            accurate_passes_percentage REAL
        );

        CREATE TABLE player_tournament_stats (
            player_id INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            tournament TEXT NOT NULL,
            team_id INTEGER,
            minutes_played INTEGER,
            goals INTEGER,
            accurate_passes_percentage REAL,
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE player_season_xt (
            player_id INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            team_id INTEGER,
            minutes_played INTEGER NOT NULL,
            xt_pass_pos REAL NOT NULL,
            xt_pass_net REAL NOT NULL,
            xt_pass_loss_origin REAL NOT NULL,
            xt_carry_pos REAL NOT NULL,
            xt_carry_net REAL NOT NULL,
            xt_total_pos REAL NOT NULL,
            xt_total_net REAL NOT NULL,
            xt_total_pos_p90 REAL NOT NULL,
            xt_pass_pos_p90 REAL NOT NULL,
            xt_carry_pos_p90 REAL NOT NULL,
            xt_total_net_p90 REAL NOT NULL,
            prog_xt_passes INTEGER NOT NULL,
            prog_xt_carries INTEGER NOT NULL,
            model_version TEXT NOT NULL,
            calculated_at TEXT NOT NULL,
            PRIMARY KEY (player_id, season_id)
        );

        CREATE TABLE player_tournament_xt (
            player_id INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            tournament TEXT NOT NULL,
            team_id INTEGER,
            minutes_played INTEGER NOT NULL,
            xt_pass_pos REAL NOT NULL,
            xt_pass_net REAL NOT NULL,
            xt_pass_loss_origin REAL NOT NULL,
            xt_carry_pos REAL NOT NULL,
            xt_carry_net REAL NOT NULL,
            xt_total_pos REAL NOT NULL,
            xt_total_net REAL NOT NULL,
            xt_total_pos_p90 REAL NOT NULL,
            xt_pass_pos_p90 REAL NOT NULL,
            xt_carry_pos_p90 REAL NOT NULL,
            xt_total_net_p90 REAL NOT NULL,
            prog_xt_passes INTEGER NOT NULL,
            prog_xt_carries INTEGER NOT NULL,
            model_version TEXT NOT NULL,
            calculated_at TEXT NOT NULL,
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE xt_grid_cells (
            season_id INTEGER NOT NULL,
            model_version TEXT NOT NULL,
            col_idx INTEGER NOT NULL,
            row_idx INTEGER NOT NULL,
            x_min REAL NOT NULL,
            x_max REAL NOT NULL,
            y_min REAL NOT NULL,
            y_max REAL NOT NULL,
            shots_count INTEGER NOT NULL DEFAULT 0,
            move_succ_count INTEGER NOT NULL DEFAULT 0,
            move_fail_count INTEGER NOT NULL DEFAULT 0,
            total_actions INTEGER NOT NULL DEFAULT 0,
            shot_prob REAL NOT NULL DEFAULT 0.0,
            shot_value REAL NOT NULL DEFAULT 0.0,
            xt_value REAL NOT NULL,
            calculated_at TEXT NOT NULL,
            PRIMARY KEY (season_id, model_version, col_idx, row_idx)
        );

        CREATE TABLE player_passes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_successful INTEGER
        );

        CREATE TABLE player_ball_carries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL
        );
        """
    )
    conn.commit()
    return conn


@pytest.fixture
def phase2a_db() -> Iterator[sqlite3.Connection]:
    db = _create_phase2a_db()

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        yield db
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


# ---------------------------------------------------------------------------
# 1. Team Metrics Tests
# ---------------------------------------------------------------------------


def test_team_metrics_season_filter_set_pieces_ratios_and_null_preservation(phase2a_db: sqlite3.Connection):
    cur = phase2a_db.cursor()
    cur.execute("INSERT INTO teams VALUES (1, 'Club Solido', 'Solido', '#112233', NULL)")
    cur.execute("INSERT INTO teams VALUES (2, 'Club Null', 'NullFC', '#445566', NULL)")
    cur.execute("INSERT INTO teams VALUES (3, 'Club Rival', 'Rival', '#778899', NULL)")

    # Season 88529 matches + 1 legacy season 70962 match (must be excluded)
    cur.executemany(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
        [
            (101, 88529, "2026-03-10", 1, 1, 3, 2, 0, "played"),
            (102, 88529, "2026-08-15", 2, 1, 3, 1, 0, "played"),  # No xT tracking (xt=0)
            (103, 88529, "2026-03-12", 1, 2, 3, 0, 2, "played"),  # NULL metrics row
            (999, 70962, "2025-05-01", 5, 1, 3, 5, 1, "played"),  # Legacy season
        ],
    )

    # Team 1: 2 matches in 88529 (0 goals_against -> defensive_resistance_ratio=None),
    # 1 match with xT (npxg=1.20) + 1 match without xT (npxg=2.40) ->
    # npxg_per_match = 3.60 / 2 = 1.80, npxg_xt_pg = 1.20 / 1 = 1.200
    # Total shots_for = 10 + 6 = 16, of which 2 are penalties -> np_shots = 14 -> npxg_per_shot = 3.60 / 14 = 0.257
    cur.executemany(
        """
        INSERT INTO team_match_metrics (
            match_id, season_id, tournament, match_date, round, team_id, opponent_team_id, is_home,
            goals_for, goals_against, result, points,
            shots_for, shots_against, xg_for, xg_against, npxg_for,
            high_recoveries, defensive_actions, passes_into_box,
            xt_pass_pos, xt_carry_pos, xt_total_pos, xt_total_net, xt_against_pos, xt_against_net
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (101, 88529, "Apertura", "2026-03-10", 1, 1, 3, 1, 2, 0, "W", 3, 10, 8, 2.00, 0.50, 1.20, 12, 40, 14, 0.9, 0.3, 1.2, 0.8, 0.4, 0.2),
            (102, 88529, "Clausura", "2026-08-15", 2, 1, 3, 1, 1, 0, "W", 3, 6, 4, 3.19, 0.30, 2.40, 8, 30, 10, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            # Legacy 70962 row for Team 1 that must NOT leak into 88529 metrics
            (999, 70962, "Apertura", "2025-05-01", 5, 1, 3, 1, 5, 1, "W", 3, 30, 2, 4.50, 0.10, 4.50, 20, 50, 25, 2.0, 1.0, 3.0, 2.5, 0.2, 0.1),
            # Team 2: explicit NULLs in shots/npxg/high_recoveries/defensive_actions/passes_into_box
            (103, 88529, "Apertura", "2026-03-12", 1, 2, 3, 1, 0, 2, "L", 0, None, None, None, None, None, None, None, None, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            # Team 3: goals_against > 0 to verify finite defensive_resistance_ratio
            (101, 88529, "Apertura", "2026-03-10", 1, 3, 1, 0, 0, 2, "L", 0, 8, 10, 0.50, 2.00, 0.50, 6, 36, 8, 0.3, 0.1, 0.4, 0.1, 1.2, 0.8),
        ],
    )

    # Shots for Team 1 in 88529: all 4 real set-piece situations + 2 penalties + 1 assisted + 1 legacy 70962 corner
    shots = [
        (1, 101, 10, 88529, 1, 8.0, 50.0, 8.4, "corner", "goal", 0.25),
        (2, 101, 10, 88529, 1, 10.0, 50.0, 10.5, "set-piece", "save", 0.30),
        (3, 101, 10, 88529, 1, 20.0, 50.0, 21.0, "free-kick", "miss", 0.10),
        (4, 102, 10, 88529, 1, 12.0, 45.0, 13.0, "throw-in-set-piece", "miss", 0.15),
        (5, 101, 10, 88529, 1, 11.5, 50.0, 12.08, "penalty", "goal", 0.79),
        (6, 102, 10, 88529, 1, 11.5, 50.0, 12.08, "penalty", "goal", 0.79),
        (7, 101, 10, 88529, 1, 9.0, 50.0, 9.45, "assisted", "save", 0.40),
        (8, 999, 10, 70962, 1, 8.0, 50.0, 8.4, "corner", "goal", 0.90),  # Legacy season
    ]
    for sid, mid, pid, sea, ih, cx, cy, dist, sit, stype, xg in shots:
        cur.execute("INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (sid, mid, pid, sea, ih, cx, cy, dist, sit, stype))
        cur.execute("INSERT INTO player_shots_xg VALUES (?, ?)", (sid, xg))
    phase2a_db.commit()

    resp = client.get("/api/teams/metrics")
    assert resp.status_code == 200
    by_id = {row["team_id"]: row for row in resp.json()}

    t1 = by_id[1]
    assert t1["matches_played"] == 2  # Legacy season 70962 excluded
    assert t1["goals_scored"] == 3
    assert t1["goals_conceded"] == 0
    # NULLIF(..., 0) instead of MAX(..., 1)
    assert t1["defensive_resistance_ratio"] is None
    # Hyphenated set-piece situations: 0.25 + 0.30 + 0.10 + 0.15 = 0.80 (excludes legacy 0.90, penalty, assisted)
    assert t1["set_piece_xg"] == pytest.approx(0.80, abs=1e-6)
    assert t1["set_piece_xg_per_match"] == pytest.approx(0.40, abs=1e-6)
    # Normalized per-match fields
    assert t1["shots_per_match"] == pytest.approx(8.0, abs=1e-6)
    assert t1["shots_conceded_per_match"] == pytest.approx(6.0, abs=1e-6)
    assert t1["npxg_per_match"] == pytest.approx(1.80, abs=1e-6)
    assert t1["high_recoveries_per_match"] == pytest.approx(10.0, abs=1e-6)
    assert t1["defensive_actions_per_match"] == pytest.approx(35.0, abs=1e-6)
    assert t1["passes_into_box_per_match"] == pytest.approx(12.0, abs=1e-6)
    # npxg_per_shot excludes the 2 penalties: 3.60 / (16 - 2) = 0.257
    assert t1["npxg_per_shot"] == pytest.approx(round(3.60 / 14, 3), abs=1e-6)
    # xt_matches_played alignment: 1 tracked match vs 2 total matches
    assert t1["xt_matches_played"] == 1
    assert t1["xt_total_pos_pg"] == pytest.approx(1.2, abs=1e-6)
    assert t1["npxg_xt_pg"] == pytest.approx(1.2, abs=1e-6)

    # Team 2: strict NULL preservation on missing metrics
    t2 = by_id[2]
    assert t2["shots_per_match"] is None
    assert t2["shots_conceded_per_match"] is None
    assert t2["npxg_per_match"] is None
    assert t2["npxg_xt_pg"] is None
    assert t2["high_recoveries_per_match"] is None
    assert t2["defensive_actions_per_match"] is None
    assert t2["passes_into_box_per_match"] is None
    assert t2["npxg_per_shot"] is None
    assert t2["xt_total_pos_pg"] is None

    # Team 3: finite defensive_resistance_ratio = 10 / 2 = 5.0
    t3 = by_id[3]
    assert t3["defensive_resistance_ratio"] == pytest.approx(5.0, abs=1e-6)


# ---------------------------------------------------------------------------
# 2. Team Shot Zones Tests
# ---------------------------------------------------------------------------


def test_team_shot_zones_penalties_rectangular_box_and_meter_bins(phase2a_db: sqlite3.Connection):
    cur = phase2a_db.cursor()
    cur.execute("INSERT INTO teams VALUES (10, 'Club Zona', 'Zona', '#003366', NULL)")
    cur.execute("INSERT INTO teams VALUES (20, 'Club Rival', 'Rival', '#660000', NULL)")
    cur.execute("INSERT INTO matches VALUES (201, 88529, '2026-04-10', 3, 10, 20, 2, 0, 'played', NULL)")

    # 4 non-penalty shots + 1 penalty shot for Team 10:
    # S1: coord_x=5.8 -> x_m=6.09m (row 1: 6-12m, NOT row 0!), coord_y=50.0 -> y_m=34.0 (inside box)
    # S2: coord_x=11.8 -> x_m=12.39m (row 2: 12-18m, NOT row 1!), coord_y=50.0 -> y_m=34.0 (inside box)
    # S3: Corner of penalty box: coord_x=15.0 -> x_m=15.75m <= 16.5, coord_y=22.0 -> y_m=14.96m (|14.96-34|=19.04 <= 20.16),
    #     radial distance_m=24.71 > 16.5! Rectangular box MUST classify INSIDE.
    # S4: Wide outside box: coord_x=10.0 -> x_m=10.5m <= 16.5, coord_y=15.0 -> y_m=10.2m (|10.2-34|=23.8 > 20.16) -> OUTSIDE.
    # S5: Penalty: coord_x=11.5 -> x_m=12.075m (row 2, col 2), situation='penalty', xg=0.79
    shots = [
        (1, 201, 1, 88529, 1, 5.8, 50.0, 6.09, "assisted", "goal", 0.35),
        (2, 201, 1, 88529, 1, 11.8, 50.0, 12.39, "regular", "save", 0.18),
        (3, 201, 1, 88529, 1, 15.0, 22.0, 24.71, "assisted", "miss", 0.08),
        (4, 201, 1, 88529, 1, 10.0, 15.0, 26.01, "set-piece", "miss", 0.04),
        (5, 201, 1, 88529, 1, 11.5, 50.0, 12.075, "penalty", "goal", 0.79),
    ]
    for sid, mid, pid, sea, ih, cx, cy, dist, sit, stype, xg in shots:
        cur.execute("INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (sid, mid, pid, sea, ih, cx, cy, dist, sit, stype))
        cur.execute("INSERT INTO player_shots_xg VALUES (?, ?)", (sid, xg))
    phase2a_db.commit()

    # Default: include_penalties=False
    r_np = client.get("/api/teams/10/shot-zones")
    assert r_np.status_code == 200
    d_np = r_np.json()
    assert d_np["include_penalties"] is False
    assert d_np["total_shots_taken"] == 4
    assert d_np["total_xg_taken"] == pytest.approx(0.65, abs=1e-6)
    assert d_np["tactics_taken"]["total_shots"] == 4
    assert d_np["tactics_taken"]["non_penalty_shots"] == 4
    # 3 of 4 inside FIFA rectangular box (S1, S2, S3 -> 75.0%; radial would have given only 50.0%)
    assert d_np["tactics_taken"]["pct_inside_box"] == pytest.approx(75.0, abs=1e-6)
    assert d_np["tactics_taken"]["pct_set_piece"] == pytest.approx(25.0, abs=1e-6)

    cells_np = {(c["row"], c["col"]): c for c in d_np["shots_taken"]}
    # S1 (x_m=6.09m, y=50) -> row 1, col 2 (NOT row 0)
    assert cells_np[(0, 2)]["count"] == 0
    assert cells_np[(1, 2)]["count"] == 1
    # S2 (x_m=12.39m, y=50) -> row 2, col 2 (NOT row 1)
    assert cells_np[(2, 2)]["count"] == 1
    # S3 (x_m=15.75m, y=22) -> row 2, col 1
    assert cells_np[(2, 1)]["count"] == 1
    # S4 (x_m=10.5m, y=15) -> row 1, col 0
    assert cells_np[(1, 0)]["count"] == 1

    # Explicit include_penalties=True includes S5 (x_m=12.075m -> row 2, col 2)
    r_inc = client.get("/api/teams/10/shot-zones?include_penalties=true")
    assert r_inc.status_code == 200
    d_inc = r_inc.json()
    assert d_inc["include_penalties"] is True
    assert d_inc["total_shots_taken"] == 5
    assert d_inc["total_xg_taken"] == pytest.approx(1.44, abs=1e-6)
    assert d_inc["tactics_taken"]["non_penalty_shots"] == 4
    # 4 of 5 inside rectangular box -> 80.0%
    assert d_inc["tactics_taken"]["pct_inside_box"] == pytest.approx(80.0, abs=1e-6)
    cells_inc = {(c["row"], c["col"]): c for c in d_inc["shots_taken"]}
    assert cells_inc[(2, 2)]["count"] == 2
    assert cells_inc[(2, 2)]["goals"] == 1


# ---------------------------------------------------------------------------
# 3. Referees Tests
# ---------------------------------------------------------------------------


def test_referees_min_matches_scope_tournament_sync_and_no_mps_dilution(phase2a_db: sqlite3.Connection):
    cur = phase2a_db.cursor()
    cur.execute("INSERT INTO teams VALUES (10, 'Local FC', 'LOC', '#111111', NULL)")
    cur.execute("INSERT INTO teams VALUES (20, 'Visita FC', 'VIS', '#222222', NULL)")

    cur.executemany(
        "INSERT INTO referees (referee_id, name, slug, country) VALUES (?, ?, ?, 'Peru')",
        [
            (1, "Ref Regular", "ref-regular"),
            (2, "Ref Parcial", "ref-parcial"),
            (3, "Ref SinMPS", "ref-sin-mps"),
        ],
    )

    # Ref 1: 3 matches in 88529 (2 Apertura, 1 Clausura) + 1 match in legacy season 70962
    # Ref 2: 2 matches in 88529 (1 with mps, 1 WITHOUT mps -> partial coverage!)
    # Ref 3: 1 match in 88529 WITHOUT mps -> 0 mps coverage
    cur.executemany(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (301, 88529, "2026-03-01", 1, 10, 20, 1, 0, "played", 1),
            (302, 88529, "2026-04-01", 2, 10, 20, 2, 1, "played", 1),
            (303, 88529, "2026-08-01", 3, 10, 20, 0, 0, "played", 1),
            (304, 70962, "2025-05-01", 9, 10, 20, 3, 2, "played", 1),
            (305, 88529, "2026-03-10", 4, 10, 20, 1, 1, "played", 2),
            (306, 88529, "2026-04-10", 5, 10, 20, 0, 1, "played", 2),
            (307, 88529, "2026-03-15", 6, 10, 20, 2, 0, "played", 3),
        ],
    )

    # match_period_stats for Ref 1 (all 4 matches) and Ref 2 (ONLY match 305; match 306 omitted)
    mps_rows = [
        # Match 301 (Ap, Ref 1): 4Y 0R, 20F (1T: 1Y, 2T: 3Y)
        (301, 10, "ALL", 50.0, 4, 10, 2, 0, 1),
        (301, 20, "ALL", 50.0, 3, 10, 2, 0, 0),
        (301, 10, "1ST", 50.0, 2, 5, 1, 0, 1),
        (301, 20, "1ST", 50.0, 1, 5, 0, 0, 0),
        (301, 10, "2ND", 50.0, 2, 5, 1, 0, 0),
        (301, 20, "2ND", 50.0, 2, 5, 2, 0, 0),
        # Match 302 (Ap, Ref 1): 6Y 0R, 24F (1T: 2Y, 2T: 4Y)
        (302, 10, "ALL", 50.0, 4, 12, 3, 0, 2),
        (302, 20, "ALL", 50.0, 3, 12, 3, 0, 1),
        (302, 10, "1ST", 50.0, 2, 6, 1, 0, 1),
        (302, 20, "1ST", 50.0, 1, 6, 1, 0, 0),
        (302, 10, "2ND", 50.0, 2, 6, 2, 0, 1),
        (302, 20, "2ND", 50.0, 2, 6, 2, 0, 1),
        # Match 303 (Cl, Ref 1): 2Y 1R, 18F (1T: 0, 2T: 3)
        (303, 10, "ALL", 50.0, 4, 9, 1, 1, 0),
        (303, 20, "ALL", 50.0, 3, 9, 1, 0, 0),
        (303, 10, "1ST", 50.0, 2, 4, 0, 0, 0),
        (303, 20, "1ST", 50.0, 1, 4, 0, 0, 0),
        (303, 10, "2ND", 50.0, 2, 5, 1, 1, 0),
        (303, 20, "2ND", 50.0, 2, 5, 1, 0, 0),
        # Match 304 (Legacy 70962, Ref 1): 10Y 0R, 30F
        (304, 10, "ALL", 50.0, 4, 15, 5, 0, 3),
        (304, 20, "ALL", 50.0, 3, 15, 5, 0, 2),
        # Match 305 (Ap, Ref 2): 6Y 0R, 24F (1T: 2Y, 2T: 4Y); Match 306 has NO mps!
        (305, 10, "ALL", 50.0, 4, 12, 3, 0, 1),
        (305, 20, "ALL", 50.0, 3, 12, 3, 0, 1),
        (305, 10, "1ST", 50.0, 2, 6, 1, 0, 1),
        (305, 20, "1ST", 50.0, 1, 6, 1, 0, 0),
        (305, 10, "2ND", 50.0, 2, 6, 2, 0, 0),
        (305, 20, "2ND", 50.0, 2, 6, 2, 0, 1),
    ]
    cur.executemany("INSERT INTO match_period_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", mps_rows)
    phase2a_db.commit()

    # 1. Default GET /api/referees applies min_matches=3 -> only Ref 1
    r_default = client.get("/api/referees")
    assert r_default.status_code == 200
    refs_default = r_default.json()
    assert [r["referee_id"] for r in refs_default] == [1]
    assert refs_default[0]["is_sample_sufficient"] is True

    # 2. Override min_matches=1 returns all 3 refs with coherent is_sample_sufficient
    r_all = client.get("/api/referees?min_matches=1")
    assert r_all.status_code == 200
    by_ref = {r["referee_id"]: r for r in r_all.json()}
    assert set(by_ref.keys()) == {1, 2, 3}
    assert by_ref[1]["is_sample_sufficient"] is True
    assert by_ref[2]["is_sample_sufficient"] is False
    assert by_ref[3]["is_sample_sufficient"] is False

    # 3. Partial mps coverage on Ref 2: NO dilution by match 306 lacking mps!
    ref2 = by_ref[2]
    assert ref2["matches_count"] == 2
    assert ref2["stats_matches_count"] == 1
    assert ref2["yellow_cards_avg"] == pytest.approx(6.0, abs=1e-6)
    assert ref2["cards_avg"] == pytest.approx(6.0, abs=1e-6)
    assert ref2["cards_1t_avg"] == pytest.approx(2.0, abs=1e-6)
    assert ref2["cards_2t_avg"] == pytest.approx(4.0, abs=1e-6)
    assert ref2["fouls_avg"] == pytest.approx(24.0, abs=1e-6)
    assert ref2["over_4_5_cards_pct"] == pytest.approx(100.0, abs=1e-6)
    assert ref2["over_1_5_cards_1t_pct"] == pytest.approx(100.0, abs=1e-6)

    # 4. Zero mps coverage on Ref 3: strict None on mps-dependent averages
    ref3 = by_ref[3]
    assert ref3["matches_count"] == 1
    assert ref3["stats_matches_count"] == 0
    assert ref3["yellow_cards_avg"] is None
    assert ref3["red_cards_avg"] is None
    assert ref3["cards_avg"] is None
    assert ref3["fouls_avg"] is None
    assert ref3["over_4_5_cards_pct"] is None

    # 5. Detail endpoint synchronization: scope="season" (default) + tournament="Apertura" matches table row 1:1
    table_ap = client.get("/api/referees?tournament=Apertura&min_matches=1").json()
    ref1_table_ap = next(r for r in table_ap if r["referee_id"] == 1)
    detail_ap = client.get("/api/referees/1?tournament=Apertura&limit=10").json()
    assert detail_ap["referee"] == ref1_table_ap
    assert detail_ap["total_matches"] == 2
    assert [m["match_id"] for m in detail_ap["recent_matches"]] == [302, 301]

    # Default scope="season" excludes legacy season 70962 match 304 (3 matches, not 4)
    detail_season = client.get("/api/referees/1?limit=10").json()
    assert detail_season["total_matches"] == 3
    assert detail_season["referee"]["matches_count"] == 3
    assert 304 not in [m["match_id"] for m in detail_season["recent_matches"]]

    # scope="all" includes legacy season 70962 match 304 (4 matches)
    detail_all = client.get("/api/referees/1?scope=all&limit=10").json()
    assert detail_all["total_matches"] == 4
    assert detail_all["referee"]["matches_count"] == 4
    assert 304 in [m["match_id"] for m in detail_all["recent_matches"]]

    # Match without mps in detail.recent_matches preserves None (no COALESCE(..., 0))
    detail_ref2 = client.get("/api/referees/2?limit=10").json()
    m306 = next(m for m in detail_ref2["recent_matches"] if m["match_id"] == 306)
    assert m306["yellow_cards"] is None
    assert m306["red_cards"] is None
    assert m306["fouls"] is None
    assert m306["over_4_5_cards"] is None
    assert m306["yellow_cards_split"] is None


# ---------------------------------------------------------------------------
# 4. Expected Threat (xT) Zones & Rankings Tests
# ---------------------------------------------------------------------------


def test_xt_zones_p90_and_grid_metadata_plus_rankings_psx_minutes_and_gk_filter(phase2a_db: sqlite3.Connection):
    cur = phase2a_db.cursor()
    cur.execute("INSERT INTO teams VALUES (1, 'Club xT', 'xT', '#004422', NULL)")
    cur.execute("INSERT INTO matches VALUES (501, 88529, '2026-04-10', 4, 1, 1, 2, 0, 'played', NULL)")
    cur.execute("INSERT INTO matches VALUES (502, 88529, '2026-04-17', 5, 1, 1, 1, 0, 'played', NULL)")

    # 96-cell grid with explicit non-zero total_actions & shots_count metadata
    for col in range(12):
        for row in range(8):
            x_min, x_max = col * (100.0 / 12.0), (col + 1) * (100.0 / 12.0)
            y_min, y_max = row * 12.5, (row + 1) * 12.5
            cur.execute(
                """
                INSERT INTO xt_grid_cells (
                    season_id, model_version, col_idx, row_idx, x_min, x_max, y_min, y_max,
                    shots_count, total_actions, xt_value, calculated_at
                ) VALUES (88529, 'v1.1-xt', ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-01-01')
                """,
                (col, row, x_min, x_max, y_min, y_max, col * 10 + row, 500 + col * 100 + row, 0.01 * col),
            )

    # Players:
    # 10: Outfield qualified in both pss (540) and psx (450) -> reported minutes_played must be 450
    # 11: Outfield qualified in pss (540) but NOT in psx (360 < 450) -> excluded at min_minutes=450
    # 12: Goalkeeper with high xt_total_pos_p90 (0.800) -> included when exclude_goalkeepers=False, excluded when True
    # 13: Outfield with 0 tracked minutes -> cell xt_total_pos_p90 must be None
    cur.executemany(
        "INSERT INTO players VALUES (?, 1, ?, '2000-01-01', 'Peru', ?, ?, 10, 178, 'right')",
        [
            (10, "Outfield Qualified", "CM", "Midfielder"),
            (11, "Outfield LowPsx", "RW", "Forward"),
            (12, "Keeper Sweeper", "GK", "Goalkeeper"),
            (13, "Zero Min Player", "ST", "Forward"),
        ],
    )
    cur.executemany(
        "INSERT INTO player_season_stats VALUES (?, 1, ?, ?, 85.0)",
        [
            (10, 540, 5),
            (11, 540, 8),
            (12, 900, 0),
            (13, 0, 0),
        ],
    )
    cur.executemany(
        "INSERT INTO player_season_xt VALUES (?, 88529, 1, ?, 1.0, 0.9, 0.1, 0.5, 0.4, 1.5, 1.3, ?, 0.30, 0.15, 0.40, 10, 5, 'v1.1-xt', '2026-01-01')",
        [
            (10, 450, 0.450),
            (11, 360, 0.900),
            (12, 900, 0.800),
        ],
    )

    # Tracked match minutes & events for Player 10: 180 mins across matches 501 + 502 (both have passes)
    cur.execute("INSERT INTO player_match_stats VALUES (501, 10, 1, 90)")
    cur.execute("INSERT INTO player_match_stats VALUES (502, 10, 1, 90)")
    # Pass col 6 -> col 9: delta = +0.03; Carry col 5 -> col 8: delta = +0.03 -> total = 0.06 in 180 min -> p90 = 0.03
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (501, 10, 55.0, 50.0, 80.0, 50.0, 1)")
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (502, 10, 55.0, 50.0, 55.0, 50.0, 1)")
    cur.execute("INSERT INTO player_ball_carries (match_id, player_id, x_start, y_start, x_end, y_end) VALUES (501, 10, 45.0, 50.0, 70.0, 50.0)")
    phase2a_db.commit()

    # 1. GET /api/players/10/xt-zones
    rz = client.get("/api/players/10/xt-zones")
    assert rz.status_code == 200
    zdata = rz.json()
    assert zdata["minutes_played"] == 180
    assert zdata["shrinkage_m"] == pytest.approx(10.0, abs=1e-6)
    assert zdata["xt_total_pos_p90"] == pytest.approx(0.03, abs=1e-6)
    assert len(zdata["cells"]) == 96

    # Sum of cell xt_total_pos_p90 == response xt_total_pos_p90
    assert sum(c["xt_total_pos_p90"] for c in zdata["cells"]) == pytest.approx(zdata["xt_total_pos_p90"], abs=1e-6)
    c64 = next(c for c in zdata["cells"] if c["col_idx"] == 6 and c["row_idx"] == 4)
    assert c64["xt_total_pos"] == pytest.approx(0.03, abs=1e-6)
    assert c64["xt_total_pos_p90"] == pytest.approx(0.015, abs=1e-6)
    assert c64["total_actions"] == 500 + 6 * 100 + 4
    assert c64["shots_count"] == 6 * 10 + 4

    # Player 13 with 0 minutes: cell xt_total_pos_p90 is None
    rz0 = client.get("/api/players/13/xt-zones")
    assert rz0.status_code == 200
    assert all(c["xt_total_pos_p90"] is None for c in rz0.json()["cells"])

    # 2. GET /api/rankings/players?stat=xt_total_pos_p90 (default exclude_goalkeepers=False)
    rr_default = client.get("/api/rankings/players?stat=xt_total_pos_p90&min_minutes=450&limit=10")
    assert rr_default.status_code == 200
    rows_default = rr_default.json()
    # Player 11 (pss=540, psx=360) MUST be excluded; Player 12 (GK) and Player 10 (psx=450) included
    assert [r["player_id"] for r in rows_default] == [12, 10]
    p10_row = next(r for r in rows_default if r["player_id"] == 10)
    assert p10_row["minutes_played"] == 450  # psx.minutes_played, NOT pss.minutes_played (540)

    # 3. exclude_goalkeepers=True excludes GK Player 12
    rr_no_gk = client.get("/api/rankings/players?stat=xt_total_pos_p90&min_minutes=450&exclude_goalkeepers=true&limit=10")
    assert rr_no_gk.status_code == 200
    assert [r["player_id"] for r in rr_no_gk.json()] == [10]

    # 4. Non-xT stats keep using pss.minutes_played and preserve default behavior
    rr_goals = client.get("/api/rankings/players?stat=goals&min_minutes=450&limit=10")
    assert rr_goals.status_code == 200
    goals_by_id = {r["player_id"]: r for r in rr_goals.json()}
    assert {10, 11, 12}.issubset(goals_by_id.keys())
    assert goals_by_id[10]["minutes_played"] == 540  # pss.minutes_played untouched for non-xT


# ---------------------------------------------------------------------------
# 5. Live Read-Only Invariants against liga1.db
# ---------------------------------------------------------------------------


@requires_db
def test_live_phase2a_invariants():
    # Teams metrics: 18 clubs, new /pj fields & non-zero hyphenated set_piece_xg
    tm_resp = client.get("/api/teams/metrics")
    assert tm_resp.status_code == 200
    teams = tm_resp.json()
    assert len(teams) == 18
    for t in teams:
        assert t["shots_per_match"] is not None and t["shots_per_match"] > 0
        assert t["shots_conceded_per_match"] is not None and t["shots_conceded_per_match"] > 0
        assert t["npxg_per_match"] is not None and t["npxg_per_match"] > 0
        assert t["npxg_xt_pg"] is not None and t["npxg_xt_pg"] > 0
        assert t["high_recoveries_per_match"] is not None
        assert t["defensive_actions_per_match"] is not None
        assert t["passes_into_box_per_match"] is not None
        assert t["npxg_per_shot"] is not None and 0.03 <= t["npxg_per_shot"] <= 0.30
        assert t["set_piece_xg"] is not None and t["set_piece_xg"] > 0

    # Shot zones: Universitario (2305) excludes penalties by default & rectangular box > 60%
    sz_np = client.get("/api/teams/2305/shot-zones").json()
    sz_all = client.get("/api/teams/2305/shot-zones?include_penalties=true").json()
    assert sz_np["include_penalties"] is False
    assert sz_all["include_penalties"] is True
    assert sz_np["total_shots_taken"] < sz_all["total_shots_taken"]
    assert sz_np["tactics_taken"]["pct_inside_box"] > 60.0

    # Referees: default min_matches=3 excludes 1-2 match refs; detail matches table row
    refs_min3 = client.get("/api/referees").json()
    refs_min1 = client.get("/api/referees?min_matches=1").json()
    assert len(refs_min3) < len(refs_min1)
    assert all(r["matches_count"] >= 3 and r["is_sample_sufficient"] for r in refs_min3)
    sample_ref = refs_min3[0]
    detail = client.get(f"/api/referees/{sample_ref['referee_id']}").json()
    assert detail["referee"] == sample_ref
    assert detail["total_matches"] == sample_ref["matches_count"]

    # xT rankings + zones consistency
    xt_no_gk = client.get("/api/rankings/players?stat=xt_total_pos_p90&min_minutes=450&exclude_goalkeepers=true&limit=500").json()
    assert len(xt_no_gk) > 0
    assert all(r["position_group"] != "Goalkeeper" for r in xt_no_gk)
    top_player = xt_no_gk[0]
    xz = client.get(f"/api/players/{top_player['player_id']}/xt-zones").json()
    assert xz["minutes_played"] == top_player["minutes_played"]
    assert all(c["total_actions"] > 0 for c in xz["cells"])
    assert sum(c["xt_total_pos_p90"] for c in xz["cells"]) == pytest.approx(xz["xt_total_pos_p90"], abs=1e-4)
