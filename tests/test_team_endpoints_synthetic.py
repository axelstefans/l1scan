"""
Synthetic in-memory unit tests for Team endpoints (`get_team_metrics`, `get_team_shot_zones`,
`get_team_matches`) using SQLite `:memory:` and `app.dependency_overrides[get_db]`.

Validates exact arithmetic without any dependency on live `liga1.db` snapshots.
"""

import sqlite3
from fastapi.testclient import TestClient

from api.main import app
from api.core.database import get_db


def _create_synthetic_team_db() -> sqlite3.Connection:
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

        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            season_id INTEGER NOT NULL,
            match_date TEXT NOT NULL,
            round INTEGER,
            home_team_id INTEGER NOT NULL,
            away_team_id INTEGER NOT NULL,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT NOT NULL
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
            goals_for INTEGER NOT NULL,
            goals_against INTEGER NOT NULL,
            result TEXT NOT NULL,
            points INTEGER NOT NULL,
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

        INSERT INTO teams VALUES (101, 'Alianza Demo', 'Alianza', '#001133', NULL);
        INSERT INTO teams VALUES (102, 'Rival Uno FC', 'Rival Uno', '#aa0000', NULL);
        INSERT INTO teams VALUES (103, 'Rival Dos FC', 'Rival Dos', '#008800', NULL);
        """
    )

    # Insert 3 played matches in 2026 (season_id=88529):
    # M1: Apertura home win 2-1 vs 102 (2026-03-10, F5)
    # M2: Apertura away draw 1-1 vs 103 (2026-04-02, F9)
    # M3: Clausura home win 3-0 vs 102 (2026-09-15, F4)
    matches = [
        (1001, 88529, "2026-03-10", 5, 101, 102, 2, 1, "played"),
        (1002, 88529, "2026-04-02", 9, 103, 101, 1, 1, "played"),
        (1003, 88529, "2026-09-15", 4, 101, 102, 3, 0, "played"),
    ]
    cur.executemany("INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", matches)

    # Team 101 match metrics (exact inputs for W/D/L, points, goals, PPDA, xG)
    tmm_rows = [
        # (match_id, season_id, tournament, match_date, round, team_id, opp, is_home, gf, ga, res, pts,
        #  sh_f, sh_a, xg_f, xg_a, npxg_f, opp_own_half, def_high, prog_p)
        (1001, 88529, "Apertura", "2026-03-10", 5, 101, 102, 1, 2, 1, "W", 3, 10, 6, 1.80, 0.70, 1.80, 90, 10, 40),
        (1002, 88529, "Apertura", "2026-04-02", 9, 101, 103, 0, 1, 1, "D", 1, 8, 8, 1.10, 1.00, 1.10, 80, 10, 30),
        (1003, 88529, "Clausura", "2026-09-15", 4, 101, 102, 1, 3, 0, "W", 3, 14, 4, 2.50, 0.40, 1.71, 70, 10, 50),
        # Opponent rows so table isn't single-team
        (1001, 88529, "Apertura", "2026-03-10", 5, 102, 101, 0, 1, 2, "L", 0, 6, 10, 0.70, 1.80, 0.70, 120, 10, 20),
        (1002, 88529, "Apertura", "2026-04-02", 9, 103, 101, 1, 1, 1, "D", 1, 8, 8, 1.00, 1.10, 1.00, 100, 10, 25),
        (1003, 88529, "Clausura", "2026-09-15", 4, 102, 101, 0, 0, 3, "L", 0, 4, 14, 0.40, 2.50, 0.40, 150, 10, 15),
    ]
    cur.executemany(
        """
        INSERT INTO team_match_metrics (
            match_id, season_id, tournament, match_date, round, team_id, opponent_team_id,
            is_home, goals_for, goals_against, result, points,
            shots_for, shots_against, xg_for, xg_against, npxg_for,
            opp_passes_own_half, defensive_actions_high, progressive_passes,
            shot_dist_sum_for, shot_dist_count_for,
            passes_total, passes_completed, opp_passes_completed,
            final_third_passes_for, final_third_passes_against
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 100.0, 10, 400, 320, 280, 80, 40)
        """,
        tmm_rows,
    )

    # Synthetic shots for M1 (1001, home=101) and M3 (1003, home=101):
    # Zone 7 corresponds to row 1 (6 <= coord_x < 12) and col 2 (40 <= coord_y < 60)
    shots = [
        # Team 101 taken (4 shots): 2 in zone 7 (1 goal, 1 save), 1 in zone 0 (x=4, y=10), 1 corner goal in zone 12 (x=15, y=50)
        (1, 1001, 1, 88529, 1, 8.0, 50.0, 8.0, "open_play", "goal", 0.45),
        (2, 1001, 1, 88529, 1, 10.0, 45.0, 10.5, "open_play", "save", 0.25),
        (3, 1003, 1, 88529, 1, 4.0, 10.0, 28.0, "open_play", "miss", 0.05),
        (4, 1003, 1, 88529, 1, 15.0, 50.0, 15.0, "corner", "goal", 0.15),
        # Team 101 conceded (2 shots against when is_home=1 -> opp is_home=0 in M1): 1 in zone 7, 1 in zone 17 (x=20, y=50)
        (5, 1001, 2, 88529, 0, 9.0, 52.0, 9.1, "open_play", "goal", 0.35),
        (6, 1001, 2, 88529, 0, 20.0, 50.0, 20.0, "set_piece", "miss", 0.06),
    ]
    for sid, mid, pid, sea, ih, cx, cy, dist, sit, stype, xg in shots:
        cur.execute(
            "INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, mid, pid, sea, ih, cx, cy, dist, sit, stype),
        )
        cur.execute("INSERT INTO player_shots_xg VALUES (?, ?)", (sid, xg))

    conn.commit()
    return conn


def test_synthetic_team_metrics_all_and_tournament_partition():
    db = _create_synthetic_team_db()

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)

        all_teams = client.get("/api/teams/metrics").json()
        ap_teams = client.get("/api/teams/metrics?tournament=Apertura").json()
        cl_teams = client.get("/api/teams/metrics?tournament=Clausura").json()

        t_all = next(t for t in all_teams if t["team_id"] == 101)
        t_ap = next(t for t in ap_teams if t["team_id"] == 101)
        t_cl = next(t for t in cl_teams if t["team_id"] == 101)

        # Exact cumulative arithmetic: 2W, 1D, 0L -> 7 pts, 6 GF, 2 GA, PPDA = 240/30 = 8.0
        assert t_all["matches_played"] == 3
        assert (t_all["wins"], t_all["draws"], t_all["losses"]) == (2, 1, 0)
        assert t_all["points"] == 7
        assert (t_all["goals_scored"], t_all["goals_conceded"]) == (6, 2)
        assert t_all["ppda"] == 8.0
        assert t_all["set_piece_xg"] == 0.15
        assert t_all["progressive_passes"] == 120

        # Exact Apertura (1W 1D = 4 pts, 3-2) + Clausura (1W = 3 pts, 3-0) == All
        assert (t_ap["matches_played"], t_ap["points"], t_ap["goals_scored"], t_ap["goals_conceded"]) == (2, 4, 3, 2)
        assert (t_cl["matches_played"], t_cl["points"], t_cl["goals_scored"], t_cl["goals_conceded"]) == (1, 3, 3, 0)
        for field in ("matches_played", "wins", "draws", "losses", "points", "goals_scored", "goals_conceded"):
            assert t_ap[field] + t_cl[field] == t_all[field]
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def test_synthetic_team_shot_zones_exact_bins_and_totals():
    db = _create_synthetic_team_db()

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)

        resp = client.get("/api/teams/101/shot-zones")
        assert resp.status_code == 200
        data = resp.json()

        assert data["team_id"] == 101
        assert data["total_shots_taken"] == 4
        assert data["total_shots_conceded"] == 2
        assert len(data["shots_taken"]) == 30
        assert len(data["shots_conceded"]) == 30

        # Zone 7 (row=1, col=2): 2 taken (1 goal, xG=0.70), 1 conceded (1 goal, xG=0.35)
        z7_taken = next(z for z in data["shots_taken"] if z["zone_id"] == 7)
        assert (z7_taken["row"], z7_taken["col"]) == (1, 2)
        assert z7_taken["count"] == 2
        assert z7_taken["goals"] == 1
        assert round(z7_taken["xg"], 2) == 0.70

        z7_conceded = next(z for z in data["shots_conceded"] if z["zone_id"] == 7)
        assert z7_conceded["count"] == 1
        assert z7_conceded["goals"] == 1

        # Clausura subset check: only shots 3 & 4 in M3
        resp_cl = client.get("/api/teams/101/shot-zones?tournament=Clausura")
        assert resp_cl.status_code == 200
        assert resp_cl.json()["total_shots_taken"] == 2
        assert resp_cl.json()["total_shots_conceded"] == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def test_synthetic_team_matches_count_order_and_schema():
    db = _create_synthetic_team_db()

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)

        resp_all = client.get("/api/teams/101/matches")
        assert resp_all.status_code == 200
        matches = resp_all.json()
        assert len(matches) == 3

        # Ordered DESC by match_date: 2026-09-15 (Clausura) first
        assert [m["match_id"] for m in matches] == [1003, 1002, 1001]
        assert matches[0]["tournament"] == "Clausura"
        assert matches[0]["date"] == "2026-09-15"
        assert matches[0]["is_home"] is True
        assert (matches[0]["team_score"], matches[0]["opponent_score"]) == (3, 0)
        assert matches[0]["label"] == "F4: vs Rival Uno (3-0)"

        ap_matches = client.get("/api/teams/101/matches?tournament=Apertura").json()
        cl_matches = client.get("/api/teams/101/matches?tournament=Clausura").json()
        assert len(ap_matches) == 2 and len(cl_matches) == 1
        assert len(ap_matches) + len(cl_matches) == len(matches)
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()
