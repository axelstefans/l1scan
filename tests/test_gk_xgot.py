"""Unit and integration tests for real Flashscore GK `xGOT Faced` & `Goals Prevented`
across `api/repositories/gk_repo.py` and `api/repositories/ranking_repo.py`.
"""

import os
import sqlite3
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.core.tournaments import fetch_gk_xgot_stats
from api.repositories.gk_repo import get_goalkeeper_profile
from api.repositories.ranking_repo import get_player_rankings

client = TestClient(app)

requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


@pytest.fixture
def synthetic_gk_xgot_db():
    """Minimal in-memory SQLite DB covering all 3 Flashscore xGOT assignment cases."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row

    conn.executescript(
        """
        CREATE TABLE teams (team_id INTEGER PRIMARY KEY, name TEXT, logo_url TEXT);
        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            name TEXT,
            team_id INTEGER,
            position_group TEXT,
            position TEXT,
            date_of_birth TEXT
        );
        CREATE TABLE player_role_groups (player_id INTEGER PRIMARY KEY, role_group TEXT);
        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            season_id INTEGER,
            match_date TEXT,
            home_team_id INTEGER,
            away_team_id INTEGER,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT
        );
        CREATE TABLE match_goal_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            player_name TEXT,
            minute INTEGER,
            period TEXT,
            incident_type TEXT
        );
        CREATE TABLE team_match_metrics (
            match_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            team_id INTEGER
        );
        CREATE TABLE player_match_stats (
            match_id INTEGER,
            player_id INTEGER,
            team_id INTEGER,
            minutes_played INTEGER,
            was_substitute INTEGER
        );
        CREATE TABLE player_season_stats (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER,
            appearances INTEGER,
            started INTEGER,
            minutes_played INTEGER,
            saves INTEGER,
            clean_sheets INTEGER,
            saved_shots_inside_box INTEGER,
            saved_shots_outside_box INTEGER,
            goals_conceded_inside_box INTEGER,
            goals_conceded_outside_box INTEGER,
            high_claims INTEGER,
            runs_out INTEGER,
            successful_runs_out INTEGER,
            punches INTEGER,
            accurate_passes_percentage REAL,
            accurate_long_balls_percentage REAL,
            error_lead_to_shot INTEGER,
            error_lead_to_goal INTEGER
        );
        CREATE TABLE player_season_xt (player_id INTEGER, season_id INTEGER, xt_pass_pos_p90 REAL);
        CREATE TABLE player_shots (
            shot_id INTEGER PRIMARY KEY,
            match_id INTEGER,
            season_id INTEGER,
            is_home INTEGER,
            coord_x REAL,
            coord_y REAL,
            goal_mouth_y REAL,
            goal_mouth_z REAL,
            goal_mouth_location TEXT,
            shot_type TEXT,
            situation TEXT,
            body_part TEXT
        );
        CREATE TABLE player_shots_xg (shot_id INTEGER PRIMARY KEY, calculated_xg REAL);
        CREATE TABLE player_defensive_actions (
            id INTEGER PRIMARY KEY,
            match_id INTEGER,
            player_id INTEGER,
            x REAL,
            y REAL,
            action_type TEXT
        );
        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            period TEXT,
            xgot_faced REAL,
            goals_prevented REAL,
            shots_total INTEGER,
            saves INTEGER
        );
        """
    )

    conn.executemany("INSERT INTO teams VALUES (?, ?, ?)", [(1, "Club A", None), (2, "Club B", None)])
    conn.executemany(
        "INSERT INTO players VALUES (?, ?, ?, 'Goalkeeper', 'G', '1995-01-01')",
        [
            (101, "Starter GK", 1),
            (102, "Backup GK", 1),
            (201, "Away GK", 2),
        ],
    )
    # 8 matches in season 88529 (Club A is home team_id=1, so away_score = official_gc for Club A):
    # M1 (Ap): Case 1 — single GK 101 (90m), score 2-1 -> ALL xgot=1.80, effective_gp=1.80-1=+0.80
    # M2 (Cl): Case 2 — exact 45/45 HT swap (101 starter=0 -> 1T xgot=0.60, gp=+0.60; 102 sub=1 -> 2T xgot=1.20, gp=-0.80)
    # M3 (Cl): Case 3a — intra-half swap (101 30m, 102 60m) -> MUST be excluded from numerator AND xgot_minutes
    # M4 (Cl): Case 3b — single GK 101 (90m) missing Flashscore row -> MUST be excluded from xgot_minutes
    # M5 (Cl): Case 3c — exact 45/45 HT swap where 2T is NULL -> BOTH halves MUST be excluded
    # M6 (Ap): Spurious all-zeros Flashscore row (xgot=0, gp=0, shots=0, saves=0) with official_gc=2 -> MUST be excluded!
    # M7 (Ap): Valid 0-SOT clean sheet (xgot=0.0, gp=NULL, official_gc=0) -> MUST be recovered (0.0/0.0, +90m)!
    # M8 (Cl): Own goal FOR Club A (inc team=1, official_gc=0, FS upstream bug gp=+1.20) +
    #          Own goal AGAINST Club B (inc team=1, official_gc=3, og_against=1 -> effective_gc=2)
    conn.executemany(
        "INSERT INTO matches VALUES (?, 88529, ?, 1, 2, ?, ?, 'played')",
        [
            (1, "2026-03-01", 2, 1),
            (2, "2026-08-01", 1, 2),
            (3, "2026-08-10", 0, 3),
            (4, "2026-08-17", 1, 1),
            (5, "2026-08-24", 1, 1),
            (6, "2026-04-01", 0, 2),
            (7, "2026-04-08", 1, 0),
            (8, "2026-09-01", 3, 0),
        ],
    )
    conn.executemany(
        "INSERT INTO team_match_metrics VALUES (?, 88529, ?, ?)",
        [
            (1, "Apertura", 1),
            (2, "Clausura", 1),
            (3, "Clausura", 1),
            (4, "Clausura", 1),
            (5, "Clausura", 1),
            (6, "Apertura", 1),
            (7, "Apertura", 1),
            (8, "Clausura", 1),
            (8, "Clausura", 2),
        ],
    )
    conn.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, incident_type) VALUES (?, ?, ?, ?, ?, ?)",
        [
            # M8: Club B defender scores own goal benefiting Club A (team_id=1)
            (8, 1, "Club B Defender", 27, "1T", "ownGoal"),
        ],
    )
    conn.executemany(
        "INSERT INTO player_match_stats VALUES (?, ?, ?, ?, ?)",
        [
            (1, 101, 1, 90, 0),
            (2, 101, 1, 45, 0),
            (2, 102, 1, 45, 1),
            (3, 101, 1, 30, 0),
            (3, 102, 1, 60, 1),
            (4, 101, 1, 90, 0),
            (5, 101, 1, 45, 0),
            (5, 102, 1, 45, 1),
            (6, 101, 1, 90, 0),
            (7, 101, 1, 90, 0),
            (8, 101, 1, 90, 0),
            (8, 201, 2, 90, 0),
        ],
    )
    conn.executemany(
        "INSERT INTO flashscore_match_team_stats (match_id, team_id, period, xgot_faced, goals_prevented, shots_total, saves) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (1, 1, "ALL", 1.80, 0.80, 10, 3),
            (2, 1, "ALL", 1.80, -0.20, 12, 4),
            (2, 1, "1T", 0.60, 0.60, 5, 2),
            (2, 1, "2T", 1.20, -0.80, 7, 2),
            (3, 1, "ALL", 2.50, -0.50, 14, 3),
            (5, 1, "ALL", 1.00, 0.00, 8, 2),
            (5, 1, "1T", 0.50, 0.50, 4, 1),
            (5, 1, "2T", None, None, 4, 1),
            # M6: spurious all-zeros row despite Club A conceding 2 goals
            (6, 1, "ALL", 0.0, 0.0, 0, 0),
            # M7: valid 0-SOT clean sheet where Flashscore omits goals_prevented
            (7, 1, "ALL", 0.0, None, 5, None),
            # M8: Club A benefited from own goal (Flashscore upstream bug gp=+1.20 instead of +0.20)
            (8, 1, "ALL", 0.20, 1.20, 11, 2),
            # M8: Club B conceded 3 goals incl. 1 own goal (effective_gc = 3 - 1 = 2 -> effective_gp = 1.50 - 2 = -0.50)
            (8, 2, "ALL", 1.50, -1.50, 6, 3),
        ],
    )
    conn.executemany(
        """
        INSERT INTO player_season_stats VALUES (
            ?, ?, 8, 7, ?, 15, 2, 10, 5, 4, 1, 3, 2, 2, 1, 75.0, 55.0, 0, 0
        )
        """,
        [(101, 1, 570), (102, 1, 150), (201, 2, 90)],
    )
    conn.commit()
    yield conn
    conn.close()


def test_synthetic_gk_xgot_all_cases_edge_fixes_and_ranking_consistency(synthetic_gk_xgot_db):
    # GK 101 valid matches:
    #   M1 (Ap, 90m): xgot=1.80, effective_gp=1.80 - 1 = +0.80
    #   M2 1T (Cl, 45m): xgot=0.60, gp=+0.60
    #   M7 (Ap, 90m, 0-SOT clean sheet recovered): xgot=0.00, gp=0.00
    #   M8 (Cl, 90m, OG FOR Club A — upstream +1.0 fixed): xgot=0.20, effective_gp=0.20 - 0 = +0.20 (NOT +1.20!)
    #   EXCLUDED: M3 (30m intra-half), M4 (90m no FS), M5 (45m incomplete halves), M6 (90m spurious 0/0/0/0 with off_gc=2)
    #   Totals GK 101: xgot_minutes = 90 + 45 + 90 + 90 = 315; xgot = 2.60; gp = +1.60
    #   Rates /90: xgot_faced_p90 = round(2.60 / 315 * 90, 2) = 0.74; gp_p90 = round(1.60 / 315 * 90, 2) = 0.46
    # GK 102 valid matches: M2 2T (45m): xgot=1.20, gp=-0.80 -> xgot_p90=2.40, gp_p90=-1.60
    # GK 201 valid matches: M8 (90m, OG AGAINST Club B): xgot=1.50, effective_gp=1.50 - (3 - 1) = -0.50 -> gp_p90=-0.50
    stats_all = fetch_gk_xgot_stats(synthetic_gk_xgot_db, 88529, "all")
    assert stats_all[101]["xgot_minutes"] == 315
    assert stats_all[101]["xgot_faced"] == pytest.approx(2.60, abs=1e-6)
    assert stats_all[101]["goals_prevented"] == pytest.approx(1.60, abs=1e-6)
    assert stats_all[102]["xgot_minutes"] == 45
    assert stats_all[102]["xgot_faced"] == pytest.approx(1.20, abs=1e-6)
    assert stats_all[102]["goals_prevented"] == pytest.approx(-0.80, abs=1e-6)
    assert stats_all[201]["xgot_minutes"] == 90
    assert stats_all[201]["xgot_faced"] == pytest.approx(1.50, abs=1e-6)
    assert stats_all[201]["goals_prevented"] == pytest.approx(-0.50, abs=1e-6)

    # Tournament partitioning: Apertura (M1 + M7 = 180m) + Clausura (M2 1T + M8 = 135m) == all (315m)
    stats_ap = fetch_gk_xgot_stats(synthetic_gk_xgot_db, 88529, "Apertura")
    stats_cl = fetch_gk_xgot_stats(synthetic_gk_xgot_db, 88529, "Clausura")
    assert stats_ap[101]["xgot_minutes"] == 180
    assert stats_cl[101]["xgot_minutes"] == 135
    assert stats_ap[101]["xgot_faced"] + stats_cl[101]["xgot_faced"] == pytest.approx(stats_all[101]["xgot_faced"])
    assert stats_ap[101]["goals_prevented"] + stats_cl[101]["goals_prevented"] == pytest.approx(stats_all[101]["goals_prevented"])
    assert 102 not in stats_ap
    assert stats_cl[102]["xgot_minutes"] == 45

    # Verify goalkeeper-profile and rankings return identical p90 values
    prof_101 = get_goalkeeper_profile(synthetic_gk_xgot_db, 101, season_id=88529, tournament="all")
    assert prof_101 is not None
    sf = prof_101["shots_faced"]["summary"]
    assert sf["xgot_minutes"] == 315
    assert sf["xgot_faced"] == 2.6
    assert sf["goals_prevented"] == 1.6
    assert sf["xgot_faced_p90"] == 0.74
    assert sf["goals_prevented_p90"] == 0.46

    rk_gp = get_player_rankings(synthetic_gk_xgot_db, stat="goals_prevented_p90", limit=10, position_group="Goalkeeper", min_minutes=0)
    rk_xgot = get_player_rankings(synthetic_gk_xgot_db, stat="xgot_faced_p90", limit=10, position_group="Goalkeeper", min_minutes=0)
    gp_map = {r["player_id"]: r["value"] for r in rk_gp}
    xgot_map = {r["player_id"]: r["value"] for r in rk_xgot}
    assert gp_map[101] == sf["goals_prevented_p90"] == 0.46
    assert gp_map[102] == -1.6
    assert gp_map[201] == -0.5
    assert xgot_map[101] == sf["xgot_faced_p90"] == 0.74
    assert xgot_map[102] == 2.4
    assert xgot_map[201] == 1.5


@requires_db
def test_live_gk_xgot_bounds_and_specific_edge_fixes():
    """Verify across every included match in liga1.db that 0 <= round(xgot - effective_gp) <= official_gc."""
    from api.core.tournaments import build_gk_xgot_cte

    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cte = build_gk_xgot_cte("all")
    rows = conn.execute(
        f"{cte} SELECT player_id, match_id, team_id, target_period, minutes_played, official_gc, og_against, xgot_faced, effective_gp FROM gk_xgot_rows",
        (88529,),
    ).fetchall()
    conn.close()

    assert len(rows) > 580
    by_match_team = {}
    for r in rows:
        implied_gc = round(float(r["xgot_faced"]) - float(r["effective_gp"]))
        assert 0 <= implied_gc <= int(r["official_gc"]), (
            f"Out-of-bounds implied_gc={implied_gc} for match={r['match_id']} team={r['team_id']} official_gc={r['official_gc']}"
        )
        by_match_team[(int(r["match_id"]), int(r["team_id"]))] = dict(r)

    # 1. Spurious all-zeros rows MUST be excluded (including Carlos Grados 16281147)
    for pair in ((16281147, 492848), (16280843, 252254), (16280843, 335557), (16280845, 87854), (16281145, 1082002), (16281145, 87854)):
        assert pair not in by_match_team

    # 2. All 6 valid 0-SOT clean sheets MUST be recovered with xgot=0.0, effective_gp=0.0
    for pair in ((15362077, 2307), (15445911, 2312), (15655433, 2301), (15655438, 2311), (15885652, 2311), (16022823, 2312)):
        assert pair in by_match_team
        assert by_match_team[pair]["xgot_faced"] == pytest.approx(0.0)
        assert by_match_team[pair]["effective_gp"] == pytest.approx(0.0)

    # 3. Own goal AGAINST Grados (16281139) excludes 1 own goal -> implied_gc=3;
    #    Own goal FOR Melgar (16280799) fixes Flashscore +1.0 bug -> effective_gp=+0.1732, implied_gc=0
    assert by_match_team[(16281139, 492848)]["og_against"] == 1
    assert round(by_match_team[(16281139, 492848)]["xgot_faced"] - by_match_team[(16281139, 492848)]["effective_gp"]) == 3
    assert by_match_team[(16280799, 2308)]["og_against"] == 0
    assert by_match_team[(16280799, 2308)]["effective_gp"] == pytest.approx(0.1732, abs=1e-4)


@requires_db
def test_live_gk_xgot_parity_between_profile_rankings_and_tournaments():
    # Patrick Zubczuk (846373): played all 34 matches (17 Ap + 17 Cl)
    p_all = client.get("/api/players/846373/goalkeeper-profile?tournament=all").json()
    p_ap = client.get("/api/players/846373/goalkeeper-profile?tournament=Apertura").json()
    p_cl = client.get("/api/players/846373/goalkeeper-profile?tournament=Clausura").json()

    s_all = p_all["shots_faced"]["summary"]
    s_ap = p_ap["shots_faced"]["summary"]
    s_cl = p_cl["shots_faced"]["summary"]

    assert s_ap["xgot_minutes"] + s_cl["xgot_minutes"] == s_all["xgot_minutes"] == 3060
    assert abs((s_ap["xgot_faced"] + s_cl["xgot_faced"]) - s_all["xgot_faced"]) <= 0.02
    assert abs((s_ap["goals_prevented"] + s_cl["goals_prevented"]) - s_all["goals_prevented"]) <= 0.02

    # Verify exact match between goalkeeper-profile and rankings across all 3 tournament modes
    for tourn in ("all", "Apertura", "Clausura"):
        prof = client.get(f"/api/players/846373/goalkeeper-profile?tournament={tourn}").json()
        rk_gp = client.get(
            f"/api/rankings/players?stat=goals_prevented_p90&position_group=Goalkeeper&tournament={tourn}&limit=50"
        ).json()
        rk_xgot = client.get(
            f"/api/rankings/players?stat=xgot_faced_p90&position_group=Goalkeeper&tournament={tourn}&limit=50"
        ).json()
        gp_row = next(r for r in rk_gp if r["player_id"] == 846373)
        xgot_row = next(r for r in rk_xgot if r["player_id"] == 846373)
        assert gp_row["value"] == prof["shots_faced"]["summary"]["goals_prevented_p90"]
        assert xgot_row["value"] == prof["shots_faced"]["summary"]["xgot_faced_p90"]
        # Cohort entry also matches
        cohort_row = next(c for c in prof["gk_cohort"] if c["player_id"] == 846373)
        assert cohort_row["goals_prevented_p90"] == prof["shots_faced"]["summary"]["goals_prevented_p90"]
        assert cohort_row["xgot_faced_p90"] == prof["shots_faced"]["summary"]["xgot_faced_p90"]
