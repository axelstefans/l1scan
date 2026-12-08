"""
Synthetic in-memory unit tests for Goalkeeper Data Profile (P2a):
1. Deterministic clean_sheets derivation (90' clean sheet, < 60' excluded, 70' subbed off before 82' opponent goal).
2. Inverted percentile computation (`goals_conceded_p90_pct`: lower conceded per 90 -> higher percentile).
3. Goalkeeper Similarity v2 (`GK_SIMILARITY_METRICS` 10-metric vector vs outfield 15-metric `SIMILARITY_METRICS`).
4. HTTP contract (`/api/players/{id}/season-stats` and `/api/players/{id}/similar`).

No dependency on `liga1.db`.
"""

import os
import sqlite3
import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.core.database import get_db
from api.repositories import similarity_repo
from scraper.db import run_migrations
from scraper.sources.gk_metrics import compute_and_store_gk_clean_sheets
from scraper.sources.percentiles import compute_and_store_percentiles
from scraper.sources.role_percentiles import compute_and_store_role_percentiles

MIGRATIONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "migrations"))


def _create_migrated_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    existing_psp = {r[1] for r in conn.execute("PRAGMA table_info(player_season_percentiles)").fetchall()}
    for legacy_col in ("shots_on_target_pct", "aerial_duels_won_pct"):
        if legacy_col not in existing_psp:
            conn.execute(f"ALTER TABLE player_season_percentiles ADD COLUMN {legacy_col} REAL DEFAULT NULL")
    existing_teams = {r[1] for r in conn.execute("PRAGMA table_info(teams)").fetchall()}
    if "primary_color" not in existing_teams:
        conn.execute("ALTER TABLE teams ADD COLUMN primary_color TEXT DEFAULT NULL")
    conn.execute("INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (1, 'Club Alfa', 'ALF', '2026-01-01')")
    conn.execute("INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (2, 'Club Beta', 'BET', '2026-01-01')")
    conn.commit()
    return conn


def _insert_gk(
    conn: sqlite3.Connection,
    pid: int,
    name: str,
    mins: int,
    apps: int,
    saves: int,
    gc_in: int,
    gc_out: int,
    high_claims: int = 10,
    succ_runs_out: int = 5,
    punches: int = 4,
    pass_acc: float = 70.0,
    long_ball_pct: float = 42.0,
    xt_pass_pct: float = 60.0,
) -> None:
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, position, position_group, shirt_number, date_of_birth, scraped_at)
        VALUES (?, 1, ?, 'G', 'Goalkeeper', 1, '1998-05-10', '2026-01-01')
        """,
        (pid, name),
    )
    conn.execute(
        """
        INSERT INTO player_season_stats (
            player_id, team_id, appearances, minutes_played, rating,
            goals, assists, key_passes, successful_dribbles, tackles, interceptions,
            saves, clean_sheets, saved_shots_inside_box, saved_shots_outside_box,
            goals_conceded_inside_box, goals_conceded_outside_box,
            high_claims, runs_out, successful_runs_out, punches,
            accurate_passes_percentage, accurate_long_balls, accurate_long_balls_percentage,
            accurate_final_third_passes, clearances, shots_on_target, aerial_duels_won,
            ground_duels_won_percentage, expected_goals, scraped_at
        ) VALUES (?, 1, ?, ?, 7.0, 0, 0, 0, 0, 0, 0, ?, NULL, ?, 0, ?, ?, ?, ?, ?, ?, ?, 40, ?, 10, 12, 0, 3, 50.0, 0.0, '2026-06-01')
        """,
        (pid, apps, mins, saves, saves, gc_in, gc_out, high_claims, succ_runs_out + 1, succ_runs_out, punches, pass_acc, long_ball_pct),
    )
    conn.execute(
        """
        INSERT INTO player_season_percentiles (player_id, xt_pass_pos_pct, xt_carry_pos_pct, xt_total_pos_pct)
        VALUES (?, ?, 50.0, 55.0)
        """,
        (pid, xt_pass_pct),
    )
    conn.commit()


def test_clean_sheets_derivation_rules_90_under60_and_subbed_before_goal():
    conn = _create_migrated_memory_db()
    try:
        _insert_gk(conn, 10, "GK CleanSheet", mins=205, apps=3, saves=10, gc_in=1, gc_out=0)

        # Match 101: Full 90' and 0-0 -> +1 clean sheet
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) VALUES (101, 88529, '2026-03-01', 1, 1, 2, 0, 0, 'played', '2026-03-01')"
        )
        conn.execute(
            "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, scraped_at) VALUES (10, 101, 1, 90, 0, 'G', '2026-03-01')"
        )

        # Match 102: Played only 45' (< 60') in a 0-0 -> 0 clean sheets
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) VALUES (102, 88529, '2026-03-08', 2, 1, 2, 0, 0, 'played', '2026-03-08')"
        )
        conn.execute(
            "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, scraped_at) VALUES (10, 102, 1, 45, 0, 'G', '2026-03-08')"
        )

        # Match 103: Played 70' (>= 60'), subbed OUT at min 70, opponent scores at min 82 -> +1 clean sheet
        conn.execute(
            "INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) VALUES (103, 88529, '2026-03-15', 3, 1, 2, 1, 1, 'played', '2026-03-15')"
        )
        conn.execute(
            "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, scraped_at) VALUES (10, 103, 1, 70, 0, 'G', '2026-03-15')"
        )
        conn.execute(
            "INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_in_name, player_out_id, player_out_name, minute) VALUES (103, 1, 99, 'Backup GK', 10, 'GK CleanSheet', 70)"
        )
        conn.execute(
            "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, incident_type) VALUES (103, 2, 'Opp Striker', 82, '2ND', 'regular')"
        )
        conn.commit()

        updated = compute_and_store_gk_clean_sheets(conn)
        assert updated == 1
        cs = conn.execute("SELECT clean_sheets FROM player_season_stats WHERE player_id = 10").fetchone()[0]
        assert cs == 2
    finally:
        conn.close()


def test_inverted_goals_conceded_p90_percentile_and_outfield_null():
    conn = _create_migrated_memory_db()
    try:
        # GK 1: 0.5 goals conceded / 90 (5 goals in 900 min) -> best of 2 -> kind='mean' = 75.0 pct
        _insert_gk(conn, 1, "GK Elite", mins=900, apps=10, saves=35, gc_in=4, gc_out=1)
        # GK 2: 2.0 goals conceded / 90 (20 goals in 900 min) -> worst of 2 -> kind='mean' = 25.0 pct
        _insert_gk(conn, 2, "GK Porous", mins=900, apps=10, saves=25, gc_in=15, gc_out=5)
        # GK 3 (unqualified < 450m): 0.4 goals conceded / 90 (1 goal in 225 min) -> beats both -> 100.0 pct
        _insert_gk(conn, 3, "GK Sub LowGC", mins=225, apps=3, saves=8, gc_in=1, gc_out=0)

        # Outfield player -> GK columns must remain NULL
        conn.execute("INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) VALUES (50, 1, 'Outfield CB', 'CB', 'Defender', '2026-01-01')")
        conn.execute(
            """
            INSERT INTO player_season_stats (
                player_id, team_id, appearances, minutes_played, rating, goals, assists,
                key_passes, successful_dribbles, tackles, interceptions, saves, clean_sheets,
                expected_goals, accurate_final_third_passes, clearances, shots_on_target,
                aerial_duels_won, accurate_passes_percentage, ground_duels_won_percentage, scraped_at
            ) VALUES (50, 1, 10, 900, 7.1, 1, 0, 3, 2, 15, 14, 0, 0, 0.8, 12, 30, 2, 20, 82.0, 60.0, '2026-06-01')
            """
        )
        conn.commit()

        compute_and_store_percentiles(conn)
        compute_and_store_role_percentiles(conn)

        r1 = conn.execute("SELECT goals_conceded_p90_pct, save_pct_pct FROM player_season_percentiles WHERE player_id = 1").fetchone()
        r2 = conn.execute("SELECT goals_conceded_p90_pct, save_pct_pct FROM player_season_percentiles WHERE player_id = 2").fetchone()
        r3 = conn.execute("SELECT goals_conceded_p90_pct FROM player_season_percentiles WHERE player_id = 3").fetchone()
        r50 = conn.execute("SELECT goals_conceded_p90_pct, save_pct_pct FROM player_season_percentiles WHERE player_id = 50").fetchone()
        rr1 = conn.execute("SELECT goals_conceded_p90_pct, save_pct_pct FROM player_season_role_percentiles WHERE player_id = 1").fetchone()

        assert r1["goals_conceded_p90_pct"] == 75.0
        assert r2["goals_conceded_p90_pct"] == 25.0
        assert r1["goals_conceded_p90_pct"] > r2["goals_conceded_p90_pct"]
        assert r1["save_pct_pct"] > r2["save_pct_pct"]
        assert r3["goals_conceded_p90_pct"] == 100.0
        assert rr1["goals_conceded_p90_pct"] == 75.0
        assert r50["goals_conceded_p90_pct"] is None
        assert r50["save_pct_pct"] is None
    finally:
        conn.close()


def test_gk_similarity_uses_10_gk_metrics_and_outfield_keeps_15():
    conn = _create_migrated_memory_db()
    try:
        assert len(similarity_repo.GK_SIMILARITY_METRICS) == 10
        assert len(similarity_repo.SIMILARITY_METRICS) == 15

        # Seed 3 Goalkeepers with explicit percentiles:
        # GK 1 (target) & GK 2 (identical on 10 GK metrics, totally different on goals/assists/xt_carry) -> must be 100.0%
        # GK 3 (identical on 9 GK metrics, save_pct_pct = 0 vs 80 -> RMSE = sqrt(6400/10) = 25.298 -> 74.7%)
        for pid, name in ((1, "GK Target"), (2, "GK Twin"), (3, "GK WeakSave")):
            conn.execute("INSERT INTO players (player_id, team_id, name, position, position_group, shirt_number, date_of_birth, scraped_at) VALUES (?, 1, ?, 'G', 'Goalkeeper', 1, '1997-01-01', '2026-01-01')", (pid, name))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played, scraped_at) VALUES (?, 1, 900, '2026-06-01')", (pid,))

        base_gk = {m: 80.0 for m in similarity_repo.GK_SIMILARITY_METRICS}
        p1 = {**base_gk, "goals_pct": 100.0, "assists_pct": 100.0, "xt_carry_pos_pct": 100.0}
        p2 = {**base_gk, "goals_pct": 0.0, "assists_pct": 0.0, "xt_carry_pos_pct": 0.0}
        p3 = {**base_gk, "save_pct_pct": 0.0, "goals_pct": 100.0, "assists_pct": 100.0, "xt_carry_pos_pct": 100.0}

        for pid, vals in ((1, p1), (2, p2), (3, p3)):
            cols = ", ".join(["player_id"] + list(vals.keys()))
            qs = ", ".join(["?"] * (len(vals) + 1))
            conn.execute(f"INSERT INTO player_season_percentiles ({cols}) VALUES ({qs})", [pid] + list(vals.values()))

        # Outfield verification: 2 Midfielders differing only on xt_carry_pos_pct (80 vs 20)
        for pid, name, xtc in ((101, "Mid Target", 80.0), (102, "Mid Peer", 20.0)):
            conn.execute("INSERT INTO players (player_id, team_id, name, position, position_group, shirt_number, date_of_birth, scraped_at) VALUES (?, 1, ?, 'CM', 'Midfielder', 8, '1999-01-01', '2026-01-01')", (pid, name))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played, scraped_at) VALUES (?, 1, 900, '2026-06-01')", (pid,))
            ovals = {m: (xtc if m == "xt_carry_pos_pct" else 70.0) for m in similarity_repo.SIMILARITY_METRICS}
            cols = ", ".join(["player_id"] + list(ovals.keys()))
            qs = ", ".join(["?"] * (len(ovals) + 1))
            conn.execute(f"INSERT INTO player_season_percentiles ({cols}) VALUES ({qs})", [pid] + list(ovals.values()))

        conn.commit()

        res_gk = similarity_repo.get_similar_players(conn, 1, limit=5, min_minutes=450, same_role=True, percentile_basis="role")
        assert [(x["player_id"], x["similarity_pct"]) for x in res_gk] == [
            (2, 100.0),
            (3, 74.7),
        ]

        res_mid = similarity_repo.get_similar_players(conn, 101, limit=5, min_minutes=450, same_role=False, percentile_basis="group")
        # RMSE = sqrt((80-20)^2 / 15) = sqrt(240) = 15.4919 -> 84.5%
        assert [(x["player_id"], x["similarity_pct"]) for x in res_mid] == [(102, 84.5)]
    finally:
        conn.close()


def test_http_contract_gk_season_stats_and_similar():
    conn = _create_migrated_memory_db()
    _insert_gk(conn, 1, "GK Uno", mins=900, apps=10, saves=30, gc_in=8, gc_out=2, high_claims=12, succ_runs_out=6, punches=5, pass_acc=75.0, long_ball_pct=45.0, xt_pass_pct=80.0)
    _insert_gk(conn, 2, "GK Dos", mins=900, apps=10, saves=28, gc_in=9, gc_out=1, high_claims=11, succ_runs_out=5, punches=4, pass_acc=74.0, long_ball_pct=44.0, xt_pass_pct=78.0)

    # Seed 1 full 0-0 match for GK Uno (clean_sheets = 1) + attempt totals for both GKs (>= 150 passes, >= 30 long balls)
    conn.execute("INSERT INTO matches (match_id, season_id, match_date, round, home_team_id, away_team_id, home_score, away_score, status, scraped_at) VALUES (201, 88529, '2026-04-01', 5, 1, 2, 0, 0, 'played', '2026-04-01')")
    conn.execute("INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, total_passes, total_long_balls, scraped_at) VALUES (1, 201, 1, 90, 0, 'G', 200, 90, '2026-04-01')")
    conn.execute("INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, total_passes, total_long_balls, scraped_at) VALUES (2, 201, 2, 90, 0, 'G', 180, 85, '2026-04-01')")
    conn.commit()

    compute_and_store_percentiles(conn)
    compute_and_store_role_percentiles(conn)

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)

        r_stats = client.get("/api/players/1/season-stats?percentile_basis=role")
        assert r_stats.status_code == 200
        data = r_stats.json()

        assert data["clean_sheets"] == 1
        assert data["clean_sheets_rate"] == 10.0
        assert data["save_pct"] == 75.0
        assert data["goals_conceded_p90"] == 1.0
        assert data["high_claims"] == 12
        assert data["successful_runs_out"] == 6
        assert data["punches"] == 5
        assert data["accurate_long_balls_percentage"] == 45.0
        for pct_col in (
            "saves_pct", "save_pct_pct", "goals_conceded_p90_pct", "clean_sheets_pct",
            "high_claims_pct", "successful_runs_out_pct", "punches_pct", "accurate_long_balls_percentage_pct",
        ):
            assert data[pct_col] is not None and 0.0 <= data[pct_col] <= 100.0

        r_sim = client.get("/api/players/1/similar?limit=5&min_minutes=450&same_role=true&percentile_basis=role")
        assert r_sim.status_code == 200
        sim = r_sim.json()
        assert len(sim) == 1
        assert sim[0]["player_id"] == 2
        assert 0.0 <= sim[0]["similarity_pct"] <= 100.0
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()


@pytest.mark.parametrize(
    "player_id",
    [846373, 789265, 978557, 176225],
)
def test_goalkeeper_profile_witness_gks(player_id: int):
    client = TestClient(app)
    resp = client.get(f"/api/players/{player_id}/goalkeeper-profile")
    assert resp.status_code == 200
    data = resp.json()

    expected_sections = {
        "meta",
        "pillars",
        "box_breakdown",
        "club_minutes",
        "shots_faced",
        "exits_aerial",
        "sweeper_actions",
        "gk_cohort",
    }
    assert expected_sections.issubset(data.keys())
    assert data["meta"]["player_id"] == player_id
    assert data["meta"]["qualified_gk_count"] >= 26

    # Pillars: all 4 scores strictly within 0..100
    for pillar_key in ("shot_stopping", "command_aerial", "distribution", "sweeping"):
        score = data["pillars"][pillar_key]["score"]
        assert isinstance(score, int)
        assert 0 <= score <= 100

    # Club minutes: shares sum to ~100% and target GK is flagged
    club_gks = data["club_minutes"]["goalkeepers"]
    assert len(club_gks) >= 1
    assert abs(sum(g["share_pct"] for g in club_gks) - 100.0) <= 0.5
    assert sum(1 for g in club_gks if g["is_target"]) == 1

    # Shots faced: strict zone/shot counts and real Flashscore xGOT / Goals Prevented populated
    sf = data["shots_faced"]
    summary = sf["summary"]
    assert summary["xgot_faced"] is not None and summary["xgot_faced"] >= 0.0
    assert summary["goals_prevented"] is not None
    assert summary["xgot_faced_p90"] is not None and summary["xgot_faced_p90"] >= 0.0
    assert summary["goals_prevented_p90"] is not None
    assert summary["xgot_minutes"] > 0
    assert summary["goals_vs_xg"] == round(summary["xg_faced"] - summary["goals_conceded"], 2)
    assert len(sf["goal_mouth_zones"]) == 6
    assert sum(z["shots"] for z in sf["goal_mouth_zones"]) == summary["total_sot"]
    assert len(sf["shots"]) == summary["total_sot"]

    # Sweeper actions: zero events inside 6-yard box (x <= 5.5 and 36.8 <= y <= 63.2)
    for ev in data["sweeper_actions"]["events"]:
        assert not (ev["x"] <= 5.5 and 36.8 <= ev["y"] <= 63.2)
    sw_sum = data["sweeper_actions"]["summary"]
    assert sw_sum["total_filtered"] == len(data["sweeper_actions"]["events"])
    assert sw_sum["in_6yd"] + sw_sum["in_box_control"] + sw_sum["outside_box_sweeper"] == sw_sum["total_raw"]
    assert 0.0 <= sw_sum["avg_action_x"] <= 100.0
    assert sw_sum["avg_action_m"] == round(sw_sum["avg_action_x"] * 1.05, 1)

    # GK cohort: at least 26 qualified GKs and exactly 1 target
    cohort = data["gk_cohort"]
    assert len(cohort) >= 26
    assert sum(1 for g in cohort if g["is_target"]) == 1


def test_goalkeeper_profile_outfield_returns_400():
    client = TestClient(app)
    resp = client.get("/api/players/585102/goalkeeper-profile")
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Player is not a goalkeeper"


def test_goalkeeper_profile_not_found_returns_404():
    client = TestClient(app)
    resp = client.get("/api/players/999999999/goalkeeper-profile")
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "stat",
    [
        "save_pct",
        "saves",
        "goals_prevented_p90",
        "goals_conceded_p90",
        "clean_sheets_rate",
        "high_claims",
        "punches",
        "runs_out",
        "accurate_passes_percentage",
        "accurate_long_balls_percentage",
        "xt_pass_pos_p90",
    ],
)
def test_gk_floor03_rankings_catalog_all_26_qualified(stat: str):
    client = TestClient(app)
    resp = client.get(
        "/api/rankings/players",
        params={"stat": stat, "position_group": "Goalkeeper", "min_minutes": 450, "limit": 500},
    )
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 26
    assert all(r["minutes_played"] >= 450 for r in rows)
    vals = [r["value"] for r in rows]
    if stat == "goals_conceded_p90":
        assert vals == sorted(vals)
    else:
        assert vals == sorted(vals, reverse=True)


