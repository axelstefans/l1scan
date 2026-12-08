"""
Offline unit tests and read-only `liga1.db` Golden Set regression checks for
Sub-phase S2A-2 (Backend Scouting: Rankings & Similarity Engine).

Covers:
  - SC-05: `team_name=None` tolerance in rankings repo and HTTP contract.
  - ML-07: Unified `/90` denominator floor `max(minutes_played, 90.0)` and `NULL` when `<= 0`.
  - ML-20: Proportional `GK_SAVE_PCT_MIN_SHOTS_FACED` (15 full season / 8 single tournament).
  - TM-07: Annual xT rankings resolving `MAX(season_id)` from `player_season_xt`.
  - ML-10: Tournament-scoped roles from `player_tournament_role_groups` in both repos
           and `tournament=tournament` in `get_cohort_role_group` (incl. Attacking Mid Apertura fallback).
  - ML-11: Homogeneous `position_group` percentile space when `same_role=False` (CB vs FB).
  - ML-12 / ML-19: `xt_pass_pos_pct` replacing `rating_pct`, exclusion of `low_confidence = 1`
           metrics in role-cohort similarity, and additive `shared_metrics_count` / `effective_cohort`.
  - ML-24: Deterministic tie-breaking `(-similarity_pct, -minutes_played, player_id)`.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.core.database import get_db
from api.main import app
from api.repositories import ranking_repo, similarity_repo

DB_PATH = Path(__file__).resolve().parent.parent / "liga1.db"
requires_db = pytest.mark.skipif(not DB_PATH.exists(), reason="liga1.db not present")


def _all_pct_columns() -> List[str]:
    seen: List[str] = []
    for col in list(similarity_repo.SIMILARITY_METRICS) + list(similarity_repo.GK_SIMILARITY_METRICS):
        if col not in seen:
            seen.append(col)
    if "rating_pct" not in seen:
        seen.append("rating_pct")
    return seen


def _create_s2a2_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    pct_cols_ddl = ",\n            ".join(f"{c} REAL" for c in _all_pct_columns())
    conn.executescript(
        f"""
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT,
            logo_url TEXT
        );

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

        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            name TEXT,
            date_of_birth TEXT,
            position TEXT,
            position_group TEXT,
            shirt_number INTEGER,
            team_id INTEGER
        );

        CREATE TABLE player_season_stats (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER,
            appearances INTEGER,
            started INTEGER,
            minutes_played INTEGER,
            goals INTEGER,
            assists INTEGER,
            rating REAL,
            accurate_passes_percentage REAL,
            saves INTEGER,
            clean_sheets INTEGER,
            goals_conceded_inside_box INTEGER,
            goals_conceded_outside_box INTEGER
        );

        CREATE TABLE player_tournament_stats (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            team_id INTEGER,
            appearances INTEGER,
            started INTEGER,
            minutes_played INTEGER,
            goals INTEGER,
            assists INTEGER,
            rating REAL,
            accurate_passes_percentage REAL,
            saves INTEGER,
            clean_sheets INTEGER,
            goals_conceded_inside_box INTEGER,
            goals_conceded_outside_box INTEGER,
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE player_season_xt (
            player_id INTEGER,
            season_id INTEGER,
            minutes_played INTEGER,
            xt_total_pos_p90 REAL,
            xt_pass_pos_p90 REAL,
            xt_carry_pos_p90 REAL,
            xt_total_net_p90 REAL,
            PRIMARY KEY (player_id, season_id)
        );

        CREATE TABLE player_tournament_xt (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            minutes_played INTEGER,
            xt_total_pos_p90 REAL,
            xt_pass_pos_p90 REAL,
            xt_carry_pos_p90 REAL,
            xt_total_net_p90 REAL,
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE player_role_groups (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            classified_minutes INTEGER
        );

        CREATE TABLE player_tournament_role_groups (
            player_id INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            tournament TEXT NOT NULL,
            role_group TEXT,
            classified_minutes INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE player_season_percentiles (
            player_id INTEGER PRIMARY KEY,
            {pct_cols_ddl}
        );

        CREATE TABLE player_season_role_percentiles (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            cohort_size INTEGER,
            {pct_cols_ddl}
        );

        CREATE TABLE player_tournament_percentiles (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            {pct_cols_ddl},
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE player_tournament_role_percentiles (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            role_group TEXT,
            cohort_size INTEGER,
            {pct_cols_ddl},
            PRIMARY KEY (player_id, season_id, tournament)
        );

        CREATE TABLE role_metric_quality (
            role_group TEXT NOT NULL,
            metric TEXT NOT NULL,
            cohort_size INTEGER NOT NULL,
            zero_share REAL NOT NULL,
            tie_share REAL NOT NULL,
            low_confidence INTEGER NOT NULL,
            PRIMARY KEY (role_group, metric)
        );

        INSERT INTO teams VALUES (1, 'Club Norte', 'https://img/1.png');
        INSERT INTO teams VALUES (2, 'Club Sur', 'https://img/2.png');
        INSERT INTO matches VALUES (1001, 88529, '2026-04-01', 1, 2, 1, 0, 'played');
        """
    )
    return conn


def _insert_pct_row(
    conn: sqlite3.Connection,
    table: str,
    base_cols: Dict[str, object],
    metric_vals: Dict[str, Optional[float]],
) -> None:
    payload = {**base_cols, **metric_vals}
    cols = ", ".join(payload.keys())
    qs = ", ".join(["?"] * len(payload))
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({qs})", list(payload.values()))


# ---------------------------------------------------------------------------
# 1. Ranking repo & schema fixes (SC-05, ML-07, ML-20, TM-07, ML-10)
# ---------------------------------------------------------------------------


def test_ranking_allows_null_team_name_repo_and_http():
    conn = _create_s2a2_db()
    conn.execute(
        "INSERT INTO players VALUES (1, 'Sin Club FC', '1999-05-01', 'ST', 'Forward', 9, NULL)"
    )
    conn.execute(
        "INSERT INTO player_season_stats (player_id, team_id, appearances, started, minutes_played, goals, accurate_passes_percentage) "
        "VALUES (1, NULL, 6, 5, 540, 3, 78.5)"
    )
    conn.commit()

    rows = ranking_repo.get_player_rankings(conn, stat="goals", min_minutes=0, limit=10)
    assert len(rows) == 1
    assert rows[0]["player_id"] == 1
    assert rows[0]["team_name"] is None
    assert rows[0]["value"] == 0.5

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)
        resp = client.get("/api/rankings/players?stat=goals&min_minutes=0&limit=10")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["player_id"] == 1
        assert body[0]["team_name"] is None
        assert body[0]["value"] == 0.5
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()


def test_ranking_per90_floor_90_and_zero_minutes_excluded():
    conn = _create_s2a2_db()
    try:
        players = [
            (1, "Sub 23m", "ST", "Forward", 23, 1, None, None),
            (2, "Sub 73m", "ST", "Forward", 73, 1, None, None),
            (3, "Starter 180m", "ST", "Forward", 180, 2, None, None),
            (4, "Zero Min", "ST", "Forward", 0, 1, None, None),
            (10, "GK 45m", "G", "Goalkeeper", 45, 0, 1, 0),
            (11, "GK 180m", "G", "Goalkeeper", 180, 0, 1, 0),
            (12, "GK 0m", "G", "Goalkeeper", 0, 0, 1, 0),
        ]
        for pid, name, pos, pg, mins, goals, gci, gco in players:
            conn.execute(
                "INSERT INTO players VALUES (?, ?, '2000-01-01', ?, ?, 10, 1)",
                (pid, name, pos, pg),
            )
            conn.execute(
                """
                INSERT INTO player_season_stats (
                    player_id, team_id, appearances, started, minutes_played,
                    goals, goals_conceded_inside_box, goals_conceded_outside_box
                ) VALUES (?, 1, 2, 1, ?, ?, ?, ?)
                """,
                (pid, mins, goals, gci, gco),
            )
        conn.commit()

        rk_goals = ranking_repo.get_player_rankings(
            conn, stat="goals", position_group="Forward", min_minutes=0, limit=10
        )
        goals_map = {r["player_id"]: r["value"] for r in rk_goals}
        assert goals_map[1] == 1.0  # 1 / max(23, 90) * 90 = 1.00 (NOT 3.91)
        assert goals_map[2] == 1.0  # 1 / max(73, 90) * 90 = 1.00 (NOT 1.23)
        assert goals_map[3] == 1.0  # 2 / 180 * 90 = 1.00
        assert 4 not in goals_map   # minutes_played <= 0 -> NULL / excluded

        rk_gc = ranking_repo.get_player_rankings(
            conn, stat="goals_conceded_p90", position_group="Goalkeeper", min_minutes=0, limit=10
        )
        gc_map = {r["player_id"]: r["value"] for r in rk_gc}
        assert gc_map[10] == 1.0  # 1 / max(45, 90) * 90 = 1.00 (NOT 2.00)
        assert gc_map[11] == 0.5  # 1 / 180 * 90 = 0.50
        assert 12 not in gc_map   # minutes_played <= 0 -> NULL / excluded
    finally:
        conn.close()


def test_gk_save_pct_min_shots_faced_scales_to_8_in_single_tournament():
    conn = _create_s2a2_db()
    try:
        assert ranking_repo.GK_SAVE_PCT_MIN_SHOTS_FACED == 15
        assert ranking_repo.GK_SAVE_PCT_TOURNAMENT_MIN_SHOTS_FACED == 8

        for pid, name in ((1, "GK 16 shots"), (2, "GK 10 shots"), (3, "GK 7 shots")):
            conn.execute("INSERT INTO players VALUES (?, ?, '1996-01-01', 'G', 'Goalkeeper', 1, 1)", (pid, name))

        # Full season: 16 qualifies (>=15), 10 and 7 excluded (<15)
        conn.executemany(
            """
            INSERT INTO player_season_stats (
                player_id, team_id, appearances, started, minutes_played,
                saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box
            ) VALUES (?, 1, 6, 6, 540, ?, 2, ?, 0)
            """,
            [(1, 14, 2), (2, 9, 1), (3, 6, 1)],
        )
        # Single tournament (Apertura & Clausura): 16 and 10 qualify (>=8), 7 excluded (<8)
        for tourn in ("Apertura", "Clausura"):
            conn.executemany(
                """
                INSERT INTO player_tournament_stats (
                    player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                    saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box
                ) VALUES (?, 88529, ?, 1, 3, 3, 270, ?, 1, ?, 0)
                """,
                [(1, tourn, 14, 2), (2, tourn, 9, 1), (3, tourn, 6, 1)],
            )
        conn.commit()

        rk_all = ranking_repo.get_player_rankings(conn, stat="save_pct", position_group="Goalkeeper", limit=10)
        assert [r["player_id"] for r in rk_all] == [1]

        for tourn in ("Apertura", "Clausura"):
            rk_t = ranking_repo.get_player_rankings(
                conn, stat="save_pct", position_group="Goalkeeper", tournament=tourn, limit=10
            )
            assert [r["player_id"] for r in rk_t] == [2, 1]  # 90.0% > 87.5%; GK 3 (7 shots) excluded
    finally:
        conn.close()


def test_ranking_xt_uses_max_season_id_from_player_season_xt():
    conn = _create_s2a2_db()
    try:
        # Simulate new season already inserted in `matches` before xT batch runs
        conn.execute("INSERT INTO matches VALUES (2001, 99999, '2027-02-01', 1, 2, 0, 0, 'played')")
        conn.execute("INSERT INTO players VALUES (1, 'Playmaker xT', '1998-03-01', 'CM', 'Midfielder', 8, 1)")
        conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (1, 1, 900)")
        conn.execute(
            "INSERT INTO player_season_xt (player_id, season_id, minutes_played, xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90) "
            "VALUES (1, 88529, 900, 0.245, 0.180, 0.065, 0.210)"
        )
        conn.commit()

        rk_xt = ranking_repo.get_player_rankings(conn, stat="xt_total_pos_p90", min_minutes=450, limit=10)
        assert len(rk_xt) == 1
        assert rk_xt[0]["player_id"] == 1
        assert rk_xt[0]["value"] == 0.245
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Tournament roles in ranking_repo + similarity_repo (ML-10)
# ---------------------------------------------------------------------------


def test_tournament_role_groups_in_ranking_and_similarity_with_apertura_fallback():
    conn = _create_s2a2_db()
    try:
        # Target 1: Annual Central Mid, Apertura Central Mid, Clausura Defensive Mid
        # Target 2: Attacking Mid in both Apertura (N=21 < 25 -> fallback Midfielder) & Clausura (N=25 -> Attacking Mid)
        conn.execute("INSERT INTO players VALUES (1, 'Role Changer', '1995-01-01', 'CM', 'Midfielder', 19, 1)")
        conn.execute("INSERT INTO players VALUES (2, 'AM Target', '1997-01-01', 'AM', 'Midfielder', 10, 1)")
        conn.execute("INSERT INTO player_role_groups VALUES (1, 'Central Mid', 1800)")
        conn.execute("INSERT INTO player_role_groups VALUES (2, 'Attacking Mid', 1800)")

        vec_target = {m: 80.0 for m in similarity_repo.SIMILARITY_METRICS}
        vec_peer_close = {m: 78.0 for m in similarity_repo.SIMILARITY_METRICS}
        vec_filler = {m: 20.0 for m in similarity_repo.SIMILARITY_METRICS}

        for tourn, role_1 in (("Apertura", "Central Mid"), ("Clausura", "Defensive Mid")):
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                "VALUES (1, 88529, ?, 1, 900, 3)",
                (tourn,),
            )
            conn.execute(
                "INSERT INTO player_tournament_role_groups VALUES (1, 88529, ?, ?, 900)",
                (tourn, role_1),
            )
            _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": 1, "season_id": 88529, "tournament": tourn}, vec_target)
            _insert_pct_row(
                conn,
                "player_tournament_role_percentiles",
                {"player_id": 1, "season_id": 88529, "tournament": tourn, "role_group": role_1, "cohort_size": 26},
                vec_target,
            )

            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                "VALUES (2, 88529, ?, 1, 900, 2)",
                (tourn,),
            )
            conn.execute(
                "INSERT INTO player_tournament_role_groups VALUES (2, 88529, ?, 'Attacking Mid', 900)",
                (tourn,),
            )
            _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": 2, "season_id": 88529, "tournament": tourn}, vec_target)
            _insert_pct_row(
                conn,
                "player_tournament_role_percentiles",
                {"player_id": 2, "season_id": 88529, "tournament": tourn, "role_group": "Attacking Mid", "cohort_size": 25},
                vec_target,
            )

        # Seed 25 Central Mids in Apertura (plus target 1 -> 26), and 25 Defensive Mids in Clausura (plus target 1 -> 26)
        for i in range(25):
            cm_pid = 100 + i
            dm_pid = 200 + i
            conn.execute("INSERT INTO players VALUES (?, ?, '1999-01-01', 'CM', 'Midfielder', 8, 2)", (cm_pid, f"CM Ap {i}"))
            conn.execute("INSERT INTO players VALUES (?, ?, '1999-01-01', 'DM', 'Midfielder', 6, 2)", (dm_pid, f"DM Cl {i}"))
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                "VALUES (?, 88529, 'Apertura', 2, 600, 1)",
                (cm_pid,),
            )
            conn.execute("INSERT INTO player_tournament_role_groups VALUES (?, 88529, 'Apertura', 'Central Mid', 600)", (cm_pid,))
            v_cm = vec_peer_close if i == 0 else vec_filler
            _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": cm_pid, "season_id": 88529, "tournament": "Apertura"}, v_cm)
            _insert_pct_row(
                conn,
                "player_tournament_role_percentiles",
                {"player_id": cm_pid, "season_id": 88529, "tournament": "Apertura", "role_group": "Central Mid", "cohort_size": 26},
                v_cm,
            )

            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                "VALUES (?, 88529, 'Clausura', 2, 600, 1)",
                (dm_pid,),
            )
            conn.execute("INSERT INTO player_tournament_role_groups VALUES (?, 88529, 'Clausura', 'Defensive Mid', 600)", (dm_pid,))
            v_dm = vec_peer_close if i == 0 else vec_filler
            _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": dm_pid, "season_id": 88529, "tournament": "Clausura"}, v_dm)
            _insert_pct_row(
                conn,
                "player_tournament_role_percentiles",
                {"player_id": dm_pid, "season_id": 88529, "tournament": "Clausura", "role_group": "Defensive Mid", "cohort_size": 26},
                v_dm,
            )

        # Seed 20 Attacking Mids in Apertura (+ target 2 = 21 < 25) and 24 in Clausura (+ target 2 = 25 >= 25)
        for i in range(24):
            am_pid = 300 + i
            conn.execute("INSERT INTO players VALUES (?, ?, '1999-01-01', 'AM', 'Midfielder', 10, 2)", (am_pid, f"AM Peer {i}"))
            if i < 20:
                conn.execute(
                    "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                    "VALUES (?, 88529, 'Apertura', 2, 500, 1)",
                    (am_pid,),
                )
                conn.execute("INSERT INTO player_tournament_role_groups VALUES (?, 88529, 'Apertura', 'Attacking Mid', 500)", (am_pid,))
                _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": am_pid, "season_id": 88529, "tournament": "Apertura"}, vec_filler)
                _insert_pct_row(
                    conn,
                    "player_tournament_role_percentiles",
                    {"player_id": am_pid, "season_id": 88529, "tournament": "Apertura", "role_group": "Attacking Mid", "cohort_size": 21},
                    vec_filler,
                )
            conn.execute(
                "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, minutes_played, goals) "
                "VALUES (?, 88529, 'Clausura', 2, 500, 1)",
                (am_pid,),
            )
            conn.execute("INSERT INTO player_tournament_role_groups VALUES (?, 88529, 'Clausura', 'Attacking Mid', 500)", (am_pid,))
            v_am = vec_peer_close if i == 0 else vec_filler
            _insert_pct_row(conn, "player_tournament_percentiles", {"player_id": am_pid, "season_id": 88529, "tournament": "Clausura"}, v_am)
            _insert_pct_row(
                conn,
                "player_tournament_role_percentiles",
                {"player_id": am_pid, "season_id": 88529, "tournament": "Clausura", "role_group": "Attacking Mid", "cohort_size": 25},
                v_am,
            )

        conn.commit()

        # ranking_repo reads player_tournament_role_groups for Apertura vs Clausura
        rk_ap_cm = ranking_repo.get_player_rankings(conn, stat="goals", role_group="Central Mid", tournament="Apertura", limit=50)
        rk_ap_dm = ranking_repo.get_player_rankings(conn, stat="goals", role_group="Defensive Mid", tournament="Apertura", limit=50)
        rk_cl_dm = ranking_repo.get_player_rankings(conn, stat="goals", role_group="Defensive Mid", tournament="Clausura", limit=50)
        assert 1 in [r["player_id"] for r in rk_ap_cm]
        assert 1 not in [r["player_id"] for r in rk_ap_dm]
        cl_p1 = next(r for r in rk_cl_dm if r["player_id"] == 1)
        assert cl_p1["role_group"] == "Defensive Mid"

        # similarity_repo reads tournament roles for target 1
        sim_ap = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, same_role=True, percentile_basis="role", tournament="Apertura"
        )
        sim_cl = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, same_role=True, percentile_basis="role", tournament="Clausura"
        )
        assert sim_ap is not None and sim_ap[0]["player_id"] == 100
        assert all(x["effective_cohort"] == "Central Mid" and x["role_group"] == "Central Mid" for x in sim_ap)
        assert sim_cl is not None and sim_cl[0]["player_id"] == 200
        assert all(x["effective_cohort"] == "Defensive Mid" and x["role_group"] == "Defensive Mid" for x in sim_cl)

        # Attacking Mid Apertura (N=21 < 25) falls back cleanly to Midfielder; Clausura (N=25) uses Attacking Mid
        sim_am_ap = similarity_repo.get_similar_players(
            conn, player_id=2, limit=5, same_role=True, percentile_basis="role", tournament="Apertura"
        )
        sim_am_cl = similarity_repo.get_similar_players(
            conn, player_id=2, limit=5, same_role=True, percentile_basis="role", tournament="Clausura"
        )
        assert sim_am_ap is not None and len(sim_am_ap) > 0
        assert all(x["effective_cohort"] == "Midfielder" for x in sim_am_ap)
        assert sim_am_cl is not None and sim_am_cl[0]["player_id"] == 300
        assert all(x["effective_cohort"] == "Attacking Mid" and x["role_group"] == "Attacking Mid" for x in sim_am_cl)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Similarity mathematical & quality fixes (ML-11, ML-12, ML-19, ML-24)
# ---------------------------------------------------------------------------


def test_similarity_same_role_false_never_mixes_role_spaces():
    conn = _create_s2a2_db()
    try:
        # Target CB (1): psp = [80]*15, psrp(CB) = [80]*15
        # True CB twin (2): psp = [80]*15 (identical in Defender space!), psrp(CB) = [10]*15
        # False FB illusion (3): psp = [20]*15 (opposite in Defender space), psrp(FB) = [80]*15 (identical ONLY across mixed spaces!)
        psp_80 = {m: 80.0 for m in similarity_repo.SIMILARITY_METRICS}
        psp_20 = {m: 20.0 for m in similarity_repo.SIMILARITY_METRICS}
        psrp_10 = {m: 10.0 for m in similarity_repo.SIMILARITY_METRICS}

        for pid, name, pos, role, psp, psrp in [
            (1, "Target CB", "CB", "Centre Back", psp_80, psp_80),
            (2, "True CB Twin", "CB", "Centre Back", psp_80, psrp_10),
            (3, "False FB Illusion", "LB", "Full Back", psp_20, psp_80),
        ]:
            conn.execute("INSERT INTO players VALUES (?, ?, '1997-01-01', ?, 'Defender', 4, 1)", (pid, name, pos))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 1, 1800)", (pid,))
            conn.execute("INSERT INTO player_role_groups VALUES (?, ?, 1800)", (pid, role))
            _insert_pct_row(conn, "player_season_percentiles", {"player_id": pid}, psp)
            _insert_pct_row(conn, "player_season_role_percentiles", {"player_id": pid, "role_group": role, "cohort_size": 30}, psrp)

        # Ensure Centre Back cohort is qualified (N >= 25) so old bug WOULD have triggered
        for i in range(25):
            fid = 100 + i
            conn.execute("INSERT INTO players VALUES (?, ?, '1998-01-01', 'CB', 'Defender', 5, 2)", (fid, f"CB Filler {i}"))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 2, 900)", (fid,))
            conn.execute("INSERT INTO player_role_groups VALUES (?, 'Centre Back', 900)", (fid,))
            _insert_pct_row(conn, "player_season_percentiles", {"player_id": fid}, psrp_10)
            _insert_pct_row(conn, "player_season_role_percentiles", {"player_id": fid, "role_group": "Centre Back", "cohort_size": 30}, psrp_10)
        conn.commit()

        res = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, min_minutes=450, same_role=False, percentile_basis="role"
        )
        assert res is not None
        assert res[0]["player_id"] == 2
        assert res[0]["similarity_pct"] == 100.0
        assert res[0]["effective_cohort"] == "Defender"
        assert res[0]["shared_metrics_count"] == 15

        fb_row = next(x for x in res if x["player_id"] == 3)
        assert fb_row["similarity_pct"] == 40.0
        assert fb_row["effective_cohort"] == "Defender"
    finally:
        conn.close()


def test_similarity_xt_pass_replaces_rating_and_excludes_low_confidence():
    assert "rating_pct" not in similarity_repo.SIMILARITY_METRICS
    assert "xt_pass_pos_pct" in similarity_repo.SIMILARITY_METRICS
    assert len(similarity_repo.SIMILARITY_METRICS) == 15

    conn = _create_s2a2_db()
    try:
        # Mark goals & assists as low_confidence = 1 for Centre Back
        conn.execute("INSERT INTO role_metric_quality VALUES ('Centre Back', 'goals', 70, 0.45, 0.45, 1)")
        conn.execute("INSERT INTO role_metric_quality VALUES ('Centre Back', 'assists', 70, 0.72, 0.72, 1)")
        conn.execute("INSERT INTO role_metric_quality VALUES ('Centre Back', 'xt_pass_pos', 70, 0.0, 0.0, 0)")

        base = {m: 70.0 for m in similarity_repo.SIMILARITY_METRICS}
        target_vec = {**base, "goals_pct": 100.0, "assists_pct": 100.0, "xt_pass_pos_pct": 90.0, "rating_pct": 100.0}
        # Cand 2: differs ONLY on low_confidence metrics (goals, assists) + rating_pct -> MUST be 100.0% in role cohort (13 shared)
        cand2_vec = {**base, "goals_pct": 0.0, "assists_pct": 0.0, "xt_pass_pos_pct": 90.0, "rating_pct": 0.0}
        # Cand 3: identical on goals/assists, differs on xt_pass_pos_pct (90 vs 20 -> diff=70 -> RMSE=sqrt(4900/13)=19.41 -> 80.6%)
        cand3_vec = {**base, "goals_pct": 100.0, "assists_pct": 100.0, "xt_pass_pos_pct": 20.0, "rating_pct": 100.0}

        for pid, name, vec in [(1, "CB Target", target_vec), (2, "CB TrueTwin", cand2_vec), (3, "CB LowXtPass", cand3_vec)]:
            conn.execute("INSERT INTO players VALUES (?, ?, '1997-01-01', 'CB', 'Defender', 4, 1)", (pid, name))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 1, 1500)", (pid,))
            conn.execute("INSERT INTO player_role_groups VALUES (?, 'Centre Back', 1500)", (pid,))
            _insert_pct_row(conn, "player_season_percentiles", {"player_id": pid}, vec)
            _insert_pct_row(conn, "player_season_role_percentiles", {"player_id": pid, "role_group": "Centre Back", "cohort_size": 30}, vec)

        filler_vec = {m: 10.0 for m in similarity_repo.SIMILARITY_METRICS}
        for i in range(24):
            fid = 100 + i
            conn.execute("INSERT INTO players VALUES (?, ?, '1998-01-01', 'CB', 'Defender', 5, 2)", (fid, f"CB Fill {i}"))
            conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 2, 900)", (fid,))
            conn.execute("INSERT INTO player_role_groups VALUES (?, 'Centre Back', 900)", (fid,))
            _insert_pct_row(conn, "player_season_percentiles", {"player_id": fid}, filler_vec)
            _insert_pct_row(conn, "player_season_role_percentiles", {"player_id": fid, "role_group": "Centre Back", "cohort_size": 30}, filler_vec)
        conn.commit()

        res_role = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert res_role is not None
        assert res_role[0]["player_id"] == 2
        assert res_role[0]["similarity_pct"] == 100.0
        assert res_role[0]["shared_metrics_count"] == 13
        assert res_role[0]["effective_cohort"] == "Centre Back"
        assert res_role[1]["player_id"] == 3
        assert res_role[1]["similarity_pct"] == 80.6
        assert res_role[1]["shared_metrics_count"] == 13

        # With same_role=False (position_group basis), role low_confidence exclusion is not applied -> 15 shared metrics
        res_group = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, min_minutes=450, same_role=False, percentile_basis="group"
        )
        assert res_group is not None
        assert all(x["shared_metrics_count"] == 15 and x["effective_cohort"] == "Defender" for x in res_group)
    finally:
        conn.close()


def test_similarity_deterministic_tiebreak_and_http_traceability():
    conn = _create_s2a2_db()
    vec = {m: 75.0 for m in similarity_repo.SIMILARITY_METRICS}
    # Target (1) + 3 tied candidates (all 100.0%):
    #   pid=20 (1800m), pid=10 (1200m), pid=11 (1200m) -> exact order [20, 10, 11]
    # Insert intentionally out of order (11, 10, 20) to verify deterministic sort
    for pid, name, mins in [(1, "Target", 1600), (11, "Tie B", 1200), (10, "Tie A", 1200), (20, "Tie HighMins", 1800)]:
        conn.execute("INSERT INTO players VALUES (?, ?, '1999-01-01', 'CM', 'Midfielder', 8, 1)", (pid, name))
        conn.execute("INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 1, ?)", (pid, mins))
        conn.execute("INSERT INTO player_role_groups VALUES (?, 'Central Mid', ?)", (pid, mins))
        _insert_pct_row(conn, "player_season_percentiles", {"player_id": pid}, vec)
    conn.commit()

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)
        resp = client.get("/api/players/1/similar?limit=5&min_minutes=450&same_role=false&percentile_basis=group")
        assert resp.status_code == 200
        body = resp.json()
        assert [x["player_id"] for x in body] == [20, 10, 11]
        for item in body:
            assert item["similarity_pct"] == 100.0
            assert item["shared_metrics_count"] == 15
            assert item["effective_cohort"] == "Midfielder"
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()


# ---------------------------------------------------------------------------
# 4. Read-only Golden Set regression on liga1.db
# ---------------------------------------------------------------------------


@requires_db
def test_golden_set_regression_readonly_liga1_db():
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # 1. Agustín Gómez (873645) with same_role=False, percentile_basis='role' (ML-11)
        ag_group = similarity_repo.get_similar_players(
            conn, player_id=873645, limit=5, same_role=False, percentile_basis="role", tournament="all"
        )
        assert ag_group is not None and len(ag_group) == 5
        assert all(x["effective_cohort"] == "Defender" for x in ag_group)
        assert all(x["role_group"] == "Centre Back" for x in ag_group), (
            f"Expected pure Centre Backs, got {[ (x['name'], x['role_group']) for x in ag_group ]}"
        )

        # Agustín Gómez with same_role=True excludes low_confidence goals/assists (<= 13 shared)
        ag_role = similarity_repo.get_similar_players(
            conn, player_id=873645, limit=5, same_role=True, percentile_basis="role", tournament="all"
        )
        assert ag_role is not None and len(ag_role) == 5
        assert all(x["effective_cohort"] == "Centre Back" and x["shared_metrics_count"] <= 13 for x in ag_role)

        # 2. Eryc Castillo (338957): Winger (all & Apertura) -> Striker (Clausura)
        ec_ap = similarity_repo.get_similar_players(
            conn, player_id=338957, limit=5, same_role=True, percentile_basis="role", tournament="Apertura"
        )
        ec_cl = similarity_repo.get_similar_players(
            conn, player_id=338957, limit=5, same_role=True, percentile_basis="role", tournament="Clausura"
        )
        assert ec_ap is not None and all(x["effective_cohort"] == "Winger" and x["role_group"] == "Winger" for x in ec_ap)
        assert ec_cl is not None and all(
            x["effective_cohort"] == "Striker" and x["role_group"] == "Striker" and x["shared_metrics_count"] <= 14
            for x in ec_cl
        )

        # 3. Patricio Álvarez (805264): GK 10-metric cohort
        pa = similarity_repo.get_similar_players(
            conn, player_id=805264, limit=5, same_role=True, percentile_basis="role", tournament="all"
        )
        assert pa is not None and len(pa) == 5
        assert all(x["effective_cohort"] == "Goalkeeper" and x["shared_metrics_count"] == 10 for x in pa)

        # 4. Yamir Ruidíaz (1107900, 318m < 450m): Striker cohort, >= 9 shared
        yr = similarity_repo.get_similar_players(
            conn, player_id=1107900, limit=5, same_role=True, percentile_basis="role", tournament="all"
        )
        assert yr is not None and len(yr) == 5
        assert all(
            x["effective_cohort"] == "Striker" and x["role_group"] == "Striker" and x["shared_metrics_count"] >= 9
            for x in yr
        )

        # 5. Role-changers Apertura <-> Clausura: Yoshimar Yotún (46988) & Marcos Lliuya (846742)
        yy_ap = similarity_repo.get_similar_players(
            conn, player_id=46988, limit=5, same_role=True, percentile_basis="role", tournament="Apertura"
        )
        yy_cl = similarity_repo.get_similar_players(
            conn, player_id=46988, limit=5, same_role=True, percentile_basis="role", tournament="Clausura"
        )
        assert yy_ap is not None and all(x["effective_cohort"] == "Central Mid" and x["role_group"] == "Central Mid" for x in yy_ap)
        assert yy_cl is not None and all(x["effective_cohort"] == "Defensive Mid" and x["role_group"] == "Defensive Mid" for x in yy_cl)

        rk_yy_cl = ranking_repo.get_player_rankings(
            conn, stat="accurate_passes", role_group="Defensive Mid", tournament="Clausura", limit=100
        )
        assert 46988 in [r["player_id"] for r in rk_yy_cl]

        ml_ap = similarity_repo.get_similar_players(
            conn, player_id=846742, limit=5, same_role=True, percentile_basis="role", tournament="Apertura"
        )
        ml_cl = similarity_repo.get_similar_players(
            conn, player_id=846742, limit=5, same_role=True, percentile_basis="role", tournament="Clausura"
        )
        assert ml_ap is not None and all(x["effective_cohort"] == "Midfielder" for x in ml_ap)
        assert ml_cl is not None and all(x["effective_cohort"] == "Attacking Mid" and x["role_group"] == "Attacking Mid" for x in ml_cl)

        # 6. Ranking floor 90m (Jair Moretti 1482472, 23m, 1G -> 1.00 not 3.91) & GK Apertura save_pct >= 8 (Eder Hermoza 162425, 13 shots)
        rk_goals_0 = ranking_repo.get_player_rankings(conn, stat="goals", min_minutes=0, limit=50)
        moretti = next(r for r in rk_goals_0 if r["player_id"] == 1482472)
        assert moretti["value"] == 1.0

        rk_gk_ap = ranking_repo.get_player_rankings(
            conn, stat="save_pct", position_group="Goalkeeper", tournament="Apertura", limit=50
        )
        assert 162425 in [r["player_id"] for r in rk_gk_ap]
    finally:
        conn.close()
