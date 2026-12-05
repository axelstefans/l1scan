"""
Offline unit & contract tests for Phase 3A (Club General — `/clubs` Mode A backend).

Covers:
1. `get_team_period_metrics` & `get_team_set_piece_metrics`:
   - Phase 2A debt: `set_piece` situations (`corner`, `set-piece`, `free-kick`, `throw-in-set-piece`).
   - `m.status = 'played'` and `m.season_id = 88529` enforcement.
   - Real 1T/2T `avg_xg` and `fouls` from `flashscore_match_team_stats` without denominator dilution,
     direct `player_match_stats` fallback for ALL fouls, and explicit `None` when absent.
2. `get_team_most_used_xi`:
   - Direct SQL `fouls`/`fouls_p90` & `saves`/`saves_p90` under combined `context_filter` (no 4x-8x inflation).
   - `was_substitute = 0` in formation detection.
   - Cards coverage policy (100% incidents vs unfiltered season stats vs `None` on partial filtered cohort).
   - Real `avg_x`/`avg_y` from `player_passes` and empty-cohort `total_matches == 0`.
3. `get_team_pass_network`:
   - Additive metadata (`edges_methodology`, `avg_position_source`, `max_receiver_distance`, `matches_count`).
   - `was_substitute = 0` in cumulative mode, no absent-player fallback, and distance cap `25.0`.
4. `get_team_flashscore_summary`:
   - Additive `venue` and `context_filter` query params.
   - Paired non-NULL `goals_prevented` calculation (no asymmetric `COALESCE(..., 0)`), and `None` preservation.
5. `get_team_attack_zones`, `get_team_defensive_actions`, `get_team_shot_map`, `get_team_matches`:
   - Destination-channel alignment and pure final-third denominator in `attack-zones`.
   - NULL coordinate dropping, `block_height_excl_deep_recoveries_pct`, `fouls` summary, and `density_grid` in `defensive-actions`.
   - NULL coordinate dropping, filtered `players_summary` denominators, and `density_grid` in `shot-map`.
   - Additive `venue` and `context_filter` in `matches`.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app
from api.repositories import team_repo
from api.services.flashscore_service import get_team_flashscore_summary

requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


def _create_phase3a_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            short_name TEXT,
            country TEXT DEFAULT 'Peru',
            logo_url TEXT,
            primary_color TEXT,
            is_active INTEGER DEFAULT 1
        );

        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER,
            name TEXT NOT NULL,
            shirt_number INTEGER,
            position TEXT,
            position_group TEXT,
            date_of_birth TEXT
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
            round INTEGER DEFAULT 1,
            team_id INTEGER NOT NULL,
            opponent_team_id INTEGER NOT NULL,
            is_home INTEGER NOT NULL,
            xg_for REAL,
            xg_against REAL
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

        CREATE TABLE match_goal_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            player_name TEXT,
            minute INTEGER NOT NULL,
            period TEXT,
            is_corner_origin INTEGER DEFAULT 0
        );

        CREATE TABLE match_card_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            player_name TEXT,
            minute INTEGER NOT NULL,
            card_type TEXT NOT NULL,
            rescinded INTEGER DEFAULT 0
        );

        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            flashscore_event_id TEXT NOT NULL,
            team_id INTEGER NOT NULL,
            flashscore_team_id TEXT NOT NULL,
            period TEXT NOT NULL,
            xg REAL,
            xgot REAL,
            shots_total REAL,
            shots_on_target REAL,
            corner_kicks REAL,
            possession REAL,
            passes_completed REAL,
            passes_final_third_completed REAL,
            touches_in_box REAL,
            crosses_total REAL,
            crosses_completed REAL,
            headed_goals REAL,
            big_chances REAL,
            big_chances_scored REAL,
            big_chances_missed REAL,
            fouls REAL,
            xgot_faced REAL,
            goals_conceded REAL,
            goals_prevented REAL
        );

        CREATE TABLE player_match_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            minutes_played INTEGER,
            was_substitute INTEGER DEFAULT 0,
            position TEXT,
            goals INTEGER DEFAULT 0,
            assists INTEGER DEFAULT 0,
            total_shots INTEGER DEFAULT 0,
            tackles INTEGER DEFAULT 0,
            interceptions INTEGER DEFAULT 0,
            fouls INTEGER,
            was_fouled INTEGER,
            saves INTEGER
        );

        CREATE TABLE player_season_stats (
            player_id INTEGER PRIMARY KEY,
            team_id INTEGER NOT NULL,
            yellow_cards INTEGER,
            red_cards INTEGER,
            fouls INTEGER,
            was_fouled INTEGER,
            saves INTEGER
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
            shot_type TEXT,
            body_part TEXT
        );

        CREATE TABLE player_shots_xg (
            shot_id INTEGER PRIMARY KEY,
            calculated_xg REAL
        );

        CREATE TABLE player_passes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_successful INTEGER DEFAULT 1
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

        CREATE TABLE player_dribbles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            x REAL,
            y REAL,
            is_successful INTEGER DEFAULT 1
        );

        CREATE TABLE player_defensive_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            player_id INTEGER NOT NULL,
            x REAL,
            y REAL,
            action_type TEXT
        );

        -- Teams: 2311 Alianza (elite, sea_level), 2305 Universitario (elite, sea_level),
        --        2308 Melgar (elite, altitude), 9999 Llano FC (rest, sea_level)
        INSERT INTO teams (team_id, name, short_name) VALUES (2311, 'Alianza Lima', 'Alianza');
        INSERT INTO teams (team_id, name, short_name) VALUES (2305, 'Universitario', 'U');
        INSERT INTO teams (team_id, name, short_name) VALUES (2308, 'FBC Melgar', 'Melgar');
        INSERT INTO teams (team_id, name, short_name) VALUES (9999, 'Llano FC', 'Llano');
        """
    )

    # Matches for team 2311:
    # M1 (1001): Clausura Home vs Elite (2305) — played, season 88529
    # M2 (1002): Clausura Away vs Altitude+Elite (2308) — played, season 88529
    # M3 (1003): Apertura Home vs Rest (9999) — played, season 88529
    # M4 (1004): Clausura Home vs Rest (9999) — postponed (must be excluded)
    # M5 (1005): Old season 70962 — played (must be excluded)
    conn.executemany(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1001, 88529, "2026-08-10", 5, 2311, 2305, 2, 1, "played"),
            (1002, 88529, "2026-09-10", 9, 2308, 2311, 0, 0, "played"),
            (1003, 88529, "2026-03-15", 6, 2311, 9999, 3, 0, "played"),
            (1004, 88529, "2026-10-01", 12, 2311, 9999, None, None, "postponed"),
            (1005, 70962, "2025-09-01", 10, 2311, 9999, 5, 0, "played"),
        ],
    )
    conn.commit()
    return conn


def _override_client(db: sqlite3.Connection) -> Iterator[TestClient]:
    def _dep():
        yield db

    app.dependency_overrides[get_db] = _dep
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_period_metrics_set_piece_situations_and_season_status_filter():
    db = _create_phase3a_db()
    try:
        # Insert match_period_stats for M1, M2, M4 (postponed), M5 (old season)
        for mid, team_g, opp_g in [(1001, 2, 1), (1002, 0, 0), (1004, 4, 0), (1005, 5, 0)]:
            opp_id = 2305 if mid == 1001 else (2308 if mid == 1002 else 9999)
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, 'ALL', 55, 6, 9, 2, 0, ?)", (mid, 2311, team_g))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, 'ALL', 45, 4, 8, 1, 0, ?)", (mid, opp_id, opp_g))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '1ST', 54, 3, 4, 1, 0, ?)", (mid, 2311, team_g))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '1ST', 46, 2, 4, 0, 0, ?)", (mid, opp_id, opp_g))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '2ND', 56, 3, 5, 1, 0, 0)", (mid, 2311))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '2ND', 44, 2, 4, 1, 0, 0)", (mid, opp_id))

        # Shots for M1 (home=2311): all 4 real set-piece situations + penalty + regular
        # Also shots in M4 (postponed) and M5 (old season) that MUST be ignored
        shots = [
            (1, 1001, 1, 88529, 1, 10.0, 50.0, 10.0, "corner", "goal", "head", 0.25),
            (2, 1001, 1, 88529, 1, 14.0, 48.0, 14.0, "set-piece", "save", "right", 0.15),
            (3, 1001, 1, 88529, 1, 22.0, 52.0, 22.0, "free-kick", "goal", "right", 0.10),
            (4, 1001, 1, 88529, 1, 12.0, 45.0, 12.0, "throw-in-set-piece", "miss", "head", 0.20),
            (5, 1001, 1, 88529, 1, 11.0, 50.0, 11.0, "penalty", "goal", "right", 0.78),
            (6, 1001, 1, 88529, 1, 15.0, 50.0, 15.0, "regular", "miss", "right", 0.12),
            # Conceded set-piece goal in M1 (away=2305 -> is_home=0)
            (7, 1001, 2, 88529, 0, 13.0, 50.0, 13.0, "set-piece", "goal", "head", 0.30),
            (8, 1001, 2, 88529, 0, 20.0, 50.0, 20.0, "free-kick", "save", "right", 0.08),
            # Should be ignored (postponed M4 & old season M5)
            (9, 1004, 1, 88529, 1, 10.0, 50.0, 10.0, "corner", "goal", "head", 0.50),
            (10, 1005, 1, 70962, 1, 10.0, 50.0, 10.0, "set-piece", "goal", "head", 0.50),
        ]
        for sid, mid, pid, sea, ih, cx, cy, dm, sit, st, bp, xg in shots:
            db.execute("INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (sid, mid, pid, sea, ih, cx, cy, dm, sit, st, bp))
            db.execute("INSERT INTO player_shots_xg VALUES (?, ?)", (sid, xg))
        db.commit()

        res_for = team_repo.get_team_period_metrics(db, 2311, tournament="Clausura", mode="for")
        assert res_for["matches_count"] == 2  # M1 + M2 only (M4 postponed & M5 old season excluded)
        sp_for = res_for["set_pieces"]
        assert sp_for["set_piece_shots"] == 4
        assert sp_for["set_piece_goals"] == 2
        assert sp_for["set_piece_xg"] == pytest.approx(0.70, abs=0.001)
        assert sp_for["set_piece_goals_conceded"] == 1

        # mode='against' flips perspective cleanly
        res_against = team_repo.get_team_period_metrics(db, 2311, tournament="Clausura", mode="against")
        sp_ag = res_against["set_pieces"]
        assert sp_ag["set_piece_shots"] == 2  # shots 7 (set-piece) + 8 (free-kick)
        assert sp_ag["set_piece_goals"] == 1
        assert sp_ag["set_piece_xg"] == pytest.approx(0.38, abs=0.001)
        assert sp_ag["set_piece_goals_conceded"] == 2

        # Wrapper endpoint get_team_set_piece_metrics stays aligned
        wrapped = team_repo.get_team_set_piece_metrics(db, 2311, tournament="Clausura", mode="for")
        assert wrapped["set_piece_goals"] == 2
        assert wrapped["set_piece_xg"] == pytest.approx(0.70, abs=0.001)
    finally:
        db.close()


def test_period_metrics_flashscore_xg_fouls_no_dilution_and_null_preservation():
    db = _create_phase3a_db()
    try:
        # 2 Clausura played matches (M1, M2) in match_period_stats & team_match_metrics,
        # but ONLY M1 exists in flashscore_match_team_stats -> Flashscore averages MUST divide by 1 (no dilution!)
        for mid, opp_id, ih, xgf, xga in [(1001, 2305, 1, 1.80, 0.90), (1002, 2308, 0, 0.60, 0.70)]:
            db.execute("INSERT INTO match_period_stats VALUES (?, 2311, 'ALL', 50, 5, 4, 2, 0, 1)", (mid,))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, 'ALL', 50, 4, 4, 1, 0, 1)", (mid, opp_id))
            db.execute("INSERT INTO match_period_stats VALUES (?, 2311, '1ST', 50, 2, 2, 1, 0, 0)", (mid,))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '1ST', 50, 2, 2, 0, 0, 1)", (mid, opp_id))
            db.execute("INSERT INTO match_period_stats VALUES (?, 2311, '2ND', 50, 3, 2, 1, 0, 1)", (mid,))
            db.execute("INSERT INTO match_period_stats VALUES (?, ?, '2ND', 50, 2, 2, 1, 0, 0)", (mid, opp_id))
            db.execute(
                "INSERT INTO team_match_metrics (match_id, season_id, tournament, match_date, team_id, opponent_team_id, is_home, xg_for, xg_against) VALUES (?, 88529, 'Clausura', '2026-08-10', 2311, ?, ?, ?, ?)",
                (mid, opp_id, ih, xgf, xga),
            )

        # Flashscore present ONLY for M1: 1T xG=0.55 / fouls=6, 2T xG=1.25 / fouls=7, ALL fouls=13 (opp fouls=11)
        fs_rows = [
            (1001, "ev1", 2311, "fsA", "1T", 0.55, 6.0),
            (1001, "ev1", 2305, "fsU", "1T", 0.30, 5.0),
            (1001, "ev1", 2311, "fsA", "2T", 1.25, 7.0),
            (1001, "ev1", 2305, "fsU", "2T", 0.60, 6.0),
            (1001, "ev1", 2311, "fsA", "ALL", 1.80, 13.0),
            (1001, "ev1", 2305, "fsU", "ALL", 0.90, 11.0),
        ]
        for mid, ev, tid, ftid, per, xg, fl in fs_rows:
            db.execute(
                "INSERT INTO flashscore_match_team_stats (match_id, flashscore_event_id, team_id, flashscore_team_id, period, xg, fouls) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mid, ev, tid, ftid, per, xg, fl),
            )
        db.commit()

        res = team_repo.get_team_period_metrics(db, 2311, tournament="Clausura", mode="for")
        assert res["matches_count"] == 2
        assert res["xg_half_source"] == "flashscore"
        assert res["fouls_source"] == "flashscore"
        # Non-diluted Flashscore half xG and fouls (divided by 1 present match, NOT 2)
        assert res["periods"]["1ST"]["avg_xg"] == pytest.approx(0.55, abs=0.001)
        assert res["periods"]["2ND"]["avg_xg"] == pytest.approx(1.25, abs=0.001)
        assert res["periods"]["ALL"]["avg_xg"] == pytest.approx(1.20, abs=0.001)  # (1.80 + 0.60) / 2
        assert res["periods"]["1ST"]["avg_fouls"] == pytest.approx(6.0, abs=0.001)
        assert res["periods"]["2ND"]["avg_fouls"] == pytest.approx(7.0, abs=0.001)
        assert res["discipline_stats"]["fouls_committed_avg"] == pytest.approx(13.0, abs=0.001)
        assert res["discipline_stats"]["fouls_drawn_avg"] == pytest.approx(11.0, abs=0.001)

        # mode='against' reads opponent real half xG (0.30 and 0.60)
        res_ag = team_repo.get_team_period_metrics(db, 2311, tournament="Clausura", mode="against")
        assert res_ag["periods"]["1ST"]["avg_xg"] == pytest.approx(0.30, abs=0.001)
        assert res_ag["periods"]["2ND"]["avg_xg"] == pytest.approx(0.60, abs=0.001)

        # When Flashscore has NO rows (Apertura M3), avg_xg 1T/2T MUST be None (no synthetic split),
        # and ALL fouls falls back cleanly to player_match_stats without any 3.25 multiplier.
        db.execute("INSERT INTO match_period_stats VALUES (1003, 2311, 'ALL', 60, 7, 3, 1, 0, 3)")
        db.execute("INSERT INTO match_period_stats VALUES (1003, 9999, 'ALL', 40, 2, 3, 2, 0, 0)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, fouls, was_fouled) VALUES (1003, 10, 2311, 90, 5, 4)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, fouls, was_fouled) VALUES (1003, 11, 2311, 90, 6, 5)")
        db.commit()

        res_ap = team_repo.get_team_period_metrics(db, 2311, tournament="Apertura", mode="for")
        assert res_ap["xg_half_source"] is None
        assert res_ap["periods"]["1ST"]["avg_xg"] is None
        assert res_ap["periods"]["2ND"]["avg_xg"] is None
        assert res_ap["fouls_source"] == "player_match_stats"
        assert res_ap["discipline_stats"]["fouls_committed_avg"] == pytest.approx(11.0, abs=0.001)
        assert res_ap["discipline_stats"]["fouls_drawn_avg"] == pytest.approx(9.0, abs=0.001)

        # Empty cohort -> NULL preservation
        res_empty = team_repo.get_team_period_metrics(db, 2311, tournament="Apertura", venue="away")
        assert res_empty["matches_count"] == 0
        assert res_empty["periods"]["ALL"]["avg_xg"] is None
        assert res_empty["discipline_stats"]["fouls_committed_avg"] is None
        assert res_empty["discipline_stats"]["cards_for_avg"] is None
        assert res_empty["corner_stats"]["corners_for_avg"] is None
    finally:
        db.close()


def test_most_used_xi_direct_fouls_saves_formation_and_cards_coverage():
    db = _create_phase3a_db()
    try:
        # Create 11 starters in 4-3-3 + 1 substitute with granular position (which used to break formation detection!)
        lineup = [
            (1, "Arquero", 1, "GK", "Goalkeeper"),
            (2, "LatDer", 2, "RB", "Defender"),
            (3, "CentDer", 3, "RCB", "Defender"),
            (4, "CentIzq", 4, "LCB", "Defender"),
            (5, "LatIzq", 5, "LB", "Defender"),
            (6, "Pivote", 6, "CDM", "Midfielder"),
            (7, "IntDer", 8, "RCM", "Midfielder"),
            (8, "IntIzq", 10, "LCM", "Midfielder"),
            (9, "ExtDer", 7, "RW", "Forward"),
            (10, "Delantero", 9, "ST", "Forward"),
            (11, "ExtIzq", 11, "LW", "Forward"),
            (12, "Suplente", 19, "ST", "Forward"),
        ]
        for pid, name, num, pos, grp in lineup:
            db.execute(
                "INSERT INTO players VALUES (?, 2311, ?, ?, ?, ?, '1998-05-01')",
                (pid, name, num, pos, grp),
            )
            # Inflated full-season stats (e.g. 20 matches worth) to verify NO 4x-8x leak under context_filter
            db.execute(
                "INSERT INTO player_season_stats VALUES (?, 2311, ?, ?, ?, ?, ?)",
                (pid, 4 if pid == 6 else 1, 1 if pid == 3 else 0, 40 if pid == 6 else 10, 10, 60 if pid == 1 else 0),
            )

        # M1 (Clausura Home vs Elite) + M3 (Apertura Home vs Rest)
        for mid in (1001, 1003):
            for pid, _, _, pos, _ in lineup[:11]:
                fouls_val = 2 if pid == 6 else 1
                saves_val = 4 if pid == 1 else 0
                db.execute(
                    "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, fouls, was_fouled, saves) VALUES (?, ?, 2311, 90, 0, ?, ?, 1, ?)",
                    (mid, pid, pos, fouls_val, saves_val),
                )
            # Substitute with granular position 'ST' (was_substitute = 1)
            db.execute(
                "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, fouls, was_fouled, saves) VALUES (?, 12, 2311, 15, 1, 'ST', 1, 0, 0)",
                (mid,),
            )

        # Real pass starts for player 6 in M1
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 6, 48.0, 52.0, 60.0, 50.0, 1)")
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 6, 52.0, 48.0, 62.0, 48.0, 1)")

        # Cards in M1 only (M2 and M3 have NO card incidents -> M1=100% covered in Clausura+home, partial in Clausura all)
        db.execute("INSERT INTO match_card_incidents (match_id, team_id, player_id, minute, card_type, rescinded) VALUES (1001, 2311, 6, 35, 'yellow', 0)")
        db.execute("INSERT INTO match_card_incidents (match_id, team_id, player_id, minute, card_type, rescinded) VALUES (1001, 2311, 6, 70, 'yellow', 1)")  # rescinded -> ignored
        db.execute("INSERT INTO match_card_incidents (match_id, team_id, player_id, minute, card_type, rescinded) VALUES (1001, 2311, 3, 80, 'yellowRed', 0)")
        db.commit()

        # Case 1: Clausura + home + vs_elite -> ONLY M1 -> 100% card coverage!
        xi_m1 = team_repo.get_team_most_used_xi(db, 2311, tournament="Clausura", venue="home", context_filter="vs_elite")
        assert xi_m1["formation"] == "4-3-3"  # was_substitute=0 prevented 12-slot rejection!
        assert xi_m1["total_matches"] == 1
        assert xi_m1["cards_source"] == "match_card_incidents"
        assert xi_m1["cards_coverage_pct"] == 100.0
        p6 = next(p for p in xi_m1["players"] if p["player_id"] == 6)
        p3 = next(p for p in xi_m1["players"] if p["player_id"] == 3)
        gk = next(p for p in xi_m1["players"] if p["player_id"] == 1)
        # Direct cohort fouls & saves (2 fouls/90, 4 saves/90 — NOT 40/90 or 60/90!)
        assert p6["fouls"] == 2
        assert p6["fouls_p90"] == pytest.approx(2.0, abs=0.01)
        assert gk["saves"] == 4
        assert gk["saves_p90"] == pytest.approx(4.0, abs=0.01)
        assert gk["fouls"] is None
        # Exact non-rescinded cards from match_card_incidents
        assert p6["yellow_cards"] == 1
        assert p6["red_cards"] == 0
        assert p3["red_cards"] == 1
        # Real average position from player_passes for p6, None for p3 without passes
        assert p6["avg_x"] == pytest.approx(50.0, abs=0.1)
        assert p6["avg_y"] == pytest.approx(50.0, abs=0.1)
        assert p3["avg_x"] is None

        # Case 2: Clausura (M1 + M2, where M2 has no card incidents) -> filtered partial coverage -> None!
        xi_partial = team_repo.get_team_most_used_xi(db, 2311, tournament="Clausura")
        assert xi_partial["cards_source"] == "unavailable_partial_coverage"
        assert xi_partial["cards_matches_covered"] == 1
        assert xi_partial["cards_coverage_pct"] == 50.0
        p6_part = next(p for p in xi_partial["players"] if p["player_id"] == 6)
        assert p6_part["yellow_cards"] is None
        assert p6_part["red_cards"] is None

        # Case 3: Unfiltered (all/all/all) with partial incident coverage -> player_season_stats without proration
        xi_all = team_repo.get_team_most_used_xi(db, 2311, tournament="all", venue="all", context_filter="all")
        assert xi_all["cards_source"] == "player_season_stats"
        p6_all = next(p for p in xi_all["players"] if p["player_id"] == 6)
        assert p6_all["yellow_cards"] == 4  # exact season stat, no proration
        assert p6_all["fouls"] == 4  # direct cohort sum (2 in M1 + 2 in M3)

        # Case 4: Empty cohort -> total_matches == 0, players == []
        xi_empty = team_repo.get_team_most_used_xi(db, 2311, tournament="Apertura", venue="away")
        assert xi_empty["total_matches"] == 0
        assert xi_empty["max_minutes"] == 0
        assert xi_empty["players"] == []
    finally:
        db.close()


def test_pass_network_starters_only_distance_cap_and_no_absent_fallback():
    db = _create_phase3a_db()
    try:
        # 2 starters (P1 CDM at x=30, y=50; P2 CM at x=45, y=50) + 1 substitute (P3 with high sub mins)
        db.execute("INSERT INTO players VALUES (1, 2311, 'Pivote', 6, 'CDM', 'Midfielder', NULL)")
        db.execute("INSERT INTO players VALUES (2, 2311, 'Interior', 8, 'CM', 'Midfielder', NULL)")
        db.execute("INSERT INTO players VALUES (3, 2311, 'Suplente', 14, 'CM', 'Midfielder', NULL)")

        # M1: P1 and P2 both start; P3 is substitute (must be excluded in cumulative mode)
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, tackles, interceptions) VALUES (1001, 1, 2311, 90, 0, 'CDM', 2, 1)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, tackles, interceptions) VALUES (1001, 2, 2311, 90, 0, 'CM', 1, 0)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, tackles, interceptions) VALUES (1001, 3, 2311, 80, 1, 'CM', 0, 0)")
        # M2: ONLY P1 starts (P2 absent -> passes by P1 in M2 must NOT be assigned to absent P2!)
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, tackles, interceptions) VALUES (1002, 1, 2311, 90, 0, 'CDM', 1, 0)")

        # Passes in M1:
        # - P1 -> near P2 (46, 50): dist = 1 <= 25 -> KEPT
        # - P1 -> far away (90, 90): dist > 50 > 25 -> DISCARDED by distance cap
        # - P2 -> near P1 (30, 50): gives P2 centroid (45, 50)
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 1, 30.0, 50.0, 46.0, 50.0, 1)")
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 1, 30.0, 50.0, 90.0, 90.0, 1)")
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 2, 45.0, 50.0, 31.0, 50.0, 1)")
        # Pass in M2 by P1 landing right on P2's average coords (45, 50), while P2 did NOT play M2 -> MUST NOT count!
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1002, 1, 30.0, 50.0, 45.0, 50.0, 1)")
        db.commit()

        net = team_repo.get_team_pass_network(db, 2311, tournament="Clausura")
        assert net is not None
        assert net["edges_methodology"] == "spatial_proximity_proxy"
        assert net["avg_position_source"] == "successful_pass_starts"
        assert net["max_receiver_distance"] == 25.0
        assert net["matches_count"] == 2

        node_ids = {n["player_id"] for n in net["nodes"]}
        assert node_ids == {1, 2}  # Substitute P3 excluded!

        # Edge 1->2 has count=1 (only the short pass in M1; far pass & M2 absent-player pass excluded)
        e12 = next(e for e in net["edges"] if e["passer_id"] == 1 and e["receiver_id"] == 2)
        assert e12["pass_count"] == 1
        assert e12["passes_per_match"] == pytest.approx(0.5, abs=0.01)

        # Single match mode also enforces distance cap and additive metadata
        net_m1 = team_repo.get_team_pass_network(db, 2311, match_id=1001)
        assert net_m1 is not None
        assert net_m1["matches_count"] == 1
        assert net_m1["max_receiver_distance"] == 25.0
        e12_m1 = next(e for e in net_m1["edges"] if e["passer_id"] == 1 and e["receiver_id"] == 2)
        assert e12_m1["pass_count"] == 1
        assert e12_m1["passes_per_match"] == 1.0
    finally:
        db.close()


def test_flashscore_summary_filters_paired_goals_prevented_and_nulls():
    db = _create_phase3a_db()
    try:
        # M1 (Clausura Home vs Elite 2305): both xgot_faced=1.60 and goals_conceded=1 -> valid (+0.60 prevented)
        # M2 (Clausura Away vs Altitude 2308): xgot_faced=2.00 but goals_conceded=NULL -> MUST NOT enter goals_prevented!
        # M3 (Apertura Home vs Rest 9999): xgot_faced=NULL but goals_conceded=2 -> MUST NOT enter goals_prevented!
        rows = [
            (1001, "ev1", 2311, "fsA", "ALL", 1.80, 1.40, 1.60, 1.0),
            (1001, "ev1", 2305, "fsU", "ALL", 0.90, 1.60, 1.40, 2.0),
            (1001, "ev1", 2311, "fsA", "1T", 0.70, 0.50, 0.60, 0.0),
            (1001, "ev1", 2305, "fsU", "1T", 0.40, 0.60, 0.50, 1.0),
            # Note: 2T intentionally omitted in M1 to verify None period behavior
            (1002, "ev2", 2311, "fsA", "ALL", 0.90, 0.50, 2.00, None),
            (1002, "ev2", 2308, "fsM", "ALL", 1.20, 2.00, 0.50, 0.0),
            (1003, "ev3", 2311, "fsA", "ALL", 2.20, 1.80, None, 2.0),
            (1003, "ev3", 9999, "fsL", "ALL", 0.40, None, 1.80, 3.0),
        ]
        for mid, ev, tid, ftid, per, xg, xgot, xgf, gc in rows:
            db.execute(
                "INSERT INTO flashscore_match_team_stats (match_id, flashscore_event_id, team_id, flashscore_team_id, period, xg, xgot, xgot_faced, goals_conceded) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, ev, tid, ftid, per, xg, xgot, xgf, gc),
            )
        db.commit()

        # Full season: 3 matches analyzed, but ONLY M1 has both xgot_faced & goals_conceded non-NULL
        summary_all = get_team_flashscore_summary(db, team_id=2311, tournament="all")
        assert summary_all is not None
        assert summary_all["matches_analyzed"] == 3
        gk_all = summary_all["goalkeeper_efficiency"]
        assert gk_all["gk_matches_analyzed"] == 1
        assert gk_all["xgot_faced"] == pytest.approx(1.60, abs=0.001)
        assert gk_all["goals_conceded"] == 1
        assert gk_all["goals_prevented"] == pytest.approx(0.60, abs=0.001)
        assert gk_all["prevented_per_match"] == pytest.approx(0.60, abs=0.001)
        assert summary_all["periods"]["2T"] is None

        # Via FastAPI router: venue=away & context_filter=altitude -> ONLY M2 (unpaired NULL goals_conceded) -> None!
        for client in _override_client(db):
            resp = client.get("/api/teams/2311/flashscore-summary?tournament=Clausura&venue=away&context_filter=altitude")
            assert resp.status_code == 200
            data = resp.json()
            assert data["venue"] == "away"
            assert data["context_filter"] == "altitude"
            assert data["matches_analyzed"] == 1
            assert data["goalkeeper_efficiency"]["gk_matches_analyzed"] == 0
            assert data["goalkeeper_efficiency"]["xgot_faced"] is None
            assert data["goalkeeper_efficiency"]["goals_conceded"] is None
            assert data["goalkeeper_efficiency"]["goals_prevented"] is None
            assert data["goalkeeper_efficiency"]["prevented_per_match"] is None

            # venue=home & context_filter=vs_elite -> ONLY M1
            resp_m1 = client.get("/api/teams/2311/flashscore-summary?tournament=Clausura&venue=home&context_filter=vs_elite")
            assert resp_m1.status_code == 200
            d1 = resp_m1.json()
            assert d1["matches_analyzed"] == 1
            assert d1["periods"]["ALL"]["avg_xg"] == pytest.approx(1.80, abs=0.001)
    finally:
        db.close()


def test_attack_zones_destination_channel_denominator_and_per_match():
    db = _create_phase3a_db()
    try:
        db.execute("INSERT INTO players VALUES (1, 2311, 'Extremo', 7, 'RW', 'Forward', NULL)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played) VALUES (1001, 1, 2311, 90)")

        # Pass 1: diagonal switch from LEFT flank (y_start=90 -> 100-y=10) into RIGHT flank (y_end=10 -> 100-y=90),
        # crossing into final third (x_start=50 -> x_end=75). Must map to right_flank (destination)!
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 1, 50.0, 90.0, 75.0, 10.0, 1)")
        # Pass 2: already inside final third (x_start=72) entering box centrally (x_end=90, y_end=50).
        # Counts as box_infiltration in center, MUST NOT inflate total_entries denominator!
        db.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 1, 72.0, 10.0, 90.0, 50.0, 1)")
        # Shot in right_flank (coord_y=90 -> canonical right_flank)
        db.execute("INSERT INTO player_shots VALUES (1, 1001, 1, 88529, 1, 15.0, 90.0, 18.0, 'regular', 'goal', 'right')")
        db.execute("INSERT INTO player_shots_xg VALUES (1, 0.35)")
        db.commit()

        res = team_repo.get_team_attack_zones(db, 2311, tournament="Clausura", venue="home")
        assert res is not None
        assert res["channel_coordinate_basis"] == "destination"
        assert res["matches_count"] == 1
        assert res["total_entries"] == 1  # Pure final-third entries (Pass 1 only)
        assert res["box_entries_total"] == 1  # Pass 2
        assert res["box_entry_conversion_pct"] == pytest.approx(100.0, abs=0.1)
        assert res["dominant_channel"] == "right_flank"
        assert res["most_dangerous_channel"] == "right_flank"

        rf = next(c for c in res["channels"] if c["channel_id"] == "right_flank")
        lf = next(c for c in res["channels"] if c["channel_id"] == "left_flank")
        assert rf["entries_count"] == 1
        assert rf["entries_per_match"] == 1.0
        assert rf["box_infiltrations"] == 1  # Cross from right_flank (y_start=10 -> 100-y=90) into box
        assert lf["entries_count"] == 0

        # Empty cohort -> None in conversion & channels
        res_empty = team_repo.get_team_attack_zones(db, 2311, tournament="Apertura", venue="away")
        assert res_empty is not None
        assert res_empty["matches_count"] == 0
        assert res_empty["box_entry_conversion_pct"] is None
        assert res_empty["dominant_channel"] is None
        assert res_empty["most_dangerous_channel"] is None
    finally:
        db.close()


def test_defensive_actions_null_coords_block_height_and_density_grid():
    db = _create_phase3a_db()
    try:
        db.execute("INSERT INTO players VALUES (1, 2311, 'Defensa', 4, 'CB', 'Defender', NULL)")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played) VALUES (1001, 1, 2311, 90)")

        actions = [
            (1001, 1, 20.0, 40.0, "recovery"),       # deep recovery (x <= 25)
            (1001, 1, 60.0, 50.0, "won_tackle"),     # midfield/high engagement
            (1001, 1, 50.0, 60.0, "foul"),           # foul counted in summary.fouls
            (1001, 1, None, 50.0, "interception"),   # NULL coord -> MUST be skipped
        ]
        db.executemany(
            "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type) VALUES (?, ?, ?, ?, ?)",
            actions,
        )
        db.commit()

        res = team_repo.get_team_defensive_actions(db, 2311, tournament="Clausura", venue="home")
        assert res is not None
        assert res["matches_count"] == 1
        assert res["summary"]["total_events"] == 3  # NULL row dropped
        assert res["summary"]["fouls"] == 1
        assert res["summary"]["tackles_won_pct"] == 100.0
        assert res["deep_recoveries_excluded_count"] == 1
        # Opta block height includes deep outfield recovery: avg(20, 60, 50) = 43.3
        assert res["block_height_pct"] == pytest.approx(43.3, abs=0.1)
        # Excluding deep recovery (x<=25): avg(60, 50) = 55.0
        assert res["block_height_excl_deep_recoveries_pct"] == pytest.approx(55.0, abs=0.1)
        assert len(res["density_grid"]) == 30
        assert sum(c["count"] for c in res["density_grid"]) == 3

        # Empty cohort -> NULL preservation (no fake 0.0 / Bloque Bajo)
        res_empty = team_repo.get_team_defensive_actions(db, 2311, tournament="Apertura", venue="away")
        assert res_empty is not None
        assert res_empty["block_height_pct"] is None
        assert res_empty["block_height_m"] is None
        assert res_empty["block_classification"] is None
        assert res_empty["summary"]["tackles_won_pct"] is None
    finally:
        db.close()


def test_shot_map_null_coords_player_denominators_density_grid_and_matches_filters():
    db = _create_phase3a_db()
    try:
        db.execute("INSERT INTO players VALUES (1, 2311, 'Goleador', 9, 'ST', 'Forward', NULL)")
        # Player 1 played in M1 (home vs elite) only, NOT in M2 (away vs altitude)
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played) VALUES (1001, 1, 2311, 90)")

        # 2 valid shots + 1 NULL coord shot (must be dropped)
        shots = [
            (1, 1001, 1, 88529, 1, 10.0, 50.0, 10.0, "regular", "goal", "right", 0.40),
            (2, 1001, 1, 88529, 1, 18.0, 45.0, 18.0, "regular", "save", "left", 0.10),
            (3, 1001, 1, 88529, 1, None, 50.0, 12.0, "regular", "miss", "right", 0.20),
        ]
        for sid, mid, pid, sea, ih, cx, cy, dm, sit, st, bp, xg in shots:
            db.execute("INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (sid, mid, pid, sea, ih, cx, cy, dm, sit, st, bp))
            db.execute("INSERT INTO player_shots_xg VALUES (?, ?)", (sid, xg))
        db.commit()

        # Clausura all has 2 team matches (M1, M2), but Goleador played only 1 match (M1)!
        res = team_repo.get_team_shot_map(db, 2311, tournament="Clausura", mode="for")
        assert res is not None
        assert res["summary"]["total_shots"] == 2  # NULL coord shot dropped
        assert res["summary"]["matches_played"] == 2
        assert res["summary"]["shots_per_match"] == pytest.approx(1.0, abs=0.01)  # 2 / 2 team matches
        assert len(res["density_grid"]) == 30
        assert sum(c["count"] for c in res["density_grid"]) == 2

        assert len(res["players_summary"]) == 1
        ps = res["players_summary"][0]
        assert ps["player_id"] == 1
        assert ps["matches_played"] == 1  # player appeared in 1 of 2 Clausura matches
        assert ps["shots_per_match"] == pytest.approx(2.0, abs=0.01)  # 2 / 1 (NOT 2 / 2)
        assert ps["xg_per_match"] == pytest.approx(0.50, abs=0.01)

        # Empty cohort -> NULL preservation
        res_empty = team_repo.get_team_shot_map(db, 2311, tournament="Apertura", venue="away")
        assert res_empty is not None
        assert res_empty["summary"]["matches_played"] == 0
        assert res_empty["summary"]["xg_per_shot"] is None
        assert res_empty["summary"]["on_target_pct"] is None
        assert res_empty["summary"]["shots_per_match"] is None
        assert res_empty["summary"]["xg_per_match"] is None

        # Matches endpoint additive venue & context_filter
        for client in _override_client(db):
            m_all = client.get("/api/teams/2311/matches?tournament=Clausura").json()
            assert [m["match_id"] for m in m_all] == [1002, 1001]
            m_home_elite = client.get("/api/teams/2311/matches?tournament=Clausura&venue=home&context_filter=vs_elite").json()
            assert [m["match_id"] for m in m_home_elite] == [1001]
            m_alt = client.get("/api/teams/2311/matches?tournament=Clausura&context_filter=altitude").json()
            assert [m["match_id"] for m in m_alt] == [1002]
    finally:
        db.close()


@requires_db
def test_live_db_phase3a_golden_set_smoke():
    """Read-only Golden Set sanity check on liga1.db for Alianza Lima (2311)."""
    client = TestClient(app)

    pm = client.get("/api/teams/2311/period-metrics?tournament=Clausura")
    assert pm.status_code == 200
    pm_data = pm.json()
    assert pm_data["xg_half_source"] == "flashscore"
    assert pm_data["fouls_source"] == "flashscore"
    assert pm_data["periods"]["1ST"]["avg_xg"] is not None
    assert pm_data["periods"]["2ND"]["avg_xg"] is not None
    assert 6.0 <= pm_data["discipline_stats"]["fouls_committed_avg"] <= 20.0
    assert pm_data["set_pieces"]["set_piece_shots"] > 0

    xi = client.get("/api/teams/2311/most-used-xi?tournament=all&context_filter=vs_elite")
    assert xi.status_code == 200
    xi_data = xi.json()
    assert xi_data["total_matches"] > 0
    for p in xi_data["players"]:
        if p["fouls_p90"] is not None:
            assert p["fouls_p90"] < 6.0  # No 4x-8x inflation bug
        if p["saves_p90"] is not None:
            assert p["saves_p90"] < 12.0

    pn = client.get("/api/teams/2311/pass-network?tournament=Clausura")
    assert pn.status_code == 200
    pn_data = pn.json()
    assert pn_data["edges_methodology"] == "spatial_proximity_proxy"
    assert pn_data["max_receiver_distance"] == 25.0
    assert pn_data["matches_count"] == 17

    fs = client.get("/api/teams/2311/flashscore-summary?tournament=Clausura&venue=home&context_filter=vs_rest")
    assert fs.status_code == 200
    fs_data = fs.json()
    assert fs_data["venue"] == "home"
    assert fs_data["context_filter"] == "vs_rest"
    assert fs_data["matches_analyzed"] > 0

    az = client.get("/api/teams/2311/attack-zones?tournament=Clausura")
    assert az.status_code == 200
    assert az.json()["channel_coordinate_basis"] == "destination"

    da = client.get("/api/teams/2311/defensive-actions?tournament=Clausura")
    assert da.status_code == 200
    da_data = da.json()
    assert sum(c["count"] for c in da_data["density_grid"]) == da_data["summary"]["total_events"]

    sm = client.get("/api/teams/2311/shot-map?tournament=Clausura")
    assert sm.status_code == 200
    sm_data = sm.json()
    assert sum(c["count"] for c in sm_data["density_grid"]) == sm_data["summary"]["total_shots"]
    assert len(sm_data["players_summary"]) > 0
