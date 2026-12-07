"""
Synthetic `:memory:` arithmetic tests and drift-proof structural invariants for Expected Threat (xT)
API endpoints (`/players/{id}/xt-zones`, `/players/{id}/season-stats`, `/rankings/players`, `/teams/metrics`).
"""

import os
import sqlite3
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.core.database import get_db

client = TestClient(app)


def _create_synthetic_xt_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.executescript(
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

        CREATE TABLE player_market_values (
            player_id INTEGER PRIMARY KEY,
            market_value_eur INTEGER,
            market_value_str TEXT
        );

        CREATE TABLE player_role_groups (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            classified_minutes INTEGER DEFAULT 0
        );

        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            season_id INTEGER NOT NULL,
            match_date TEXT NOT NULL,
            round INTEGER,
            home_team_id INTEGER,
            away_team_id INTEGER,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT NOT NULL
        );

        CREATE TABLE player_match_stats (
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            minutes_played INTEGER
        );

        CREATE TABLE player_season_stats (
            player_id INTEGER PRIMARY KEY,
            minutes_played INTEGER,
            accurate_passes_percentage REAL
        );

        CREATE TABLE player_season_percentiles (
            player_id INTEGER PRIMARY KEY,
            xt_total_pos_pct REAL,
            xt_pass_pos_pct REAL,
            xt_carry_pos_pct REAL
        );

        CREATE TABLE player_season_role_percentiles (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            cohort_size INTEGER,
            xt_total_pos_pct REAL,
            xt_pass_pos_pct REAL,
            xt_carry_pos_pct REAL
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
            goals_for INTEGER NOT NULL DEFAULT 0,
            goals_against INTEGER NOT NULL DEFAULT 0,
            result TEXT NOT NULL DEFAULT 'W',
            points INTEGER NOT NULL DEFAULT 3,
            shots_for INTEGER NOT NULL DEFAULT 0,
            shots_against INTEGER NOT NULL DEFAULT 0,
            shots_on_target_for INTEGER NOT NULL DEFAULT 0,
            shots_on_target_against INTEGER NOT NULL DEFAULT 0,
            shots_inside_box_for INTEGER NOT NULL DEFAULT 0,
            shots_inside_box_against INTEGER NOT NULL DEFAULT 0,
            shots_outside_box_for INTEGER NOT NULL DEFAULT 0,
            shots_outside_box_against INTEGER NOT NULL DEFAULT 0,
            xg_for REAL NOT NULL DEFAULT 0.0,
            xg_against REAL NOT NULL DEFAULT 0.0,
            npxg_for REAL NOT NULL DEFAULT 0.0,
            npxg_against REAL NOT NULL DEFAULT 0.0,
            shot_dist_sum_for REAL NOT NULL DEFAULT 0.0,
            shot_dist_count_for INTEGER NOT NULL DEFAULT 0,
            passes_total INTEGER NOT NULL DEFAULT 0,
            passes_completed INTEGER NOT NULL DEFAULT 0,
            opp_passes_total INTEGER NOT NULL DEFAULT 0,
            opp_passes_completed INTEGER NOT NULL DEFAULT 0,
            forward_passes INTEGER NOT NULL DEFAULT 0,
            progressive_passes INTEGER NOT NULL DEFAULT 0,
            final_third_passes_for INTEGER NOT NULL DEFAULT 0,
            final_third_passes_against INTEGER NOT NULL DEFAULT 0,
            passes_into_box INTEGER NOT NULL DEFAULT 0,
            crosses_completed INTEGER NOT NULL DEFAULT 0,
            progressive_carries INTEGER NOT NULL DEFAULT 0,
            successful_dribbles INTEGER NOT NULL DEFAULT 0,
            opp_passes_own_half INTEGER NOT NULL DEFAULT 0,
            defensive_actions_high INTEGER NOT NULL DEFAULT 0,
            high_recoveries INTEGER NOT NULL DEFAULT 0,
            tackles INTEGER NOT NULL DEFAULT 0,
            interceptions INTEGER NOT NULL DEFAULT 0,
            clearances INTEGER NOT NULL DEFAULT 0,
            defensive_actions INTEGER NOT NULL DEFAULT 0,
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
        """
    )

    cur.execute("INSERT INTO teams VALUES (1, 'Club Alfa', 'Alfa', '#112233', NULL)")
    cur.execute("INSERT INTO teams VALUES (2, 'Club Beta', 'Beta', '#445566', NULL)")

    # 96-cell grid (12x8) with simple monotonic xT = 0.01 * col_idx
    for col in range(12):
        for row in range(8):
            x_min, x_max = col * (100.0 / 12.0), (col + 1) * (100.0 / 12.0)
            y_min, y_max = row * 12.5, (row + 1) * 12.5
            cur.execute(
                "INSERT INTO xt_grid_cells (season_id, model_version, col_idx, row_idx, x_min, x_max, y_min, y_max, xt_value, calculated_at) VALUES (88529, 'v1.1-xt', ?, ?, ?, ?, ?, ?, ?, '2026-01-01')",
                (col, row, x_min, x_max, y_min, y_max, 0.01 * col),
            )

    cur.execute("INSERT INTO matches VALUES (501, 88529, '2026-08-10', 3, 1, 2, 2, 0, 'played')")
    cur.execute("INSERT INTO matches VALUES (502, 88529, '2026-08-17', 4, 2, 1, 1, 1, 'played')")

    # Player 10: 900 mins, higher xt_total_pos_p90 (0.600); Player 20: 900 mins, lower (0.300)
    cur.execute("INSERT INTO players VALUES (10, 1, 'Leader xT', '2000-01-01', 'Peru', 'RW', 'Midfielder', 7, 175, 'right')")
    cur.execute("INSERT INTO players VALUES (20, 2, 'Second xT', '2001-01-01', 'Peru', 'CM', 'Midfielder', 8, 178, 'right')")
    cur.execute("INSERT INTO player_role_groups VALUES (10, 'Winger', 900)")
    cur.execute("INSERT INTO player_role_groups VALUES (20, 'Central Mid', 900)")
    cur.execute("INSERT INTO player_season_stats VALUES (10, 900, 82.5)")
    cur.execute("INSERT INTO player_season_stats VALUES (20, 900, 85.0)")
    cur.execute("INSERT INTO player_season_percentiles VALUES (10, 95.0, 90.0, 92.0)")
    cur.execute("INSERT INTO player_season_percentiles VALUES (20, 60.0, 65.0, 50.0)")
    cur.execute("INSERT INTO player_season_xt VALUES (10, 88529, 1, 900, 4.0, 3.5, 0.2, 2.0, 1.9, 6.0, 5.4, 0.600, 0.400, 0.200, 0.540, 25, 12, 'v1.1-xt', '2026-01-01')")
    cur.execute("INSERT INTO player_season_xt VALUES (20, 88529, 2, 900, 2.0, 1.5, 0.1, 1.0, 0.9, 3.0, 2.4, 0.300, 0.200, 0.100, 0.240, 14, 7, 'v1.1-xt', '2026-01-01')")
    cur.execute("INSERT INTO player_match_stats VALUES (501, 10, 1, 90)")

    # Spatial events for Player 10 in match 501 (col 6 -> col 9: +0.03 pass; col 5 -> col 8: +0.03 carry; corner at x=99, y=1 excluded)
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (501, 10, 55.0, 50.0, 80.0, 50.0, 1)")
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (501, 10, 99.0, 1.0, 90.0, 50.0, 1)")
    cur.execute("INSERT INTO player_ball_carries (match_id, player_id, x_start, y_start, x_end, y_end) VALUES (501, 10, 45.0, 50.0, 70.0, 50.0)")

    # Team 1 xT match metrics across 2 matches: total_pos = 1.2 + 0.8 = 2.0, pg = 1.0
    cur.execute(
        """
        INSERT INTO team_match_metrics (
            match_id, season_id, tournament, match_date, round, team_id, opponent_team_id, is_home,
            xt_pass_pos, xt_carry_pos, xt_total_pos, xt_total_net, xt_against_pos, xt_against_net
        ) VALUES
        (501, 88529, 'Clausura', '2026-08-10', 3, 1, 2, 1, 0.800, 0.400, 1.200, 0.900, 0.500, 0.300),
        (502, 88529, 'Clausura', '2026-08-17', 4, 1, 2, 0, 0.500, 0.300, 0.800, 0.500, 0.700, 0.400)
        """
    )

    conn.commit()
    return conn


def test_synthetic_xt_zones_rankings_and_teams_arithmetic():
    db = _create_synthetic_xt_db()

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        # 1. Zones endpoint: exact 96 cells, G1 corner exclusion, sum consistency
        rz = client.get("/api/v1/players/10/xt-zones")
        assert rz.status_code == 200
        zdata = rz.json()
        assert len(zdata["cells"]) == 96
        assert zdata["prog_xt_passes"] == 1
        assert zdata["prog_xt_carries"] == 1
        assert abs(zdata["xt_pass_pos"] - 0.03) < 1e-6
        assert abs(zdata["xt_carry_pos"] - 0.03) < 1e-6
        assert abs(zdata["xt_total_pos"] - 0.06) < 1e-6
        assert abs(sum(c["xt_total_pos"] for c in zdata["cells"]) - zdata["xt_total_pos"]) < 1e-6

        # 2. Rankings endpoint: sorted descending by xt_total_pos_p90
        rr = client.get("/api/v1/rankings/players?stat=xt_total_pos_p90&min_minutes=450&limit=5")
        assert rr.status_code == 200
        ranks = rr.json()
        assert [(r["player_id"], r["rank"], r["value"]) for r in ranks] == [
            (10, 1, 0.6),
            (20, 2, 0.3),
        ]

        # 3. Teams metrics xT aggregation: sum and per-game averages
        rt = client.get("/api/v1/teams/metrics")
        assert rt.status_code == 200
        t1 = next(t for t in rt.json() if t["team_id"] == 1)
        assert abs(t1["xt_pass_pos"] - 1.3) < 1e-6
        assert abs(t1["xt_carry_pos"] - 0.7) < 1e-6
        assert abs(t1["xt_total_pos"] - 2.0) < 1e-6
        assert t1["xt_matches_played"] == 2
        assert abs(t1["xt_pass_pos_pg"] - 0.65) < 1e-6
        assert abs(t1["xt_carry_pos_pg"] - 0.35) < 1e-6
        assert abs(t1["xt_total_pos_pg"] - 1.0) < 1e-6
        assert abs(t1["xt_total_net_pg"] - 0.7) < 1e-6
        assert abs(t1["xt_against_pos"] - 1.2) < 1e-6
        assert abs(t1["xt_against_pos_pg"] - 0.6) < 1e-6
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def test_live_xt_rankings_zones_and_season_stats_invariants():
    if not os.path.exists("liga1.db"):
        pytest.skip("liga1.db not available in test environment")

    for stat in ("xt_total_pos_p90", "xt_pass_pos_p90", "xt_carry_pos_p90", "xt_total_net_p90"):
        resp = client.get(f"/api/v1/rankings/players?stat={stat}&min_minutes=450&limit=5")
        assert resp.status_code == 200
        rows = resp.json()
        assert len(rows) == 5
        assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5]
        vals = [float(r["value"]) for r in rows]
        assert vals == sorted(vals, reverse=True)
        assert all(r["minutes_played"] >= 450 for r in rows)

    leader_id = client.get("/api/v1/rankings/players?stat=xt_total_pos_p90&min_minutes=450&limit=1").json()[0]["player_id"]

    rz = client.get(f"/api/v1/players/{leader_id}/xt-zones")
    assert rz.status_code == 200
    zdata = rz.json()
    assert zdata["model_version"] == "v1.1-xt"
    assert len(zdata["cells"]) == 96
    assert [(c["col_idx"], c["row_idx"]) for c in zdata["cells"]] == sorted((c["col_idx"], c["row_idx"]) for c in zdata["cells"])
    assert abs(sum(c["xt_total_pos"] for c in zdata["cells"]) - zdata["xt_total_pos"]) < 1e-5
    assert abs(sum(c["xt_total_net"] for c in zdata["cells"]) - zdata["xt_total_net"]) < 1e-5
    assert abs((zdata["xt_pass_pos"] + zdata["xt_carry_pos"]) - zdata["xt_total_pos"]) < 1e-4

    rs = client.get(f"/api/v1/players/{leader_id}/season-stats?percentile_basis=role")
    assert rs.status_code == 200
    sdata = rs.json()
    assert sdata["xt_total_pos_p90"] >= 0.0
    assert sdata["xt_pass_pos_p90"] >= 0.0
    assert sdata["xt_carry_pos_p90"] >= 0.0
    for pct_key in ("xt_total_pos_pct", "xt_pass_pos_pct", "xt_carry_pos_pct"):
        assert 0.0 <= sdata[pct_key] <= 100.0

    assert client.get("/api/v1/players/999999999/xt-zones").status_code == 404


def test_live_teams_metrics_xt_invariants():
    if not os.path.exists("liga1.db"):
        pytest.skip("liga1.db not available in test environment")

    for tourn_param in ("", "?tournament=Apertura", "?tournament=Clausura"):
        resp = client.get(f"/api/v1/teams/metrics{tourn_param}")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 18

        for team in data:
            assert team["xt_matches_played"] is not None and team["xt_matches_played"] > 0
            assert team["xt_total_pos"] is not None
            assert team["xt_against_pos"] is not None
            assert team["xt_pass_pos"] is not None
            assert team["xt_carry_pos"] is not None
            assert team["xt_total_net"] is not None
            assert team["xt_against_net"] is not None
            assert team["xt_total_pos"] > 0.0
            assert team["xt_against_pos"] > 0.0
            assert team["xt_pass_pos_pg"] >= 0.0
            assert team["xt_carry_pos_pg"] >= 0.0
            assert team["xt_total_pos_pg"] >= 0.0
            assert team["xt_total_net_pg"] is not None
            assert team["xt_against_pos_pg"] >= 0.0
            assert abs(team["xt_total_pos"] - (team["xt_pass_pos"] + team["xt_carry_pos"])) <= 1e-2
            assert abs(team["xt_total_pos_pg"] - (team["xt_pass_pos_pg"] + team["xt_carry_pos_pg"])) <= 0.002
