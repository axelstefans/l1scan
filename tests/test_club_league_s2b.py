"""
Offline unit tests and read-only `liga1.db` regression suite for Sub-phase S2B
(Backend Club Mode A + League & Referees in `api/`).

Covers:
1. Referees (`TM-01`, `TM-03`, `TM-05`, `DB-10`):
   - `stats_1t_matches_count` exposed on summary/detail.
   - `over_4_5_cards` requires both yellow and red cards non-NULL.
   - Historical tournament classification by month (`strftime('%m', match_date) < '06'`), no hardcoded `'2026-06-01'`.
   - Strict `m.status = 'played'`, `None` preservation in `home_score`/`away_score` and `home_cards_pct` when `stats_matches_count == 0`.
   - CTE predicate pushdown in `get_referee_matches`.
2. Team League Metrics & Shot Zones (`TM-05`, `TM-06`, `ML-15`, `ML-16`, `ML-22`, `DB-07`):
   - `NULL` preservation on all 6 accumulated `xt_*` metrics when `xt_matches_played == 0`.
   - Strict `m.status = 'played'` and `season_id` isolation in `get_team_metrics` & `get_team_shot_zones`.
   - Additive `progressive_passes_per_match` & `final_third_passes_per_match`.
   - `ShotTacticsSummary` returns `None` (no `0.0`) when `total_shots == 0` or coords/distances missing.
3. Flashscore Summary & Period Metrics (`ML-08`, `ML-16`, `DB-02`, `CL-01`, `CL-05`, `CL-07`):
   - Exact `SUM/SUM` `cross_accuracy_pct` (no ratio of rounded averages).
   - Own-goal deduction in `goals_prevented` (`period = 'ALL'`, parity with `build_gk_xgot_cte`).
   - Data-driven exclusion of corrupt all-zeros / zero-coverage Flashscore rows in `flashscore_service` and `get_team_period_metrics`.
   - Tournament classification prefers `team_match_metrics.tournament` over date heuristic.
   - `mode='against'` fixes: `corners_conceded_over_4_5` never duplicates `over_4_5_corners_for`; `discipline_stats` stays internally coherent on club's own discipline.
   - Denominator-zero percentages/per-match metrics return `None` instead of `0.0`.
4. Defensive Territory, Attack Zones, Most-Used XI & Goal Contributions (`CL-06`, `CL-09`, `CL-10`, `ML-07`, `ML-08`, `ML-15`, `DB-03`):
   - `block_classification` aligned to `block_height_excl_deep_recoveries_pct`; `high_recoveries` at `x >= 60.0`.
   - `FINAL_THIRD_X = 66.67` and additive conversion metadata in `attack-zones`; `season_id` isolation in single-match queries.
   - `/90` floor (`max(mins, 90.0)`) and cohort-scoped `player_season_stats` in `get_team_most_used_xi`.
   - Repaired `get_team_goal_contributions`: no `ps.xg` HTTP 500, no 1:N fan-out, no `key_passes * 0.12` proxy (`xa is None`), own-goal exclusion, `season_id` + `tournament` propagation.
5. Read-only (`mode=ro`) regression checks on witness clubs & referees in `liga1.db`.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app
from api.repositories import referee_repo, team_repo
from api.services.flashscore_service import get_team_flashscore_summary

requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


def _create_s2b_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE teams (team_id INTEGER PRIMARY KEY, name TEXT NOT NULL, short_name TEXT, country TEXT DEFAULT 'Peru', logo_url TEXT, primary_color TEXT, is_active INTEGER DEFAULT 1);
        CREATE TABLE referees (referee_id INTEGER PRIMARY KEY, name TEXT NOT NULL, slug TEXT, country TEXT DEFAULT 'Peru');
        CREATE TABLE players (player_id INTEGER PRIMARY KEY, team_id INTEGER, name TEXT NOT NULL, shirt_number INTEGER, position TEXT, position_group TEXT, date_of_birth TEXT);
        CREATE TABLE matches (match_id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL, match_date TEXT NOT NULL, round INTEGER, home_team_id INTEGER NOT NULL, away_team_id INTEGER NOT NULL, home_score INTEGER, away_score INTEGER, status TEXT NOT NULL, referee_id INTEGER);
        CREATE TABLE team_match_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, season_id INTEGER NOT NULL, tournament TEXT NOT NULL, match_date TEXT NOT NULL, round INTEGER DEFAULT 1,
            team_id INTEGER NOT NULL, opponent_team_id INTEGER NOT NULL, is_home INTEGER NOT NULL,
            goals_for INTEGER DEFAULT 0, goals_against INTEGER DEFAULT 0, result TEXT DEFAULT 'W', points INTEGER DEFAULT 3,
            shots_for INTEGER DEFAULT 0, shots_against INTEGER DEFAULT 0, shots_on_target_for INTEGER DEFAULT 0, shots_on_target_against INTEGER DEFAULT 0,
            shots_inside_box_for INTEGER DEFAULT 0, shots_inside_box_against INTEGER DEFAULT 0, shots_outside_box_for INTEGER DEFAULT 0, shots_outside_box_against INTEGER DEFAULT 0,
            xg_for REAL DEFAULT 0.0, xg_against REAL DEFAULT 0.0, npxg_for REAL DEFAULT 0.0, npxg_against REAL DEFAULT 0.0,
            shot_dist_sum_for REAL DEFAULT 0.0, shot_dist_count_for INTEGER DEFAULT 0,
            passes_total INTEGER DEFAULT 0, passes_completed INTEGER DEFAULT 0, opp_passes_total INTEGER DEFAULT 0, opp_passes_completed INTEGER DEFAULT 0,
            forward_passes INTEGER DEFAULT 0, progressive_passes INTEGER DEFAULT 0, final_third_passes_for INTEGER DEFAULT 0, final_third_passes_against INTEGER DEFAULT 0,
            passes_into_box INTEGER DEFAULT 0, crosses_completed INTEGER DEFAULT 0, progressive_carries INTEGER DEFAULT 0, successful_dribbles INTEGER DEFAULT 0,
            opp_passes_own_half INTEGER DEFAULT 0, defensive_actions_high INTEGER DEFAULT 0, high_recoveries INTEGER DEFAULT 0,
            tackles INTEGER DEFAULT 0, interceptions INTEGER DEFAULT 0, clearances INTEGER DEFAULT 0, defensive_actions INTEGER DEFAULT 0,
            xt_pass_pos REAL, xt_carry_pos REAL, xt_total_pos REAL, xt_total_net REAL, xt_against_pos REAL, xt_against_net REAL
        );
        CREATE TABLE match_period_stats (match_id INTEGER NOT NULL, team_id INTEGER NOT NULL, period TEXT NOT NULL, possession REAL, corner_kicks INTEGER, fouls INTEGER, yellow_cards INTEGER, red_cards INTEGER, goals INTEGER, PRIMARY KEY (match_id, team_id, period));
        CREATE TABLE match_goal_incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, team_id INTEGER NOT NULL, player_name TEXT, minute INTEGER NOT NULL, period TEXT, is_corner_origin INTEGER DEFAULT 0, incident_type TEXT DEFAULT 'regular');
        CREATE TABLE match_card_incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, team_id INTEGER NOT NULL, player_id INTEGER NOT NULL, player_name TEXT, minute INTEGER NOT NULL, card_type TEXT NOT NULL, rescinded INTEGER DEFAULT 0);
        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, flashscore_event_id TEXT NOT NULL, team_id INTEGER NOT NULL, flashscore_team_id TEXT NOT NULL, period TEXT NOT NULL,
            xg REAL, xgot REAL, shots_total REAL, shots_on_target REAL, corner_kicks REAL, possession REAL, passes_completed REAL, passes_final_third_completed REAL, touches_in_box REAL,
            crosses_total REAL, crosses_completed REAL, headed_goals REAL, big_chances REAL, big_chances_scored REAL, big_chances_missed REAL, fouls REAL,
            xgot_faced REAL, goals_conceded REAL, goals_prevented REAL
        );
        CREATE TABLE player_match_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, player_id INTEGER NOT NULL, team_id INTEGER NOT NULL,
            minutes_played INTEGER, was_substitute INTEGER DEFAULT 0, position TEXT, goals INTEGER DEFAULT 0, assists INTEGER DEFAULT 0, key_passes INTEGER DEFAULT 0,
            total_shots INTEGER DEFAULT 0, tackles INTEGER DEFAULT 0, interceptions INTEGER DEFAULT 0, fouls INTEGER, was_fouled INTEGER, saves INTEGER
        );
        CREATE TABLE player_season_stats (player_id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL, yellow_cards INTEGER, red_cards INTEGER);
        CREATE TABLE player_shots (shot_id INTEGER PRIMARY KEY, match_id INTEGER NOT NULL, player_id INTEGER, season_id INTEGER, is_home INTEGER NOT NULL, coord_x REAL, coord_y REAL, distance_m REAL, situation TEXT, shot_type TEXT, body_part TEXT);
        CREATE TABLE player_shots_xg (shot_id INTEGER PRIMARY KEY, calculated_xg REAL);
        CREATE TABLE player_passes (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, player_id INTEGER NOT NULL, x_start REAL, y_start REAL, x_end REAL, y_end REAL, is_successful INTEGER DEFAULT 1);
        CREATE TABLE player_ball_carries (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, player_id INTEGER NOT NULL, x_start REAL, y_start REAL, x_end REAL, y_end REAL);
        CREATE TABLE player_dribbles (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, player_id INTEGER NOT NULL, x REAL, y REAL, is_successful INTEGER DEFAULT 1);
        CREATE TABLE player_defensive_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, player_id INTEGER NOT NULL, x REAL, y REAL, action_type TEXT);

        INSERT INTO teams (team_id, name, short_name) VALUES (2311, 'Alianza Lima', 'Alianza');
        INSERT INTO teams (team_id, name, short_name) VALUES (2305, 'Universitario', 'U');
        INSERT INTO teams (team_id, name, short_name) VALUES (2308, 'FBC Melgar', 'Melgar');
        INSERT INTO teams (team_id, name, short_name) VALUES (2307, 'Alianza Atletico', 'AAT');
        """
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


# ---------------------------------------------------------------------------
# 1. Referees (TM-01, TM-03, TM-05, DB-10)
# ---------------------------------------------------------------------------


def test_referees_s2b_tm01_tm03_tm05_db10():
    db = _create_s2b_db()
    try:
        db.executemany(
            "INSERT INTO referees (referee_id, name, slug) VALUES (?, ?, ?)",
            [
                (1, "Arbitro Historico", "arb-hist"),
                (2, "Arbitro SinStats", "arb-sin-stats"),
            ],
        )
        # Match 101: 2026 Apertura with ALL + 1ST mps
        # Match 102: 2026 Clausura with ALL mps ONLY (no 1ST -> stats_1t_matches_count != stats_matches_count),
        #            partial NULL red_cards -> over_4_5_cards MUST be None; NULL scores preserved
        # Match 103: 2025-08-15 (legacy season, NO tmm row -> MUST classify as Clausura by month, NOT Apertura!)
        # Match 104: 2026 postponed -> MUST be excluded
        # Match 105: Ref 2, 2026 played with ZERO mps -> home_cards_pct MUST be None (no 46.8 prior)
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (101, 88529, "2026-03-10", 5, 2311, 2305, 2, 1, "played", 1),
                (102, 88529, "2026-08-20", 7, 2311, 2308, None, None, "played", 1),
                (103, 70962, "2025-08-15", 6, 2311, 2307, 1, 0, "played", 1),
                (104, 88529, "2026-04-12", 8, 2311, 2307, 0, 0, "postponed", 1),
                (105, 88529, "2026-04-18", 9, 2305, 2308, 1, 1, "played", 2),
            ],
        )
        db.executemany(
            "INSERT INTO match_period_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                # Match 101: 6Y 0R (1ST: 2Y 0R)
                (101, 2311, "ALL", 50.0, 5, 10, 3, 0, 2),
                (101, 2305, "ALL", 50.0, 4, 12, 3, 0, 1),
                (101, 2311, "1ST", 50.0, 2, 5, 1, 0, 1),
                (101, 2305, "1ST", 50.0, 2, 6, 1, 0, 0),
                # Match 102: yellows present (5) but red_cards NULL on both sides -> over_4_5_cards must be None!
                (102, 2311, "ALL", 50.0, 4, 9, 3, None, 0),
                (102, 2308, "ALL", 50.0, 4, 9, 2, None, 0),
            ],
        )
        db.commit()

        summaries = referee_repo.get_referees_summary(db, season_id=88529, min_matches=1)
        by_id = {r.referee_id: r for r in summaries}

        # Ref 1: 2 played matches (postponed 104 excluded), stats_matches_count=2, stats_1t_matches_count=1 (TM-01)
        r1 = by_id[1]
        assert r1.matches_count == 2
        assert r1.stats_matches_count == 2
        assert r1.stats_1t_matches_count == 1
        assert r1.over_1_5_cards_1t_count == 1
        assert r1.over_1_5_cards_1t_pct == pytest.approx(100.0, abs=1e-6)
        assert r1.home_cards_pct is not None

        # Ref 2: 1 played match with 0 mps -> home_cards_pct MUST be None (TM-05)
        r2 = by_id[2]
        assert r2.matches_count == 1
        assert r2.stats_matches_count == 0
        assert r2.stats_1t_matches_count == 0
        assert r2.home_cards_pct is None

        # Ref 1 matches in season 88529: M102 preserves None scores & None over_4_5_cards (TM-01, TM-05)
        m_season = {m.match_id: m for m in referee_repo.get_referee_matches(db, 1, season_id=88529)}
        assert set(m_season.keys()) == {101, 102}
        assert m_season[101].over_4_5_cards is True
        assert m_season[102].home_score is None
        assert m_season[102].away_score is None
        assert m_season[102].yellow_cards == 5
        assert m_season[102].red_cards is None
        assert m_season[102].over_4_5_cards is None

        # TM-03: Historical 2025-08-15 match in scope='all' classified as Clausura (NOT Apertura!)
        detail_cl_all = referee_repo.get_referee_detail(db, 1, limit=10, tournament="Clausura", scope="all")
        assert detail_cl_all is not None
        assert [m.match_id for m in detail_cl_all.recent_matches] == [102, 103]
        assert all(m.tournament == "Clausura" for m in detail_cl_all.recent_matches)

        detail_ap_all = referee_repo.get_referee_detail(db, 1, limit=10, tournament="Apertura", scope="all")
        assert detail_ap_all is not None
        assert [m.match_id for m in detail_ap_all.recent_matches] == [101]
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 2. Team Metrics & Shot Zones (TM-05, TM-06, ML-15, ML-22, DB-07)
# ---------------------------------------------------------------------------


def test_team_metrics_xt_null_played_status_and_per_match_aliases_tm06_ml15():
    db = _create_s2b_db()
    try:
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (201, 88529, "2026-07-18", 1, 2311, 2305, 2, 2, "played"),     # NULL xT tracking (like 16281112)
                (202, 88529, "2026-07-25", 2, 2311, 2308, 3, 0, "postponed"),  # Must be excluded!
                (203, 88529, "2026-08-01", 3, 2305, 2308, 1, 0, "played"),     # Valid xT tracking
            ],
        )
        db.executemany(
            """
            INSERT INTO team_match_metrics (
                match_id, season_id, tournament, match_date, round, team_id, opponent_team_id, is_home,
                goals_for, goals_against, result, points, progressive_passes, final_third_passes_for,
                xt_pass_pos, xt_carry_pos, xt_total_pos, xt_total_net, xt_against_pos, xt_against_net
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                # Team 2311: ONLY 1 played match with NULL xT + 1 postponed match with big xT (must be excluded!)
                (201, 88529, "Clausura", "2026-07-18", 1, 2311, 2305, 1, 2, 2, "D", 1, 44, 62, None, None, None, None, None, None),
                (202, 88529, "Clausura", "2026-07-25", 2, 2311, 2308, 1, 3, 0, "W", 3, 99, 99, 2.0, 1.0, 3.0, 2.5, 0.4, 0.2),
                # Team 2305: 1 NULL xT match + 1 valid xT match -> xt_matches_played=1, non-NULL sums/pg
                (201, 88529, "Clausura", "2026-07-18", 1, 2305, 2311, 0, 2, 2, "D", 1, 30, 50, None, None, None, None, None, None),
                (203, 88529, "Clausura", "2026-08-01", 3, 2305, 2308, 1, 1, 0, "W", 3, 50, 70, 0.8, 0.4, 1.2, 0.9, 0.5, 0.3),
            ],
        )
        db.commit()

        rows = {r["team_id"]: r for r in team_repo.get_team_metrics(db, tournament="Clausura")}

        # Team 2311: postponed M202 excluded -> 1 match, xt_matches_played == 0 -> ALL 6 accumulated xt_* MUST be None!
        t2311 = rows[2311]
        assert t2311["matches_played"] == 1
        assert t2311["xt_matches_played"] == 0
        for col in (
            "xt_pass_pos", "xt_carry_pos", "xt_total_pos", "xt_total_net",
            "xt_against_pos", "xt_against_net",
            "xt_pass_pos_pg", "xt_carry_pos_pg", "xt_total_pos_pg", "xt_total_net_pg", "xt_against_pos_pg",
        ):
            assert t2311[col] is None, f"Expected None for {col} when xt_matches_played == 0"
        assert t2311["progressive_passes_per_match"] == pytest.approx(44.0, abs=1e-6)
        assert t2311["final_third_passes_per_match"] == pytest.approx(62.0, abs=1e-6)
        assert t2311["progressive_passes_p90"] == t2311["progressive_passes_per_match"]
        assert t2311["final_third_passes_p90"] == t2311["final_third_passes_per_match"]

        # Team 2305: 2 played matches, 1 tracked xT match -> exact non-diluted xT
        t2305 = rows[2305]
        assert t2305["matches_played"] == 2
        assert t2305["xt_matches_played"] == 1
        assert t2305["xt_total_pos"] == pytest.approx(1.2, abs=1e-6)
        assert t2305["xt_total_pos_pg"] == pytest.approx(1.2, abs=1e-6)
        assert t2305["progressive_passes_per_match"] == pytest.approx(40.0, abs=1e-6)
    finally:
        db.close()


def test_shot_zones_played_filter_and_null_tactics_tm05_db07():
    db = _create_s2b_db()
    try:
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (301, 88529, "2026-04-10", 4, 2311, 2305, 1, 0, "postponed"),
                (302, 88529, "2026-04-15", 5, 2311, 2305, 2, 0, "cancelled"),
                (303, 88529, "2026-04-20", 6, 2311, 2305, 1, 0, "played"),
            ],
        )
        # Shots ONLY in postponed/cancelled matches for team 2305 (taken) and 1 played shot with NULL distance/coords for 2311
        db.executemany(
            "INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, 301, 10, 88529, 0, 10.0, 50.0, 10.5, "regular", "goal", "right-foot"),
                (2, 302, 10, 88529, 0, 12.0, 50.0, 12.6, "corner", "save", "head"),
                (3, 303, 20, 88529, 1, None, None, None, "regular", "miss", "right-foot"),
            ],
        )
        db.executemany("INSERT INTO player_shots_xg VALUES (?, ?)", [(1, 0.35), (2, 0.20), (3, 0.08)])
        db.commit()

        for client in _override_client(db):
            r = client.get("/api/teams/2305/shot-zones")
            assert r.status_code == 200
            data = r.json()
            # Postponed & cancelled shots excluded -> 0 shots taken -> None in ShotTacticsSummary (TM-05)
            assert data["total_shots_taken"] == 0
            tt = data["tactics_taken"]
            assert tt["total_shots"] == 0
            assert tt["avg_distance_m"] is None
            assert tt["pct_inside_box"] is None
            assert tt["pct_set_piece"] is None
            assert tt["pct_fast_break"] is None

            # Conceded has 1 played shot with NULL distance & coords -> avg_distance_m and pct_inside_box are None
            tc = data["tactics_conceded"]
            assert tc["total_shots"] == 1
            assert tc["avg_distance_m"] is None
            assert tc["pct_inside_box"] is None
            assert tc["pct_set_piece"] == pytest.approx(0.0, abs=1e-6)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 3. Flashscore Summary (ML-08, ML-16, DB-02)
# ---------------------------------------------------------------------------


def test_flashscore_summary_cross_sum_own_goals_corrupt_rows_and_tmm_tournament():
    db = _create_s2b_db()
    try:
        # M401: June date ('2026-06-05') explicitly tagged 'Apertura' in team_match_metrics (ML-16)
        #       Crosses: 1/3 (high denominator weight); 1 own goal conceded by 2311 (goals_conceded=2, og=1 -> eff_gc=1)
        # M402: Apertura ('2026-03-10'); Crosses: 10/20 -> exact SUM/SUM = 11/23 = 47.8%,
        #       whereas ratio of rounded averages would be round(5.5,1)/round(11.5,1) = 47.8%;
        #       use 1/2 and 9/25 -> SUM/SUM = 10/27 = 37.0%, AVG(comp)=5.0, AVG(tot)=13.5 -> 5.0/13.5 = 37.0%;
        #       use 3 matches: (1/3), (2/3), (10/40) -> SUM=13/46=28.3% vs round(AVG(comp)=4.3)/round(AVG(tot)=15.3)=28.1%!
        # M403: Apertura ('2026-04-10') valid match
        # M404: Apertura ('2026-04-20') CORRUPT all-zeros row (pre-S1A signature) in 2-1 match -> MUST be excluded!
        # M405: Apertura ('2026-04-25') CORRUPT post-S1A row (xg/xgot NULL, shots=0, poss=0, fouls=0) in 1-0 match -> MUST be excluded!
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (401, 88529, "2026-06-05", 17, 2311, 2305, 1, 2, "played"),
                (402, 88529, "2026-03-10", 5, 2311, 2308, 2, 0, "played"),
                (403, 88529, "2026-04-10", 9, 2311, 2307, 1, 1, "played"),
                (404, 88529, "2026-04-20", 11, 2311, 2307, 2, 1, "played"),
                (405, 88529, "2026-04-25", 12, 2311, 2308, 1, 0, "played"),
            ],
        )
        for mid, opp in [(401, 2305), (402, 2308), (403, 2307), (404, 2307), (405, 2308)]:
            db.execute(
                "INSERT INTO team_match_metrics (match_id, season_id, tournament, match_date, round, team_id, opponent_team_id, is_home) "
                "VALUES (?, 88529, 'Apertura', '2026-04-01', 1, 2311, ?, 1)",
                (mid, opp),
            )

        # Own goal in M401: beneficiary team_id = 2305 -> conceding team_id = 2311
        db.execute(
            "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, incident_type) "
            "VALUES (401, 2305, 'Defensa OG', 30, '1T', 'ownGoal')"
        )

        # Flashscore ALL rows
        fs_rows = [
            # M401 (valid): xgot_faced=1.50, gc=2 (1 OG -> eff_gc=1 -> gp=+0.50), crosses 1/3
            (401, "ev401", 2311, "fsA", "ALL", 1.20, 1.00, 12, 4, 5, 55.0, 350, 80, 20, 3, 1, 10, 1.50, 2, -0.50),
            (401, "ev401", 2305, "fsU", "ALL", 1.10, 1.50, 9, 3, 4, 45.0, 300, 60, 15, 10, 3, 12, 1.00, 1, 0.00),
            # M402 (valid): xgot_faced=0.50, gc=0 -> gp=+0.50, crosses 2/3
            (402, "ev402", 2311, "fsA", "ALL", 1.80, 1.60, 15, 6, 7, 60.0, 400, 90, 25, 3, 2, 12, 0.50, 0, 0.50),
            (402, "ev402", 2308, "fsM", "ALL", 0.60, 0.50, 6, 2, 3, 40.0, 260, 50, 10, 12, 4, 14, 1.60, 2, -0.40),
            # M403 (valid): xgot_faced=1.00, gc=1 -> gp=0.00, crosses 10/40
            (403, "ev403", 2311, "fsA", "ALL", 1.50, 1.20, 12, 5, 6, 50.0, 320, 70, 18, 40, 10, 14, 1.00, 1, 0.00),
            (403, "ev403", 2307, "fsT", "ALL", 0.90, 1.00, 8, 3, 4, 50.0, 310, 65, 14, 15, 5, 11, 1.20, 1, 0.20),
            # M404 (CORRUPT pre-S1A all zeros in 2-1 match) -> MUST be excluded!
            (404, "ev404", 2311, "fsA", "ALL", 0.0, 0.0, 0, 0, 0, 0.0, 0, 0, 0, 0, 0, 0, 0.0, 0, 0.0),
            (404, "ev404", 2307, "fsT", "ALL", 0.0, 0.0, 0, 0, 0, 0.0, 0, 0, 0, 0, 0, 0, 0.0, 0, 0.0),
            # M405 (CORRUPT post-S1A: xg/xgot/gk NULL, shots/poss/fouls/crosses=0 in 1-0 match) -> MUST be excluded!
            (405, "ev405", 2311, "fsA", "ALL", None, None, 0, 0, 0, 0.0, 0, 0, 0, 0, 0, 0, None, None, None),
            (405, "ev405", 2308, "fsM", "ALL", None, None, 0, 0, 0, 0.0, 0, 0, 0, 0, 0, 0, None, None, None),
        ]
        db.executemany(
            """
            INSERT INTO flashscore_match_team_stats (
                match_id, flashscore_event_id, team_id, flashscore_team_id, period,
                xg, xgot, shots_total, shots_on_target, corner_kicks, possession,
                passes_completed, passes_final_third_completed, touches_in_box,
                crosses_total, crosses_completed, fouls, xgot_faced, goals_conceded, goals_prevented
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fs_rows,
        )
        db.commit()

        # Query Apertura: M401 (June date, tmm='Apertura') INCLUDED; M404 & M405 (corrupt) EXCLUDED -> 3 matches!
        res = get_team_flashscore_summary(db, team_id=2311, tournament="Apertura")
        assert res is not None
        assert res["matches_analyzed"] == 3
        p_all = res["periods"]["ALL"]
        # Exact non-diluted averages over 3 valid matches (NOT 5!):
        assert p_all["avg_shots_total"] == pytest.approx(13.0, abs=1e-6)  # (12+15+12)/3
        assert p_all["avg_possession"] == pytest.approx(55.0, abs=1e-6)   # (55+60+50)/3
        # Exact SUM/SUM cross_accuracy_pct: (1+2+10)/(3+3+40) = 13/46 = 28.3% (NOT rounded-AVG 4.3/15.3 = 28.1%!)
        assert p_all["cross_accuracy_pct"] == pytest.approx(28.3, abs=1e-6)

        # Own-goal deduction in goals_prevented:
        # total_xgot_faced = 1.50 + 0.50 + 1.00 = 3.00; official gc = 2 + 0 + 1 = 3;
        # effective gc excluding 1 own goal in M401 = 1 + 0 + 1 = 2 -> goals_prevented = +1.00 (NOT 0.00!)
        gk = res["goalkeeper_efficiency"]
        assert gk["gk_matches_analyzed"] == 3
        assert gk["xgot_faced"] == pytest.approx(3.0, abs=1e-4)
        assert gk["goals_conceded"] == 3
        assert gk["goals_prevented"] == pytest.approx(1.0, abs=1e-4)
        assert gk["prevented_per_match"] == pytest.approx(round(1.0 / 3, 4), abs=1e-4)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 4. Period Metrics: mode='against' (CL-01, CL-05), NULL denoms (CL-07), corrupt FS (DB-02)
# ---------------------------------------------------------------------------


def test_period_metrics_mode_against_corners_discipline_and_null_denoms_cl01_cl05_cl07():
    db = _create_s2b_db()
    try:
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (501, 88529, "2026-08-10", 1, 2307, 2311, 1, 0, "played"),
                (502, 88529, "2026-08-17", 2, 2307, 2305, 0, 2, "played"),
            ],
        )
        # M501: AAT (2307) has 3 corners (<5), 2Y 0R (1T: 0, 2T: 2); Opp has 7 corners (>=5), 1Y 1R (1T: 2, 2T: 0)
        # M502: AAT (2307) has 6 corners (>=5), 1Y 0R (1T: 1, 2T: 0); Opp has 8 corners (>=5), 2Y 1R (1T: 2, 2T: 1)
        # So for AAT (2307):
        #   over_4_5_corners_for = 1/2 (50.0%)
        #   corners_conceded_over_4_5 = 2/2 (100.0%)  <-- MUST remain 2/2 in BOTH mode='for' AND mode='against'!
        #   own cards: 3Y 0R (avg 1.50, red_cards_total=0, red_cards_avg=0.0, cards_2h_pct = 2/3 = 66.7%)
        #   opp cards: 3Y 2R (red_cards_total=2, opp 2h pct = 1/5 = 20.0%)
        db.executemany(
            "INSERT INTO match_period_stats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (501, 2307, "ALL", 48, 3, 10, 2, 0, 1),
                (501, 2311, "ALL", 52, 7, 11, 1, 1, 0),
                (501, 2307, "1ST", 48, 1, 5, 0, 0, 1),
                (501, 2311, "1ST", 52, 4, 6, 1, 1, 0),
                (501, 2307, "2ND", 48, 2, 5, 2, 0, 0),
                (501, 2311, "2ND", 52, 3, 5, 0, 0, 0),
                (502, 2307, "ALL", 45, 6, 12, 1, 0, 0),
                (502, 2305, "ALL", 55, 8, 9, 2, 1, 2),
                (502, 2307, "1ST", 45, 3, 6, 1, 0, 0),
                (502, 2305, "1ST", 55, 4, 5, 1, 1, 1),
                (502, 2307, "2ND", 45, 3, 6, 0, 0, 0),
                (502, 2305, "2ND", 55, 4, 4, 1, 0, 1),
            ],
        )
        # Flashscore: M501 valid (fouls=14), M502 corrupt post-S1A (fouls=0, shots=0, poss=0) -> avg_fouls MUST be 14.0 (not 7.0!)
        db.executemany(
            """
            INSERT INTO flashscore_match_team_stats (
                match_id, flashscore_event_id, team_id, flashscore_team_id, period,
                xg, xgot, shots_total, possession, passes_completed, crosses_total, corner_kicks, fouls
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (501, "ev501", 2307, "fsT", "ALL", 1.1, 0.9, 10, 48.0, 300, 12, 3, 14.0),
                (501, "ev501", 2311, "fsA", "ALL", 1.4, 1.1, 13, 52.0, 340, 15, 7, 10.0),
                (502, "ev502", 2307, "fsT", "ALL", None, None, 0, 0.0, 0, 0, 0, 0.0),
                (502, "ev502", 2305, "fsU", "ALL", None, None, 0, 0.0, 0, 0, 0, 0.0),
            ],
        )
        db.commit()

        pm_for = team_repo.get_team_period_metrics(db, 2307, tournament="Clausura", mode="for")
        pm_ag = team_repo.get_team_period_metrics(db, 2307, tournament="Clausura", mode="against")

        # CL-05: No duplication of over_4_5_corners_for and corners_conceded_over_4_5 in mode='against'
        assert pm_for["over_4_5_corners_for_count"] == 1
        assert pm_for["corners_conceded_over_4_5_count"] == 2
        assert pm_ag["over_4_5_corners_for_count"] == 1
        assert pm_ag["corners_conceded_over_4_5_count"] == 2
        assert pm_ag["corners_conceded_over_4_5_pct"] == pytest.approx(100.0, abs=1e-6)

        # CL-01: discipline_stats stays coherent on club's own discipline in BOTH modes
        for pm in (pm_for, pm_ag):
            ds = pm["discipline_stats"]
            assert ds["cards_for_avg"] == pytest.approx(1.5, abs=1e-6)
            assert ds["cards_forced_avg"] == pytest.approx(2.5, abs=1e-6)
            assert ds["red_cards_total"] == 0
            assert ds["red_cards_avg"] == pytest.approx(0.0, abs=1e-6)
            assert ds["cards_2h_pct"] == pytest.approx(66.7, abs=1e-6)
            # DB-02: corrupt M502 fouls=0 excluded -> avg_fouls == 14.0 (not 7.0)
            assert ds["fouls_committed_avg"] == pytest.approx(14.0, abs=1e-6)

        # CL-07: Empty cohort returns None (not 0.0) on all zero-denominator percentages & /PJ rates
        pm_empty = team_repo.get_team_period_metrics(db, 2307, tournament="Apertura", mode="for")
        assert pm_empty["matches_count"] == 0
        assert pm_empty["over_4_5_corners_for_pct"] is None
        assert pm_empty["over_5_5_corners_for_pct"] is None
        assert pm_empty["corners_conceded_over_4_5_pct"] is None
        assert pm_empty["over_4_5_cards_pct"] is None
        assert pm_empty["clean_sheets_pct"] is None
        assert pm_empty["failed_to_score_pct"] is None
        assert pm_empty["conceded_early_0_20_pct"] is None
        assert pm_empty["time_splits"]["pct_goals_2t"] is None
        assert pm_empty["set_pieces"]["corner_goals_per_match"] is None
        assert pm_empty["set_pieces"]["corner_goals_pct"] is None
        assert pm_empty["set_pieces"]["set_piece_xg_per_match"] is None
        assert pm_empty["set_pieces"]["set_piece_goals_per_match"] is None
        assert pm_empty["set_pieces"]["set_piece_goals_conceded_per_match"] is None
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 5. Defensive Territory (CL-09, ML-15), Attack Zones (CL-06, ML-15) & Single-Match Season Isolation
# ---------------------------------------------------------------------------


def test_defensive_block_classification_attack_zones_geometry_and_single_match_season_isolation():
    db = _create_s2b_db()
    try:
        db.execute("INSERT INTO players VALUES (1, 2311, 'Central', 5, 'CB', 'Defender', '1997-01-01')")
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (601, 88529, "2026-08-10", 4, 2311, 2305, 1, 0, "played"),
                (602, 70962, "2025-08-10", 4, 2311, 2305, 2, 0, "played"),  # Legacy season
            ],
        )
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position) VALUES (601, 1, 2311, 90, 0, 'CB')")
        db.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position) VALUES (602, 1, 2311, 90, 0, 'CB')")

        # Defensive events in M601:
        # 2 deep recoveries (x=15, x=20) + 2 outfield engagements (x=40, x=44) + 1 high recovery at x=62 (>=60, <65)
        # avg_x = (15+20+40+44+62)/5 = 36.2 (<38 -> OLD bug classified Bloque Bajo!)
        # excl_deep = (40+44+62)/3 = 48.7 (>=46 -> Presión Alta / Bloque Alto!)
        # high_recoveries (x >= 60.0): 1 (OLD >65 gave 0!)
        db.executemany(
            "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type) VALUES (?, ?, ?, ?, ?)",
            [
                (601, 1, 15.0, 50.0, "recovery"),
                (601, 1, 20.0, 50.0, "recovery"),
                (601, 1, 40.0, 50.0, "won_tackle"),
                (601, 1, 44.0, 50.0, "interception"),
                (601, 1, 62.0, 50.0, "ball-recovery"),
            ],
        )

        # Attack zones passes in M601:
        # Pass A: 50 -> 66.0 (< 66.67 FINAL_THIRD_X -> NOT a final-third entry under FIFA 66.67%)
        # Pass B: 50 -> 70.0 (>= 66.67 -> 1 final-third entry)
        # Pass C: 75 -> 90, y=50 (into box from inside final third -> 1 box infiltration)
        db.executemany(
            "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (?, ?, ?, ?, ?, ?, 1)",
            [
                (601, 1, 50.0, 50.0, 66.0, 50.0),
                (601, 1, 50.0, 50.0, 70.0, 50.0),
                (601, 1, 75.0, 50.0, 90.0, 50.0),
            ],
        )
        db.commit()

        da = team_repo.get_team_defensive_actions(db, 2311, match_id=601)
        assert da is not None
        assert da["avg_x"] == pytest.approx(36.2, abs=0.1)
        assert da["block_height_excl_deep_recoveries_pct"] == pytest.approx(48.7, abs=0.1)
        assert da["block_classification"] == "Presión Alta / Bloque Alto"
        assert da["tactical_classification"] == "Presión Alta / Bloque Alto"
        assert da["summary"]["high_recoveries"] == 1

        az = team_repo.get_team_attack_zones(db, 2311, match_id=601)
        assert az is not None
        assert az["final_third_threshold_x"] == pytest.approx(66.67, abs=1e-4)
        assert az["box_entry_conversion_basis"] == "box_entries_per_final_third_entry"
        assert az["total_entries"] == 1  # Pass A (x_end=66.0 < 66.67) excluded!
        assert az["box_entries_total"] == 1
        assert az["box_entries_per_f3_entry_ratio"] == pytest.approx(1.0, abs=1e-3)

        # Single-match season isolation: legacy 70962 match 602 MUST return None on all tactical endpoints
        assert team_repo.get_team_defensive_actions(db, 2311, match_id=602) is None
        assert team_repo.get_team_pass_network(db, 2311, match_id=602) is None
        assert team_repo.get_team_shot_map(db, 2311, match_id=602) is None
        assert team_repo.get_team_attack_zones(db, 2311, match_id=602) is None
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 6. Most-Used XI /90 Floor & Repaired Goal Contributions (CL-10, ML-07, ML-08, DB-03)
# ---------------------------------------------------------------------------


def test_most_used_xi_p90_floor_and_goal_contributions_fixed_db03_ml07_ml08():
    db = _create_s2b_db()
    try:
        db.executemany(
            "INSERT INTO players VALUES (?, 2311, ?, ?, ?, ?, '1999-01-01')",
            [
                (1, "Arquero", 1, "GK", "Goalkeeper"),
                (9, "Delantero", 9, "ST", "Forward"),
                (4, "DefensaOG", 4, "CB", "Defender"),
            ],
        )
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            [
                (701, 88529, "2026-03-10", 2, 2311, 2305, 2, 1, "played"),     # Apertura
                (702, 88529, "2026-08-10", 2, 2311, 2308, 1, 0, "played"),     # Clausura
                (703, 70962, "2025-03-10", 2, 2311, 2305, 4, 0, "played"),     # Legacy season
            ],
        )
        # Delantero plays 30 mins in M701 (1 goal, 1 assist, 3 shots, 2 fouls, 5 key_passes)
        # Arquero plays 30 mins in M701 (3 saves)
        db.executemany(
            """
            INSERT INTO player_match_stats (
                match_id, player_id, team_id, minutes_played, was_substitute, position,
                goals, assists, key_passes, total_shots, fouls, saves
            ) VALUES (?, ?, 2311, ?, 0, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (701, 1, 30, "GK", 0, 0, 0, 0, 0, 3),
                (701, 9, 30, "ST", 1, 1, 5, 3, 2, 0),
                (701, 4, 90, "CB", 0, 0, 0, 0, 1, 0),
                # Clausura M702 for Delantero
                (702, 9, 90, "ST", 1, 0, 2, 2, 1, 0),
                # Legacy M703 for Delantero (must NOT leak!)
                (703, 9, 90, "ST", 3, 2, 6, 5, 0, 0),
            ],
        )
        # Multiple shots in M701 for Delantero (3 shots!) -> MUST NOT 3x fan-out goals/assists/minutes!
        # Plus 1 own goal shot by DefensaOG (team_id=2311, is_home=0 -> away team benefited) -> MUST be excluded!
        db.executemany(
            "INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (7001, 701, 9, 88529, 1, 10.0, 50.0, 10.5, "regular", "goal", "right-foot"),
                (7002, 701, 9, 88529, 1, 14.0, 48.0, 14.5, "assisted", "save", "right-foot"),
                (7003, 701, 9, 88529, 1, 18.0, 52.0, 19.0, "regular", "miss", "left-foot"),
                # Own goal by DefensaOG (team 2311 is home, shot has is_home=0)
                (7004, 701, 4, 88529, 0, 8.0, 50.0, 8.4, "regular", "goal", "head"),
                # Clausura shot
                (7005, 702, 9, 88529, 1, 9.0, 50.0, 9.5, "regular", "goal", "right-foot"),
                # Legacy shot
                (7006, 703, 9, 70962, 1, 9.0, 50.0, 9.5, "regular", "goal", "right-foot"),
            ],
        )
        db.executemany(
            "INSERT INTO player_shots_xg VALUES (?, ?)",
            [(7001, 0.35), (7002, 0.25), (7003, 0.10), (7004, 0.45), (7005, 0.40), (7006, 0.90)],
        )
        db.commit()

        # 1. Most-used XI in Apertura (M701): 30 min starters MUST use 90.0 floor (ML-07)
        xi = team_repo.get_team_most_used_xi(db, 2311, tournament="Apertura")
        p9 = next(p for p in xi["players"] if p["player_id"] == 9)
        p1 = next(p for p in xi["players"] if p["player_id"] == 1)
        assert p9["minutes_played"] == 30
        assert p9["shots_p90"] == pytest.approx(3.0, abs=0.01)  # 3 * 90 / max(30, 90) = 3.0 (NOT 9.0!)
        assert p9["fouls_p90"] == pytest.approx(2.0, abs=0.01)  # 2 * 90 / max(30, 90) = 2.0 (NOT 6.0!)
        assert p1["saves_p90"] == pytest.approx(3.0, abs=0.01)  # 3 * 90 / max(30, 90) = 3.0 (NOT 9.0!)

        # 2. Goal contributions via FastAPI endpoint (DB-03, ML-08): NO HTTP 500, NO 1:N fanout, NO xA proxy
        for client in _override_client(db):
            resp = client.get("/api/v1/teams/2311/goal-contributions?tournament=Apertura")
            assert resp.status_code == 200
            data = resp.json()
            assert data["tournament"] == "Apertura"
            # DefensaOG excluded (0 goals, 0 assists, own-goal xG excluded); Delantero has exact non-fanned-out totals
            assert len(data["contributors"]) == 1
            c9 = data["contributors"][0]
            assert c9["player_id"] == 9
            assert c9["minutes_played"] == 30       # NOT 90 (3x fanout)!
            assert c9["matches_played"] == 1
            assert c9["goals"] == 1                 # NOT 3!
            assert c9["assists"] == 1               # NOT 3!
            assert c9["actual_total"] == 2
            assert c9["xg"] == pytest.approx(0.70, abs=1e-6)  # 0.35 + 0.25 + 0.10
            assert c9["xa"] is None                 # No prohibited key_passes * 0.12 proxy!
            assert c9["expected_total"] is None
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 7. Live Read-Only Regression Checks on Witness Clubs & Referees (`liga1.db`)
# ---------------------------------------------------------------------------


@requires_db
def test_live_liga1_db_s2b_regression():
    """Read-only (`mode=ro`) regression verification on real 2026 Liga 1 witness cases."""
    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # 1. Alianza Atletico (2307): mode='against' corners no longer duplicated & discipline_stats coherent (CL-01, CL-05)
        pm_for = team_repo.get_team_period_metrics(conn, 2307, mode="for")
        pm_ag = team_repo.get_team_period_metrics(conn, 2307, mode="against")
        assert pm_for["over_4_5_corners_for_count"] == 15
        assert pm_for["corners_conceded_over_4_5_count"] == 20
        assert pm_ag["over_4_5_corners_for_count"] == 15
        assert pm_ag["corners_conceded_over_4_5_count"] == 20
        assert pm_ag["corners_conceded_over_4_5_pct"] == pytest.approx(58.8, abs=0.1)
        assert pm_ag["discipline_stats"]["cards_for_avg"] == pm_for["discipline_stats"]["cards_for_avg"]
        assert pm_ag["discipline_stats"]["red_cards_total"] == pm_for["discipline_stats"]["red_cards_total"] == 7
        assert pm_ag["discipline_stats"]["red_cards_avg"] == pm_for["discipline_stats"]["red_cards_avg"]
        assert pm_ag["discipline_stats"]["cards_2h_pct"] == pm_for["discipline_stats"]["cards_2h_pct"]

        # 2. Witness clubs with null-xT match (16281112) & corrupt Flashscore matches (16280843/45/1145/1147)
        metrics_by_id = {m["team_id"]: m for m in team_repo.get_team_metrics(conn)}
        assert metrics_by_id[492848]["matches_played"] == 34
        assert metrics_by_id[492848]["xt_matches_played"] == 33
        assert metrics_by_id[213609]["matches_played"] == 34
        assert metrics_by_id[213609]["xt_matches_played"] == 33
        assert metrics_by_id[2311]["progressive_passes_per_match"] == metrics_by_id[2311]["progressive_passes_p90"]
        assert metrics_by_id[2311]["final_third_passes_per_match"] == metrics_by_id[2311]["final_third_passes_p90"]

        # Flashscore corrupt rows excluded by data-driven predicate -> matches_analyzed matches valid matches
        assert get_team_flashscore_summary(conn, 335557)["matches_analyzed"] == 32  # ADT (excl 16280843, 16281147)
        assert get_team_flashscore_summary(conn, 87854)["matches_analyzed"] == 32   # UTC (excl 16280845, 16281145)
        assert get_team_flashscore_summary(conn, 2301)["matches_analyzed"] == 32    # Cienciano (excl 15445910 missing, 16280845 corrupt)
        assert get_team_flashscore_summary(conn, 492848)["matches_analyzed"] == 33  # CD Moquegua (excl 16281147)
        assert get_team_flashscore_summary(conn, 252254)["matches_analyzed"] == 33  # Los Chankas (excl 16280843)
        assert get_team_flashscore_summary(conn, 1082002)["matches_analyzed"] == 33 # FC Cajamarca (excl 16281145)

        # 3. Block classification aligned to excl_deep_recoveries (Alianza Lima 2311 & Universitario 2305 -> Bloque Medio)
        for tid in (2311, 2305):
            da = team_repo.get_team_defensive_actions(conn, tid)
            assert da is not None
            assert da["block_height_excl_deep_recoveries_pct"] >= 38.0
            assert da["block_classification"] == "Bloque Medio"

        # 4. Goal contributions repaired on live DB (no HTTP 500, no xA proxy, Apertura/Clausura filtering works)
        gc_all = team_repo.get_team_goal_contributions(conn, 2305, tournament="all", limit=5)
        gc_ap = team_repo.get_team_goal_contributions(conn, 2305, tournament="Apertura", limit=5)
        assert len(gc_all["contributors"]) == 5
        assert len(gc_ap["contributors"]) > 0
        assert all(c["xa"] is None and c["expected_total"] is None for c in gc_all["contributors"])
        assert all(c["xg"] >= 0.0 and c["minutes_played"] <= 34 * 90 for c in gc_all["contributors"])

        # 5. Contextual filters (tournament, altitude/sea_level, vs_elite) stay finite and coherent
        m_alt = team_repo.get_team_metrics(conn, tournament="Apertura", venue="home", context_filter="altitude")
        m_sea = team_repo.get_team_metrics(conn, tournament="Apertura", venue="home", context_filter="sea_level")
        assert len(m_alt) == 10
        assert len(m_sea) == 8

        # 6. Referees: stats_1t_matches_count populated and synced between summary and detail
        refs = referee_repo.get_referees_summary(conn, min_matches=3)
        assert len(refs) > 0
        sample = refs[0]
        assert sample.stats_1t_matches_count == sample.stats_matches_count
        detail = referee_repo.get_referee_detail(conn, sample.referee_id, limit=5)
        assert detail is not None
        assert detail.referee == sample
    finally:
        conn.close()
