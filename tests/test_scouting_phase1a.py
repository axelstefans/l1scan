"""Synthetic in-memory unit tests for Phase 1A (Player Scouting API integrity):
1. Strict NULL exclusion & ordering on GK rankings (`goals_conceded_p90`, `save_pct`, `clean_sheets_rate`).
2. Denominator / total-attempts filtering on `PERCENTAGE_STATS` (eliminating survivorship bias).
3. Minimum sample thresholds for GK rates (`shots_faced >= 15`, `xgot_minutes >= 450/225`, `appearances >= 5/3`).
4. NULL preservation in `gk_repo._fetch_all_gks_season(..., tournament='all')` and exact 18-yard boundary (`15.714`).
5. NULL-safe intersection RMSE and minimum shared metrics (`9/15` outfield, `6/10` GK) in `similarity_repo`.
6. Backwards-compatible `source` field + `X-Heatmap-Source` header + CORS `expose_headers` on `/players/{id}/heatmap`.

No dependency on `liga1.db`.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from api.core.database import get_db
from api.main import app
from api.repositories import gk_repo, ranking_repo, similarity_repo


def _create_phase1a_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    outfield_pct_cols = ", ".join(f"{m} REAL" for m in similarity_repo.SIMILARITY_METRICS)
    gk_only_pct_cols = ", ".join(
        f"{m} REAL"
        for m in similarity_repo.GK_SIMILARITY_METRICS
        if m not in similarity_repo.SIMILARITY_METRICS
    )
    all_pct_ddl = f"{outfield_pct_cols}, {gk_only_pct_cols}"

    conn.executescript(
        f"""
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT,
            short_name TEXT,
            logo_url TEXT,
            primary_color TEXT
        );
        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            name TEXT,
            team_id INTEGER,
            position TEXT,
            position_group TEXT,
            shirt_number INTEGER,
            date_of_birth TEXT,
            nationality TEXT,
            height INTEGER,
            preferred_foot TEXT
        );
        CREATE TABLE player_role_groups (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            classified_minutes INTEGER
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
            was_substitute INTEGER,
            total_passes INTEGER,
            ground_duels_won INTEGER,
            ground_duels_lost INTEGER,
            aerial_duels_won INTEGER,
            aerial_duels_lost INTEGER,
            total_dribbles INTEGER,
            total_duels_won INTEGER,
            total_duels_lost INTEGER,
            total_crosses INTEGER,
            total_long_balls INTEGER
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
            accurate_passes INTEGER,
            accurate_passes_percentage REAL,
            ground_duels_won INTEGER,
            ground_duels_won_percentage REAL,
            aerial_duels_won INTEGER,
            aerial_duels_won_percentage REAL,
            successful_dribbles INTEGER,
            successful_dribbles_percentage REAL,
            total_duels_won INTEGER,
            total_duels_won_percentage REAL,
            accurate_crosses INTEGER,
            accurate_crosses_percentage REAL,
            accurate_long_balls INTEGER,
            accurate_long_balls_percentage REAL,
            total_shots INTEGER,
            goal_conversion_percentage REAL,
            error_lead_to_shot INTEGER,
            error_lead_to_goal INTEGER
        );
        CREATE TABLE player_tournament_stats (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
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
            accurate_passes INTEGER,
            accurate_passes_percentage REAL,
            ground_duels_won INTEGER,
            ground_duels_won_percentage REAL,
            aerial_duels_won INTEGER,
            aerial_duels_won_percentage REAL,
            successful_dribbles INTEGER,
            successful_dribbles_percentage REAL,
            total_duels_won INTEGER,
            total_duels_won_percentage REAL,
            accurate_crosses INTEGER,
            accurate_crosses_percentage REAL,
            accurate_long_balls INTEGER,
            accurate_long_balls_percentage REAL,
            total_shots INTEGER,
            goal_conversion_percentage REAL,
            error_lead_to_shot INTEGER,
            error_lead_to_goal INTEGER
        );
        CREATE TABLE player_season_xt (
            player_id INTEGER,
            season_id INTEGER,
            xt_total_pos_p90 REAL,
            xt_pass_pos_p90 REAL,
            xt_carry_pos_p90 REAL,
            xt_total_net_p90 REAL
        );
        CREATE TABLE player_tournament_xt (
            player_id INTEGER,
            season_id INTEGER,
            tournament TEXT,
            xt_total_pos_p90 REAL,
            xt_pass_pos_p90 REAL,
            xt_carry_pos_p90 REAL,
            xt_total_net_p90 REAL
        );
        CREATE TABLE player_season_percentiles (
            player_id INTEGER PRIMARY KEY,
            {all_pct_ddl}
        );
        CREATE TABLE player_season_role_percentiles (
            player_id INTEGER PRIMARY KEY,
            role_group TEXT,
            cohort_size INTEGER,
            {all_pct_ddl}
        );
        CREATE TABLE player_shots (
            shot_id INTEGER PRIMARY KEY,
            player_id INTEGER,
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
        CREATE TABLE player_passes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_successful INTEGER
        );
        CREATE TABLE player_ball_carries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x_start REAL,
            y_start REAL
        );
        CREATE TABLE player_defensive_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x REAL,
            y REAL,
            action_type TEXT
        );
        CREATE TABLE player_dribbles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x REAL,
            y REAL,
            is_successful INTEGER
        );
        CREATE TABLE player_heatmaps (
            player_id INTEGER,
            season_id INTEGER,
            heatmap_json TEXT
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
        CREATE TABLE player_market_values (
            player_id INTEGER,
            market_value_eur INTEGER,
            market_value_str TEXT,
            scraped_at TEXT
        );
        INSERT INTO teams VALUES (1, 'Club Alfa', 'ALF', NULL, '#111111');
        INSERT INTO teams VALUES (2, 'Club Beta', 'BET', NULL, '#222222');
        INSERT INTO matches VALUES (1001, 88529, '2026-03-01', 1, 2, 1, 1, 'played');
        INSERT INTO matches VALUES (1002, 88529, '2026-08-01', 1, 2, 2, 0, 'played');
        INSERT INTO team_match_metrics VALUES (1001, 88529, 'Apertura', 1);
        INSERT INTO team_match_metrics VALUES (1002, 88529, 'Clausura', 1);
        """
    )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# 1. Ranking NULL exclusion & GK rate sample thresholds
# ---------------------------------------------------------------------------


def test_gk_rankings_exclude_nulls_and_enforce_min_sample_thresholds():
    conn = _create_phase1a_db()
    try:
        # 5 GKs in season stats:
        # 1: Solid GK (900m, 10 apps, 30 saves, 10 gc -> save_pct=75.0, gc_p90=1.00, cs_rate=40.0)
        # 2: Better GK (900m, 10 apps, 18 saves, 2 gc -> save_pct=90.0, gc_p90=0.20, cs_rate=80.0)
        # 3: NULL goals_conceded_* (900m, 10 apps, 25 saves, gc=NULL -> MUST NOT get 0.00 gc_p90 or 100% save_pct!)
        # 4: Low shots_faced (< 15: 10 saves + 2 gc = 12 shots faced) & low appearances (4 < 5)
        # 5: NULL clean_sheets (900m, 10 apps, cs=NULL -> MUST NOT get 0.0% cs_rate)
        gks = [
            (1, "GK Solid"),
            (2, "GK Elite"),
            (3, "GK NullGC"),
            (4, "GK SmallSample"),
            (5, "GK NullCS"),
        ]
        for pid, name in gks:
            conn.execute(
                "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (?, ?, 1, 'G', 'Goalkeeper')",
                (pid, name),
            )

        conn.executemany(
            """
            INSERT INTO player_season_stats (
                player_id, team_id, appearances, started, minutes_played,
                saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box
            ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, 10, 10, 900, 30, 4, 8, 2),
                (2, 10, 10, 900, 18, 8, 2, 0),
                (3, 10, 10, 900, 25, 5, None, None),
                (4, 4, 4, 450, 10, 4, 1, 1),  # 12 shots faced (<15), 4 apps (<5)
                (5, 10, 10, 900, 20, None, 5, 5),
            ],
        )

        # Single-tournament Apertura check: save_pct scales proportionally to >= 8 shots faced (ML-20)
        conn.executemany(
            """
            INSERT INTO player_tournament_stats (
                player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box
            ) VALUES (?, 88529, 'Apertura', 1, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, 5, 5, 450, 14, 2, 2, 0),  # 16 shots faced (>=8), 5 apps (>=3) -> INCLUDED (87.5%)
                (4, 2, 2, 225, 12, 2, 1, 0),  # 13 shots faced (>=8), 2 apps (<3) -> INCLUDED in save_pct (92.3%), EXCLUDED in cs_rate
                (5, 3, 3, 270, 6, None, 1, 0),  # 7 shots faced (<8), NULL cs -> EXCLUDED in both
                (3, 5, 5, 450, 15, None, None, None),  # NULLs -> EXCLUDED
            ],
        )
        conn.commit()

        # goals_conceded_p90: ASC order, GK 3 (NULL) MUST be excluded (not ranked #1 at 0.00!)
        rk_gc = ranking_repo.get_player_rankings(conn, stat="goals_conceded_p90", position_group="Goalkeeper", limit=20)
        gc_ids = [r["player_id"] for r in rk_gc]
        assert 3 not in gc_ids
        assert gc_ids[0] == 2  # 0.20 < 0.40 < 1.00
        assert [r["value"] for r in rk_gc] == sorted(r["value"] for r in rk_gc)

        # save_pct: GK 3 (NULL gc -> formerly 100%) and GK 4 (12 < 15 shots faced) MUST be excluded
        rk_sv = ranking_repo.get_player_rankings(conn, stat="save_pct", position_group="Goalkeeper", limit=20)
        sv_ids = [r["player_id"] for r in rk_sv]
        assert sv_ids == [2, 1, 5]

        # save_pct in Apertura: requires >= 8 shots faced (GK 4 at 13 qualifies, GK 5 at 7 excluded)
        rk_sv_ap = ranking_repo.get_player_rankings(
            conn, stat="save_pct", position_group="Goalkeeper", tournament="Apertura", limit=20
        )
        assert [r["player_id"] for r in rk_sv_ap] == [4, 1]

        # clean_sheets_rate: GK 5 (NULL cs) and GK 4 (4 apps < 5) MUST be excluded; 80% > 50% > 40%
        rk_cs = ranking_repo.get_player_rankings(conn, stat="clean_sheets_rate", position_group="Goalkeeper", limit=20)
        assert [r["player_id"] for r in rk_cs] == [2, 3, 1]

        # clean_sheets_rate in Apertura: requires >= 3 apps (225 / 90 -> ceil = 3)
        rk_cs_ap = ranking_repo.get_player_rankings(
            conn, stat="clean_sheets_rate", position_group="Goalkeeper", tournament="Apertura", limit=20
        )
        assert [r["player_id"] for r in rk_cs_ap] == [1]
    finally:
        conn.close()


def test_gk_xgot_rankings_enforce_xgot_minutes_threshold_annual_and_tournament():
    conn = _create_phase1a_db()
    try:
        # Create 6 matches: 3 Apertura (270m), 3 Clausura (270m) -> 540m total
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM team_match_metrics")
        for idx, (mid, tourn) in enumerate(
            [
                (2001, "Apertura"),
                (2002, "Apertura"),
                (2003, "Apertura"),
                (2004, "Clausura"),
                (2005, "Clausura"),
                (2006, "Clausura"),
            ],
            start=1,
        ):
            conn.execute(
                "INSERT INTO matches VALUES (?, 88529, ?, 1, 2, 1, 0, 'played')",
                (mid, f"2026-0{idx}-01"),
            )
            conn.execute("INSERT INTO team_match_metrics VALUES (?, 88529, ?, 1)", (mid, tourn))

        # GK 1: 540m overall AND 540m xGOT coverage (270 Ap + 270 Cl) -> qualifies in all, Ap, Cl
        # GK 2: 540m overall, but ONLY 180m xGOT coverage (90 Ap + 90 Cl) -> MUST be excluded under default 450/225
        for pid, name, tid in ((1, "GK FullXgot", 1), (2, "GK LowXgot", 2)):
            conn.execute(
                "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (?, ?, ?, 'G', 'Goalkeeper')",
                (pid, name, tid),
            )
            conn.execute(
                "INSERT INTO player_season_stats (player_id, team_id, appearances, minutes_played) VALUES (?, ?, 6, 540)",
                (pid, tid),
            )
            for tourn in ("Apertura", "Clausura"):
                conn.execute(
                    "INSERT INTO player_tournament_stats (player_id, season_id, tournament, team_id, appearances, minutes_played) VALUES (?, 88529, ?, ?, 3, 270)",
                    (pid, tourn, tid),
                )

        for mid in (2001, 2002, 2003, 2004, 2005, 2006):
            conn.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute) VALUES (?, 1, 1, 90, 0)", (mid,))
            conn.execute("INSERT INTO flashscore_match_team_stats (match_id, team_id, period, xgot_faced, goals_prevented, shots_total, saves) VALUES (?, 1, 'ALL', 1.2, 1.2, 8, 4)", (mid,))
            conn.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute) VALUES (?, 2, 2, 90, 0)", (mid,))

        # GK 2 only has Flashscore rows in 2 matches (90m Ap + 90m Cl = 180m total)
        for mid in (2001, 2004):
            conn.execute("INSERT INTO flashscore_match_team_stats (match_id, team_id, period, xgot_faced, goals_prevented, shots_total, saves) VALUES (?, 2, 'ALL', 3.0, 2.0, 10, 6)", (mid,))
        conn.commit()

        rk_all = ranking_repo.get_player_rankings(conn, stat="goals_prevented_p90", position_group="Goalkeeper")
        assert [r["player_id"] for r in rk_all] == [1]

        rk_ap = ranking_repo.get_player_rankings(
            conn, stat="goals_prevented_p90", position_group="Goalkeeper", tournament="Apertura"
        )
        assert [r["player_id"] for r in rk_ap] == [1]

        rk_xgot_all = ranking_repo.get_player_rankings(conn, stat="xgot_faced_p90", position_group="Goalkeeper")
        assert [r["player_id"] for r in rk_xgot_all] == [1]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. PERCENTAGE_STATS denominator filtering (zero survivorship bias)
# ---------------------------------------------------------------------------


def test_percentage_stats_filter_by_total_attempts_eliminating_survivorship_bias():
    conn = _create_phase1a_db()
    try:
        # 4 midfielders (>= 450m):
        # 10: 0/25 crosses (0.0% accuracy, 25 total attempts) -> MUST QUALIFY (no survivorship bias!)
        # 11: 10/12 crosses (83.3% accuracy, 12 total attempts < 25) -> MUST BE EXCLUDED
        # 12: 0/0 crosses (0.0% stored, 0 attempts) -> MUST BE EXCLUDED
        # 13: 8/30 crosses (26.7% accuracy, 30 attempts) -> MUST QUALIFY
        for pid, name, acc_c, pct_c, tot_c, acc_d, pct_d, tot_d in [
            (10, "HighVol ZeroPct", 0, 0.0, 25, 10, 50.0, 20),
            (11, "LowVol HighPct", 10, 83.3, 12, 10, 100.0, 10),  # 10/10 dribbles < 20 attempts -> excluded!
            (12, "ZeroAttempts", 0, 0.0, 0, 0, 0.0, 0),
            (13, "NormalCross", 8, 26.7, 30, 5, 20.0, 25),
        ]:
            conn.execute(
                "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (?, ?, 1, 'CM', 'Midfielder')",
                (pid, name),
            )
            conn.execute(
                """
                INSERT INTO player_season_stats (
                    player_id, team_id, appearances, minutes_played,
                    accurate_crosses, accurate_crosses_percentage,
                    successful_dribbles, successful_dribbles_percentage
                ) VALUES (?, 1, 10, 900, ?, ?, ?, ?)
                """,
                (pid, acc_c, pct_c, acc_d, pct_d),
            )
            conn.execute(
                """
                INSERT INTO player_match_stats (
                    match_id, player_id, team_id, minutes_played, was_substitute,
                    total_crosses, total_dribbles
                ) VALUES (1001, ?, 1, 90, 0, ?, ?)
                """,
                (pid, tot_c, tot_d),
            )
            # Tournament stats (Apertura): proportional thresholds crosses>=13, dribbles>=10
            conn.execute(
                """
                INSERT INTO player_tournament_stats (
                    player_id, season_id, tournament, team_id, appearances, minutes_played,
                    accurate_crosses, accurate_crosses_percentage,
                    successful_dribbles, successful_dribbles_percentage
                ) VALUES (?, 88529, 'Apertura', 1, 5, 450, ?, ?, ?, ?)
                """,
                (pid, acc_c, pct_c, acc_d, pct_d),
            )
        conn.commit()

        # Full season crosses (min_attempts = 25): 13 (26.7%) and 10 (0.0%) qualify; 11 (12 attempts) & 12 (0) excluded
        rk_cross = ranking_repo.get_player_rankings(conn, stat="accurate_crosses_percentage", limit=20)
        assert [(r["player_id"], r["value"]) for r in rk_cross] == [(13, 26.7), (10, 0.0)]

        # Full season dribbles (min_attempts = 20): 10 (50%, 20 att) & 13 (20%, 25 att) qualify; 11 (100%, 10 att) excluded!
        rk_drib = ranking_repo.get_player_rankings(conn, stat="successful_dribbles_percentage", limit=20)
        assert [(r["player_id"], r["value"]) for r in rk_drib] == [(10, 50.0), (13, 20.0)]

        # Apertura dribbles (tournament_min_attempts = 10): 11 (10 att) now qualifies alongside 10 and 13; 12 (0 att) stays excluded
        rk_drib_ap = ranking_repo.get_player_rankings(
            conn, stat="successful_dribbles_percentage", tournament="Apertura", limit=20
        )
        assert [r["player_id"] for r in rk_drib_ap] == [11, 10, 13]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. gk_repo NULL preservation (tournament='all') & 18-yard boundary 15.714
# ---------------------------------------------------------------------------


def test_gk_repo_preserves_nulls_in_season_fetch_and_exact_15_714_boundary():
    conn = _create_phase1a_db()
    try:
        conn.execute(
            "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (50, 'GK NullFields', 1, 'G', 'Goalkeeper')"
        )
        conn.execute(
            """
            INSERT INTO player_season_stats (
                player_id, team_id, appearances, started, minutes_played,
                saves, clean_sheets, saved_shots_inside_box, saved_shots_outside_box,
                goals_conceded_inside_box, goals_conceded_outside_box,
                high_claims, runs_out, successful_runs_out, punches,
                accurate_passes_percentage, accurate_long_balls_percentage,
                error_lead_to_shot, error_lead_to_goal
            ) VALUES (50, 1, 10, NULL, 900, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)
            """
        )
        # Seed defensive actions right around the 15.714 depth boundary and 21.1/78.9 lateral boundaries
        conn.executemany(
            "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type) VALUES (1001, 50, ?, ?, 'clearance')",
            [
                (15.70, 50.0),   # inside 18yd (<= 15.714) -> in_box_control
                (15.714, 50.0),  # exact boundary (<= 15.714) -> in_box_control
                (15.72, 50.0),   # outside 18yd (> 15.714) -> outside_box_sweeper
                (15.80, 54.6),   # formerly misclassified as inside (<= 16.5), now outside_box_sweeper
                (10.0, 21.1),    # inside lateral boundary (>= 21.1) -> in_box_control
                (10.0, 21.0),    # outside lateral boundary (< 21.1) -> outside_box_sweeper
            ],
        )
        conn.commit()

        assert gk_repo.EIGHTEEN_YARD_MAX_X == pytest.approx(15.714, abs=1e-6)
        assert gk_repo.EIGHTEEN_YARD_MIN_Y == 21.1
        assert gk_repo.EIGHTEEN_YARD_MAX_Y == 78.9

        gks = gk_repo._fetch_all_gks_season(conn, season_id=88529, tournament="all")
        row = gks[50]
        for col in (
            "started",
            "saves",
            "clean_sheets",
            "saved_shots_inside_box",
            "saved_shots_outside_box",
            "goals_conceded_inside_box",
            "goals_conceded_outside_box",
            "high_claims",
            "runs_out",
            "successful_runs_out",
            "punches",
            "accurate_passes_percentage",
            "accurate_long_balls_percentage",
            "error_lead_to_shot",
            "error_lead_to_goal",
            "xt_pass_pos_p90",
        ):
            assert row[col] is None, f"Expected NULL preserved for {col}, got {row[col]!r}"

        # Profile must build cleanly with None metrics (not coerced to 0.0) and exact sweeper counts
        prof = gk_repo.get_goalkeeper_profile(conn, 50, season_id=88529, tournament="all")
        assert prof is not None
        assert prof["pillars"]["shot_stopping"]["save_pct"] is None
        assert prof["pillars"]["shot_stopping"]["goals_conceded_p90"] is None
        assert prof["pillars"]["distribution"]["pass_accuracy_pct"] is None
        assert prof["pillars"]["distribution"]["xt_pass_p90"] is None

        sw = prof["sweeper_actions"]["summary"]
        assert sw["in_box_control"] == 3
        assert sw["outside_box_sweeper"] == 3
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. similarity_repo NULL-safe intersection RMSE & min shared metrics
# ---------------------------------------------------------------------------


def test_similarity_ignores_nulls_and_enforces_min_shared_metrics():
    conn = _create_phase1a_db()
    try:
        out_m = similarity_repo.SIMILARITY_METRICS
        assert similarity_repo.MIN_SHARED_OUTFIELD_METRICS == 9
        assert similarity_repo.MIN_SHARED_GK_METRICS == 6

        def _seed_outfield(pid: int, name: str, vals: Dict[str, Optional[float]]) -> None:
            conn.execute(
                "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (?, ?, 1, 'CM', 'Midfielder')",
                (pid, name),
            )
            conn.execute(
                "INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 1, 900)",
                (pid,),
            )
            cols = ", ".join(["player_id"] + list(vals.keys()))
            qs = ", ".join(["?"] * (len(vals) + 1))
            conn.execute(f"INSERT INTO player_season_percentiles ({cols}) VALUES ({qs})", [pid] + list(vals.values()))

        # Target (1): 10 non-null metrics (first 10 = 80.0), last 5 = NULL
        target_vals = {m: (80.0 if i < 10 else None) for i, m in enumerate(out_m)}
        # Cand 2: Identical on first 9 metrics (80.0), 10th is NULL, last 5 are 10.0 -> 9 shared (exact min), diff=0 -> 100.0%!
        # (With old NULL->0 coercion, RMSE would have been distorted by both target & cand NULLs!)
        cand2_vals = {m: (80.0 if i < 9 else (None if i == 9 else 10.0)) for i, m in enumerate(out_m)}
        # Cand 3: Only 8 shared non-null metrics with target (< 9 minimum) -> MUST be discarded!
        cand3_vals = {m: (80.0 if i < 8 else None) for i, m in enumerate(out_m)}
        # Cand 4: 9 shared metrics, first 8 = 80.0, 9th = 0.0 (REAL 0.0, NOT NULL!) -> RMSE = sqrt(6400 / 9) = 26.667 -> 73.3%
        cand4_vals = {m: (80.0 if i < 8 else (0.0 if i == 8 else None)) for i, m in enumerate(out_m)}

        _seed_outfield(1, "Mid Target", target_vals)
        _seed_outfield(2, "Mid 9 Shared Exact", cand2_vals)
        _seed_outfield(3, "Mid 8 Shared TooFew", cand3_vals)
        _seed_outfield(4, "Mid RealZero", cand4_vals)

        # GK check: min 6 of 10 shared
        gk_m = similarity_repo.GK_SIMILARITY_METRICS
        for pid, name, vals in [
            (101, "GK Target", {m: (75.0 if i < 7 else None) for i, m in enumerate(gk_m)}),
            (102, "GK 6 Shared", {m: (75.0 if i < 6 else None) for i, m in enumerate(gk_m)}),
            (103, "GK 5 Shared TooFew", {m: (75.0 if i < 5 else None) for i, m in enumerate(gk_m)}),
        ]:
            conn.execute(
                "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (?, ?, 1, 'G', 'Goalkeeper')",
                (pid, name),
            )
            conn.execute(
                "INSERT INTO player_season_stats (player_id, team_id, minutes_played) VALUES (?, 1, 900)",
                (pid,),
            )
            cols = ", ".join(["player_id"] + list(vals.keys()))
            qs = ", ".join(["?"] * (len(vals) + 1))
            conn.execute(f"INSERT INTO player_season_percentiles ({cols}) VALUES ({qs})", [pid] + list(vals.values()))

        conn.commit()

        res_out = similarity_repo.get_similar_players(conn, 1, limit=10, min_minutes=450, same_role=False, percentile_basis="group")
        assert [(r["player_id"], r["similarity_pct"]) for r in res_out] == [(2, 100.0), (4, 73.3)]

        res_gk = similarity_repo.get_similar_players(conn, 101, limit=10, min_minutes=450, same_role=False, percentile_basis="group")
        assert [(r["player_id"], r["similarity_pct"]) for r in res_gk] == [(102, 100.0)]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Heatmap Option B (`source` per point + `X-Heatmap-Source` header + CORS)
# ---------------------------------------------------------------------------


def test_heatmap_endpoint_source_field_header_and_cors_expose():
    conn = _create_phase1a_db()
    conn.execute(
        "INSERT INTO players (player_id, name, team_id, position, position_group) VALUES (77, 'Player Heat', 1, 'CM', 'Midfielder')"
    )
    conn.execute(
        "INSERT INTO player_heatmaps (player_id, season_id, heatmap_json) VALUES (77, 88529, ?)",
        (json.dumps([{"x": 45, "y": 60, "count": 4}]),),
    )
    conn.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (1001, 77, 50.0, 50.0, 65.0, 55.0, 1)"
    )
    conn.commit()

    def _override_db():
        yield conn

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)

        # Full season ('all') -> sofascore_heatmap + CORS expose header
        r_all = client.get("/api/players/77/heatmap?tournament=all", headers={"Origin": "http://localhost:5173"})
        assert r_all.status_code == 200
        assert r_all.headers.get("X-Heatmap-Source") == "sofascore_heatmap"
        assert "X-Heatmap-Source" in (r_all.headers.get("access-control-expose-headers") or "")
        assert r_all.json() == [{"x": 45, "y": 60, "count": 4, "source": "sofascore_heatmap"}]

        # Apertura -> event_aggregate
        r_ap = client.get("/api/players/77/heatmap?tournament=Apertura")
        assert r_ap.status_code == 200
        assert r_ap.headers.get("X-Heatmap-Source") == "event_aggregate"
        assert r_ap.json() == [{"x": 50, "y": 50, "count": 1, "source": "event_aggregate"}]

        # Clausura (0 events -> empty list, header STILL conveys provenance!)
        r_cl = client.get("/api/players/77/heatmap?tournament=Clausura")
        assert r_cl.status_code == 200
        assert r_cl.headers.get("X-Heatmap-Source") == "event_aggregate"
        assert r_cl.json() == []
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()
