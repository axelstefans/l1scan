"""
S2C offline unit tests & read-only liga1.db regression suite for Match Report
(Sheets 01–03, per-match Flashscore stats, incidents & referee context).

Covers:
- MR-01: 90+k xG Flow monotonic effective_minute & '1ST' period support in _split_base_minute_and_added_time.
- MR-02 / DB-14: 'Goles Esperados (xG - L1Scan)' (source='derived', key='xg_sofascore'),
  Panel 01 shots alignment with Sheet 01 & Shot Typology, match-level symmetric provider fallbacks,
  external-origin passes_into_box, Sheet 02 Field Tilt 'and' guard & m05 then_box parity with KPI 4.
- MR-03 (API): preserve NULL total_shots, subbed_in_extra_minute & 'Otros' row in backend clipboard.
- MR-05: JOIN player_match_stats (no orphan pass attribution to away_id), NULL forward_pct/completed_pct
  when total_passes == 0, empty module_06_entry_origin_lane when spatial tracking is absent,
  and data-driven spatial NULL preservation in Sheet 03.
- MR-07 (API): remove COALESCE(fouls/was_fouled, 0) preserving NULLs.
- MR-09 / ML-16: dynamic season label & unified tournament resolution across Sheets 01–03.
- ML-02 / ML-04 / DB-18: exclude own-goal shots from offensive xG/shot_goals/m06/typology/xg_map
  and normalize LOWER(COALESCE(situation, '')) for penalties & NULL situations.
- DB-02: data-driven exclusion of corrupt all-zeros Flashscore rows across /flashscore-stats, Sheet 01 & Sheet 03.
- DB-08: post-match cards (minute < 0 -> minute_display='Final', is_post_match=True, sorted last)
  and chronological effective_minute ordering for cards & substitutions.
- DB-10: single read of player_passes & player_ball_carries in _build_sheet_02_buildup.
"""

import os
import sys
import sqlite3
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.routers.matches import (
    _split_base_minute_and_added_time,
    _build_sheet_01_chances,
    _build_sheet_02_buildup,
)
from api.routers.matches_sheet_03 import build_match_sheet_03_datahub
from api.services.flashscore_service import get_match_flashscore_stats
from api.schemas.match import MatchSheet02Response, MatchSheet03DataHubResponse
from scraper.flashscore_parser import ALL_STAT_COLUMNS


def _create_s2c_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    fs_cols = ", ".join(f"{col} REAL" for col in ALL_STAT_COLUMNS)
    conn.executescript(
        f"""
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT,
            short_name TEXT,
            logo_url TEXT,
            primary_color TEXT,
            flashscore_id TEXT
        );
        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            name TEXT,
            shirt_number INTEGER
        );
        CREATE TABLE referees (
            referee_id INTEGER PRIMARY KEY,
            name TEXT,
            country TEXT,
            total_games_sofa INTEGER,
            total_yellows_sofa INTEGER,
            total_reds_sofa INTEGER
        );
        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            home_team_id INTEGER,
            away_team_id INTEGER,
            match_date TEXT,
            round INTEGER,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT,
            season_id INTEGER,
            referee_id INTEGER
        );
        CREATE TABLE player_match_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            team_id INTEGER,
            minutes_played INTEGER,
            was_substitute INTEGER DEFAULT 0,
            position TEXT,
            replaced_player_id INTEGER,
            sofascore_rating REAL,
            goals INTEGER DEFAULT 0,
            assists INTEGER DEFAULT 0,
            expected_goals REAL,
            total_shots INTEGER,
            shots_on_target INTEGER,
            key_passes INTEGER DEFAULT 0,
            accurate_passes INTEGER DEFAULT 0,
            accurate_passes_pct REAL,
            tackles INTEGER DEFAULT 0,
            interceptions INTEGER DEFAULT 0,
            clearances INTEGER DEFAULT 0,
            saves INTEGER,
            fouls INTEGER,
            was_fouled INTEGER
        );
        CREATE TABLE team_match_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            is_home INTEGER,
            tournament TEXT,
            goals_for INTEGER,
            goals_against INTEGER,
            shots_for INTEGER,
            shots_on_target_for INTEGER,
            shots_inside_box_for INTEGER,
            shots_outside_box_for INTEGER,
            shot_dist_sum_for REAL,
            shot_dist_count_for INTEGER,
            xg_for REAL,
            npxg_for REAL,
            passes_total INTEGER,
            passes_completed INTEGER,
            forward_passes INTEGER,
            final_third_passes_for INTEGER,
            final_third_passes_against INTEGER,
            passes_into_box INTEGER,
            progressive_passes INTEGER,
            progressive_carries INTEGER,
            crosses_completed INTEGER,
            successful_dribbles INTEGER,
            tackles INTEGER,
            interceptions INTEGER,
            clearances INTEGER,
            defensive_actions INTEGER,
            defensive_actions_high INTEGER,
            high_recoveries INTEGER
        );
        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            flashscore_event_id TEXT,
            team_id INTEGER,
            flashscore_team_id TEXT,
            period TEXT,
            {fs_cols}
        );
        CREATE TABLE match_period_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            period TEXT,
            goals INTEGER,
            corner_kicks INTEGER,
            fouls INTEGER,
            yellow_cards INTEGER,
            red_cards INTEGER,
            possession REAL
        );
        CREATE TABLE player_shots (
            shot_id INTEGER PRIMARY KEY,
            player_id INTEGER,
            match_id INTEGER,
            is_home INTEGER,
            shot_type TEXT,
            situation TEXT,
            body_part TEXT,
            coord_x REAL,
            coord_y REAL,
            distance_m REAL,
            goal_mouth_y REAL,
            goal_mouth_z REAL
        );
        CREATE TABLE player_shots_xg (
            shot_id INTEGER PRIMARY KEY,
            calculated_xg REAL
        );
        CREATE TABLE match_goal_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            player_name TEXT,
            minute INTEGER,
            period TEXT,
            is_corner_origin INTEGER,
            incident_type TEXT
        );
        CREATE TABLE match_card_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            player_id INTEGER,
            player_name TEXT,
            minute INTEGER,
            extra_minute INTEGER DEFAULT 0,
            card_type TEXT,
            reason TEXT,
            rescinded INTEGER DEFAULT 0
        );
        CREATE TABLE match_substitution_incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            player_in_id INTEGER,
            player_in_name TEXT,
            player_out_id INTEGER,
            player_out_name TEXT,
            minute INTEGER,
            extra_minute INTEGER DEFAULT 0
        );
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
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_home INTEGER
        );
        CREATE TABLE player_dribbles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x REAL,
            y REAL,
            is_successful INTEGER
        );
        CREATE TABLE player_defensive_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x REAL,
            y REAL,
            action_type TEXT,
            end_x REAL,
            end_y REAL,
            is_home INTEGER
        );

        INSERT INTO teams VALUES (10, 'Local FC', 'LOC', '', '#112233', 'fs10');
        INSERT INTO teams VALUES (20, 'Visita FC', 'VIS', '', '#445566', 'fs20');
        INSERT INTO players VALUES (1, 'Arquero Local', 1);
        INSERT INTO players VALUES (2, 'Delantero Local', 9);
        INSERT INTO players VALUES (3, 'Suplente Local', 18);
        INSERT INTO players VALUES (4, 'Arquero Visita', 1);
        INSERT INTO players VALUES (5, 'Defensa Visita', 4);
        INSERT INTO players VALUES (6, 'Delantero Visita', 11);
        INSERT INTO players VALUES (99, 'Jugador Huerfano', 77);
        INSERT INTO referees VALUES (50, 'Arbitro Nulo', 'Peru', 5, NULL, NULL);
        """
    )
    conn.commit()
    return conn


def test_s2c_sheet01_xg_flow_90_plus_monotonic_and_1st_period():
    """
    MR-01 & MR-09 & ML-16:
    - _split_base_minute_and_added_time accepts both '1T' and '1ST'.
    - A 90+4' goal followed by another shot keeps effective_minute strictly non-decreasing (no SVG loop back).
    - season is derived dynamically from match_date (not hardcoded 'Liga 1 2026').
    - tournament prefers team_match_metrics.tournament.
    """
    assert _split_base_minute_and_added_time(48, "1ST") == (45, 3)
    assert _split_base_minute_and_added_time(48, "1T") == (45, 3)
    assert _split_base_minute_and_added_time(None, "1ST") == (45, None)
    assert _split_base_minute_and_added_time(94, "2ND") == (90, 4)

    conn = _create_s2c_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (7001, 10, 20, '2025-05-15T20:00:00', 12, 2, 0, 'played', 70962, NULL)"
    )
    cur.execute(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament) VALUES (7001, 10, 1, 'Apertura')"
    )
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (7001, ?, ?, 90, 'FWD')",
        [(2, 10), (6, 20)],
    )
    # Shot 1: 1ST stoppage goal 45+2'
    # Shot 2: 2ND stoppage goal 90+4'
    # Shot 3: shot AFTER the 90+4' goal (previously interpolated to 92 < 94 -> backwards loop!)
    cur.executemany(
        "INSERT INTO player_shots VALUES (?, ?, 7001, ?, ?, 'regular', 'right-foot', 10.0, 50.0, 10.0, NULL, NULL)",
        [
            (1, 2, 1, "goal"),
            (2, 2, 1, "goal"),
            (3, 6, 0, "miss"),
        ],
    )
    cur.executemany("INSERT INTO player_shots_xg VALUES (?, ?)", [(1, 0.30), (2, 0.45), (3, 0.08)])
    cur.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) VALUES (7001, 10, 'Delantero Local', ?, ?, 0, 'regular')",
        [(47, "1ST"), (94, "2ND")],
    )
    conn.commit()

    s1 = _build_sheet_01_chances(conn, 7001)
    conn.close()

    assert s1["season"] == "Liga 1 2025"
    assert s1["tournament"] == "Apertura"
    assert s1["final_minute"] == 94

    pts = s1["module_01_xg_flow"]["points"]
    eff_mins = [p["effective_minute"] for p in pts]
    assert eff_mins == sorted(eff_mins), f"effective_minute regressed backwards: {eff_mins}"

    g1_pt = next(p for p in pts if p["shot_id"] == 1)
    g2_pt = next(p for p in pts if p["shot_id"] == 2)
    post_shot_pt = next(p for p in pts if p["shot_id"] == 3)
    assert g1_pt["minute"] == 45 and g1_pt["added_time"] == 2 and 45.0 < g1_pt["effective_minute"] < 46.0
    assert g2_pt["minute"] == 94 and g2_pt["added_time"] == 4 and g2_pt["effective_minute"] == 94.0
    assert post_shot_pt["effective_minute"] >= g2_pt["effective_minute"]


def test_s2c_own_goals_penalties_and_null_situation():
    """
    ML-02, ML-04, DB-18 & MR-03 (Otros in clipboard):
    - Own-goal shot in player_shots (away defender scoring for home with calculated_xg=0.35)
      must NEVER inflate offensive xG, npxG, shot_goals, m06.total, shot_typology, or defender's xg_map.
    - Uppercase 'PENALTY' and situation IS NULL are handled safely via LOWER(COALESCE(situation, '')).
    - Clipboard includes 'Otros' row when other > 0.
    """
    conn = _create_s2c_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (7002, 10, 20, '2026-08-10T20:00:00', 5, 2, 1, 'played', 88529, NULL)"
    )
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (7002, ?, ?, 90, ?)",
        [(2, 10, "FWD"), (5, 20, "DEF"), (6, 20, "FWD")],
    )
    # Home offensive shot (goal, 'PENALTY' uppercase, 0.79)
    # Home offensive shot (miss, situation IS NULL, 0.12)
    # Own goal shot (is_home=1, player_id=5 who belongs to away team 20!, calculated_xg=0.35!)
    # Away offensive shot (goal, 'regular', 0.25)
    cur.executemany(
        "INSERT INTO player_shots VALUES (?, ?, 7002, ?, ?, ?, 'right-foot', 11.0, 50.0, 11.0, NULL, NULL)",
        [
            (10, 2, 1, "goal", "PENALTY"),
            (11, 2, 1, "miss", None),
            (12, 5, 1, "goal", "regular"),
            (13, 6, 0, "goal", "regular"),
        ],
    )
    cur.executemany(
        "INSERT INTO player_shots_xg VALUES (?, ?)",
        [(10, 0.79), (11, 0.12), (12, 0.35), (13, 0.25)],
    )
    cur.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) VALUES (7002, ?, ?, ?, ?, 0, ?)",
        [
            (10, "Delantero Local", 15, "1T", "penalty"),
            (10, "Defensa Visita", 52, "2T", "ownGoal"),
            (20, "Delantero Visita", 70, "2T", "regular"),
        ],
    )
    conn.commit()

    s1 = _build_sheet_01_chances(conn, 7002)
    s3 = build_match_sheet_03_datahub(conn, 7002)
    conn.close()

    # Sheet 01: own goal xG (0.35) excluded -> home_xg = 0.79 + 0.12 = 0.91, npxg = 0.12
    assert s1["metrics"]["home"]["xg"] == pytest.approx(0.91, abs=0.01)
    assert s1["metrics"]["home"]["npxg"] == pytest.approx(0.12, abs=0.01)
    assert s1["scoreboard_kpis"]["home"]["shots"] == 2
    assert s1["module_05_chance_to_goal"]["home"]["scored_goals"] == 2
    assert s1["module_05_chance_to_goal"]["home"]["shot_goals"] == 1
    assert s1["module_05_chance_to_goal"]["home"]["own_goals_for"] == 1
    assert s1["module_06_shot_outcomes"]["home"]["total"] == 2
    assert s1["module_06_shot_outcomes"]["home"]["goals"] == 1
    og_pt = next(p for p in s1["module_01_xg_flow"]["points"] if p["event_type"] == "own_goal")
    assert og_pt["shot_xg"] == 0.0

    # Sheet 03: shot typology excludes own goal, classifies 'PENALTY' & NULL->other
    h_st = s3["home_shot_typology"]
    assert h_st == {"open_play": 0, "set_piece": 0, "counter_attack": 0, "penalty": 1, "other": 1, "total": 2}
    assert "Otros" in s3["clipboard_text"]
    shots_row = next(r for r in s3["attack_metrics"] if r["key"] == "shots_total")
    assert shots_row["home_val"] == 2 and shots_row["away_val"] == 1

    # Away defender who scored own goal must NOT get 0.35 offensive xG in xg_map
    away_def = next(p for p in s3["away_players"] if p["player_id"] == 5)
    assert away_def["calculated_xg"] == 0.0


def test_s2c_sheet02_orphan_pass_null_coverage_field_tilt_and_single_read():
    """
    MR-02, MR-05 & DB-10:
    1. Orphan pass (player_id=99 not in player_match_stats) is excluded via JOIN (NOT assigned to away_id).
    2. Single SQL read of player_passes and player_ball_carries in _build_sheet_02_buildup.
    3. Match without spatial passes/carries returns forward_pct=None, completed_pct=None, lanes=[].
    4. Field Tilt fallback uses 'and' (partial tmm returns None) and m05 then_box aligns with KPI 4.
    """
    conn = _create_s2c_memory_db()
    cur = conn.cursor()

    # Match 7003: 1 valid home pass + 1 orphan pass (player_id=99) + 1 home carry
    cur.execute(
        "INSERT INTO matches VALUES (7003, 10, 20, '2026-09-05T19:00:00', 8, 1, 0, 'played', 88529, NULL)"
    )
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (7003, ?, ?, 90, 'MID')",
        [(2, 10), (6, 20)],
    )
    cur.executemany(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (7003, ?, ?, ?, ?, ?, 1)",
        [
            (2, 70.0, 50.0, 88.0, 50.0),   # Home box entry
            (99, 60.0, 40.0, 85.0, 50.0),  # Orphan pass -> MUST NOT go to away team 20!
        ],
    )
    cur.execute(
        "INSERT INTO player_ball_carries (match_id, player_id, x_start, y_start, x_end, y_end, is_home) VALUES (7003, 2, 75.0, 50.0, 86.0, 50.0, 1)"
    )
    conn.commit()

    executed_sql = []
    conn.set_trace_callback(executed_sql.append)
    s2 = _build_sheet_02_buildup(conn, 7003)
    conn.set_trace_callback(None)

    MatchSheet02Response(**s2)
    assert s2["module_01_home_passing_shape"]["summary"]["total_passes"] == 1
    assert s2["module_02_away_passing_shape"]["summary"]["total_passes"] == 0
    assert s2["module_02_away_passing_shape"]["summary"]["forward_pct"] is None
    assert s2["module_02_away_passing_shape"]["summary"]["completed_pct"] is None

    pass_queries = [q for q in executed_sql if "FROM player_passes" in q]
    carry_queries = [q for q in executed_sql if "FROM player_ball_carries" in q]
    assert len(pass_queries) == 1, f"Expected single player_passes read, got {len(pass_queries)}"
    assert len(carry_queries) == 1, f"Expected single player_ball_carries read, got {len(carry_queries)}"

    # Match 7004: NO raw passes/carries, partial tmm (only home has final_third_passes_for, both have passes_into_box)
    cur.execute(
        "INSERT INTO matches VALUES (7004, 10, 20, '2026-09-10T19:00:00', 9, 0, 0, 'played', 88529, NULL)"
    )
    cur.executemany(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament, passes_total, final_third_passes_for, passes_into_box) VALUES (7004, ?, ?, 'Clausura', ?, ?, ?)",
        [(10, 1, 200, 40, 7), (20, 0, 180, None, 5)],
    )
    conn.commit()

    s2_partial = _build_sheet_02_buildup(conn, 7004)
    MatchSheet02Response(**s2_partial)
    # Partial final_third_passes_for must yield None (AND guard, never 100% vs 0%)
    assert s2_partial["kpis"]["field_tilt"] == {"home": None, "away": None}
    # No raw passes/carries -> PassingShape NULLs and Module 06 empty lanes
    assert s2_partial["module_01_home_passing_shape"]["summary"]["forward_pct"] is None
    assert s2_partial["module_01_home_passing_shape"]["summary"]["completed_pct"] is None
    assert s2_partial["module_06_entry_origin_lane"]["lanes"] == []
    # Module 05 then_box aligns with KPI 4 (7 vs 5 from tmm, not 0 vs 0 from m03)
    stages = {s["key"]: s for s in s2_partial["module_05_nested_possession_stages"]["stages"]}
    assert stages["then_box"]["home_val"] == s2_partial["kpis"]["box_entries"]["home"] == 7
    assert stages["then_box"]["away_val"] == s2_partial["kpis"]["box_entries"]["away"] == 5
    conn.close()


def test_s2c_corrupt_flashscore_excluded_across_all_match_endpoints():
    """
    DB-02 (data-driven coverage predicate without hardcoding match_ids):
    Corrupt all-zero Flashscore rows on a 2-1 match must be excluded in:
    - get_match_flashscore_stats -> None
    - Sheet 01 -> has_flashscore_big_chances=False, falls back to derived_xg_030, xgot=None
    - Sheet 03 -> falls back cleanly to Sofascore / None (never 0 shots, 0.0% possession, '0/0').
    """
    conn = _create_s2c_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (7005, 10, 20, '2026-10-01T20:00:00', 11, 2, 1, 'played', 88529, NULL)"
    )
    cur.executemany(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament, shots_for, shots_on_target_for, shots_inside_box_for, shots_outside_box_for, xg_for, npxg_for, passes_total, passes_completed, final_third_passes_for, passes_into_box) VALUES (7005, ?, ?, 'Clausura', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (10, 1, 12, 5, 8, 4, 1.45, 1.45, 380, 310, 95, 11),
            (20, 0, 7, 3, 4, 3, 0.80, 0.80, 340, 260, 60, 6),
        ],
    )
    cur.executemany(
        "INSERT INTO match_period_stats (match_id, team_id, period, goals, corner_kicks, fouls, yellow_cards, red_cards, possession) VALUES (7005, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (10, "ALL", 2, 6, 11, 2, 0, 54.0),
            (20, "ALL", 1, 3, 14, 3, 1, 46.0),
            (10, "1ST", 1, 3, 5, 1, 0, 55.0),
            (20, "1ST", 0, 1, 7, 1, 0, 45.0),
            (10, "2ND", 1, 3, 6, 1, 0, 53.0),
            (20, "2ND", 1, 2, 7, 2, 1, 47.0),
        ],
    )
    # Insert corrupt Flashscore rows matching liga1.db post-S1A state (xg/xgot NULL, rest 0 / 0.0)
    for per in ("ALL", "1T", "2T"):
        for tid, fstid in ((10, "fs10"), (20, "fs20")):
            cur.execute(
                """
                INSERT INTO flashscore_match_team_stats (
                    match_id, flashscore_event_id, team_id, flashscore_team_id, period,
                    xg, xgot, xgot_faced, goals_prevented, saves,
                    shots_total, shots_on_target, possession, fouls,
                    passes_total, passes_completed, passes_final_third_completed, passes_final_third_total,
                    crosses_completed, crosses_total, corner_kicks, yellow_cards, red_cards, big_chances,
                    big_chances_scored, big_chances_missed
                ) VALUES (7005, 'ev7005', ?, ?, ?, NULL, NULL, NULL, NULL, NULL, 0, 0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
                """,
                (tid, fstid, per),
            )
    # 1 high-xG home shot so derived_xg_030 = 1
    cur.execute(
        "INSERT INTO player_shots VALUES (50, 2, 7005, 1, 'goal', 'regular', 'right-foot', 8.0, 50.0, 8.0, NULL, NULL)"
    )
    cur.execute("INSERT INTO player_shots_xg VALUES (50, 0.42)")
    conn.commit()

    # 1. Per-match Flashscore service returns None
    assert get_match_flashscore_stats(conn, 7005) is None

    # 2. Sheet 01 ignores corrupt FS big_chances=0 and falls back to derived_xg_030
    s1 = _build_sheet_01_chances(conn, 7005)
    assert s1["has_xgot"] is False
    assert s1["has_flashscore_big_chances"] is False
    assert s1["module_02_chance_balance"]["big_chances_source"] == "derived_xg_030"
    assert s1["module_02_chance_balance"]["home"]["big_chances"] == 1

    # 3. Sheet 03 falls back cleanly to Sofascore/None
    s3 = build_match_sheet_03_datahub(conn, 7005)
    MatchSheet03DataHubResponse(**s3)
    rows = {r["key"]: r for r in s3["attack_metrics"] + s3["passing_metrics"] + s3["defense_metrics"] + s3["discipline_metrics"]}
    assert rows["possession"]["home_val"] == 54.0 and rows["possession"]["away_val"] == 46.0
    assert rows["possession"]["source"] == "sofascore"
    assert rows["yellow_cards"]["home_val"] == 2 and rows["yellow_cards"]["away_val"] == 3
    assert rows["corner_kicks"]["home_val"] == 6 and rows["corner_kicks"]["away_val"] == 3
    assert rows["big_chances"]["home_val"] is None and rows["big_chances"]["away_val"] is None
    assert rows["big_chances_breakdown"]["home_val"] is None
    assert rows["passes_final_third"]["home_val"] == "95" and rows["passes_final_third"]["source"] == "sofascore"
    assert s3["fouls_source"] == "sofascore"
    assert s3["shots_source"] is None
    conn.close()


def test_s2c_sheet03_symmetry_null_fouls_negative_cards_and_clipboard():
    """
    MR-02, MR-03 (API), MR-07 (API), DB-08 & referee NULL safety:
    - Asymmetric provider data (FS only on home) falls back symmetrically to Sofascore (never mixes).
    - pms.fouls, pms.was_fouled, pms.total_shots NULL preserved as None.
    - Cards with minute=-5 -> minute_display='Final', is_post_match=True, sorted AFTER 90+k;
      45+2' sorted BEFORE 46', and 90+1' BEFORE 90+5'.
    - Substitute entered at 45+3' prints '45+3'' in clipboard_text.
    - xG label is 'Goles Esperados (xG - L1Scan)' with source='derived' and key='xg_sofascore'.
    - Referee with total_yellows_sofa/total_reds_sofa NULL returns None per match (not 0.0).
    """
    conn = _create_s2c_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (7006, 10, 20, '2026-08-20T20:00:00', 6, 1, 1, 'played', 88529, 50)"
    )
    cur.executemany(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament, xg_for, npxg_for, passes_total, passes_completed, passes_into_box) VALUES (7006, ?, ?, 'Clausura', ?, ?, ?, ?, ?)",
        [(10, 1, 1.20, 1.20, 300, 240, 99), (20, 0, 0.90, 0.90, 280, 210, 88)],
    )
    # Asymmetric FS: ONLY home has possession/corner_kicks, away is NULL -> must symmetrically fallback to mps!
    cur.execute(
        """
        INSERT INTO flashscore_match_team_stats (
            match_id, flashscore_event_id, team_id, flashscore_team_id, period,
            shots_total, possession, corner_kicks
        ) VALUES (7006, 'ev7006', 10, 'fs10', 'ALL', 10, 61.0, 7)
        """
    )
    cur.executemany(
        "INSERT INTO match_period_stats (match_id, team_id, period, goals, corner_kicks, fouls, yellow_cards, red_cards, possession) VALUES (7006, ?, 'ALL', 1, ?, 10, 2, 0, ?)",
        [(10, 5, 58.0), (20, 4, 42.0)],
    )
    # Raw passes: 1 external-origin box entry for home, 1 internal-origin box pass (must be excluded!)
    cur.executemany(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (7006, 2, ?, ?, ?, ?, 1)",
        [
            (75.0, 50.0, 88.0, 50.0),  # External origin -> counts!
            (85.0, 45.0, 92.0, 50.0),  # Origin already inside box -> excluded!
        ],
    )
    # Players with NULL fouls, was_fouled, total_shots + sub at 45+3'
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, total_shots, fouls, was_fouled) VALUES (7006, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (2, 10, 45, 0, "FWD", None, None, None),
            (3, 10, 45, 1, "FWD", 2, 1, 0),
            (6, 20, 90, 0, "FWD", 1, 0, 2),
        ],
    )
    cur.execute(
        "INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_in_name, player_out_id, player_out_name, minute, extra_minute) VALUES (7006, 10, 3, 'Suplente Local', 2, 'Delantero Local', 45, 3)"
    )
    # Cards in scrambled order including post-match (-5), 45+2, 46, 90+5, 90+1
    cur.executemany(
        "INSERT INTO match_card_incidents (match_id, team_id, player_id, player_name, minute, extra_minute, card_type, reason, rescinded) VALUES (7006, 10, 2, 'Delantero Local', ?, ?, 'yellow', 'Foul', 0)",
        [
            (-5, 0),
            (46, 0),
            (45, 2),
            (90, 5),
            (90, 1),
        ],
    )
    conn.commit()

    s3 = build_match_sheet_03_datahub(conn, 7006)
    conn.close()

    validated = MatchSheet03DataHubResponse(**s3)
    rows = {r["key"]: r for r in s3["attack_metrics"] + s3["passing_metrics"] + s3["defense_metrics"] + s3["discipline_metrics"]}

    # L1Scan label + derived source + key preserved
    assert rows["xg_sofascore"]["label"] == "Goles Esperados (xG - L1Scan)"
    assert rows["xg_sofascore"]["source"] == "derived"
    assert "xG (L1Scan)" in s3["clipboard_text"]

    # Symmetric fallback (did NOT mix FS 61.0 home with MPS 42.0 away)
    assert rows["possession"]["home_val"] == 58.0 and rows["possession"]["away_val"] == 42.0
    assert rows["possession"]["source"] == "sofascore"
    assert rows["corner_kicks"]["home_val"] == 5 and rows["corner_kicks"]["away_val"] == 4
    assert rows["corner_kicks"]["source"] == "sofascore"

    # External-origin passes_into_box from raw passes (1 vs 0, not stale tmm 99 vs 88)
    assert rows["passes_into_box"]["home_val"] == 1 and rows["passes_into_box"]["away_val"] == 0

    # NULL preservation in player stats
    p_null = next(p for p in validated.home_players if p.player_id == 2)
    assert p_null.total_shots is None
    assert p_null.fouls is None
    assert p_null.was_fouled is None

    # Clipboard includes subbed_in_extra_minute
    assert "(Entro al 45+3' por Delantero Local)" in s3["clipboard_text"]

    # Card ordering & post-match handling
    cards = validated.card_incidents
    assert [c.minute_display for c in cards] == ["45+2'", "46'", "90+1'", "90+5'", "Final"]
    assert cards[-1].minute == -5
    assert cards[-1].is_post_match is True
    assert all(not c.is_post_match for c in cards[:-1])

    # Referee NULL cards preservation
    assert validated.referee is not None
    assert validated.referee.yellow_cards_per_match is None
    assert validated.referee.red_cards_per_match is None


def test_s2c_real_db_witness_matches_regression():
    """
    Read-only regression verification against liga1.db covering witness matches:
    - 16280844: standard complete match (L1Scan label, 45+3' sub in clipboard, cross-sheet parity)
    - 16281112: zero spatial coverage (Sheet 02 NULLs + lanes=[], Sheet 03 FS passes fallback & spatial NULLs)
    - 16280843 & 16281147: corrupt Flashscore rows excluded across /flashscore-stats, Sheet 01 & Sheet 03
    - 15362090: shots_total aligned across Sheet 01, Sheet 03 Panel 01 & Sheet 03 Shot Typology (14 vs 14)
    - 16280779: own-goal shot excluded from offensive shot counts & shot_goals (20 shots, 2+1=3 goals)
    - 15929228: post-match red card (minute=-5) formatted as 'Final' and sorted last
    """
    if not os.path.exists("liga1.db"):
        pytest.skip("liga1.db not available")

    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # 1. Standard complete match (16280844)
        s1_std = _build_sheet_01_chances(conn, 16280844)
        s2_std = _build_sheet_02_buildup(conn, 16280844)
        s3_std = build_match_sheet_03_datahub(conn, 16280844)
        MatchSheet02Response(**s2_std)
        MatchSheet03DataHubResponse(**s3_std)
        assert s1_std["season"] == "Liga 1 2026"
        assert s1_std["tournament"] == s2_std["metadata"]["tournament"] == s3_std["metadata"]["tournament"] == "Clausura"
        xg_row = next(r for r in s3_std["attack_metrics"] if r["key"] == "xg_sofascore")
        assert xg_row["label"] == "Goles Esperados (xG - L1Scan)" and xg_row["source"] == "derived"
        assert "(Entro al 45+3' por Bernardo Cuesta)" in s3_std["clipboard_text"]

        # 2. No spatial coverage (16281112)
        s2_1112 = _build_sheet_02_buildup(conn, 16281112)
        s3_1112 = build_match_sheet_03_datahub(conn, 16281112)
        MatchSheet02Response(**s2_1112)
        MatchSheet03DataHubResponse(**s3_1112)
        assert s2_1112["module_01_home_passing_shape"]["summary"]["forward_pct"] is None
        assert s2_1112["module_01_home_passing_shape"]["summary"]["completed_pct"] is None
        assert s2_1112["module_06_entry_origin_lane"]["lanes"] == []
        r_1112 = {r["key"]: r for r in s3_1112["passing_metrics"] + s3_1112["defense_metrics"]}
        assert r_1112["passes_total"]["source"] == "flashscore"
        assert r_1112["passes_total"]["home_val"] == 303 and r_1112["passes_total"]["away_val"] == 446
        for sp_key in ("forward_passes", "passes_into_box", "progressive_passes", "progressive_carries", "successful_dribbles", "defensive_actions", "defensive_actions_high", "high_recoveries"):
            assert r_1112[sp_key]["home_val"] is None and r_1112[sp_key]["away_val"] is None

        # 3. Corrupt Flashscore matches (16280843, 16281147)
        for bad_mid in (16280843, 16281147):
            assert get_match_flashscore_stats(conn, bad_mid) is None
            s1_bad = _build_sheet_01_chances(conn, bad_mid)
            assert s1_bad["has_xgot"] is False
            assert s1_bad["has_flashscore_big_chances"] is False
            assert s1_bad["module_02_chance_balance"]["big_chances_source"] == "derived_xg_030"
            s3_bad = build_match_sheet_03_datahub(conn, bad_mid)
            MatchSheet03DataHubResponse(**s3_bad)
            rb = {r["key"]: r for r in s3_bad["attack_metrics"] + s3_bad["passing_metrics"] + s3_bad["discipline_metrics"]}
            assert rb["shots_total"]["home_val"] > 0 and rb["shots_total"]["away_val"] > 0
            assert rb["possession"]["home_val"] > 0 and rb["possession"]["away_val"] > 0
            assert rb["big_chances"]["home_val"] is None

        # 4. Shots parity on 15362090 (previously 16 vs 14 divergence)
        s1_2090 = _build_sheet_01_chances(conn, 15362090)
        s3_2090 = build_match_sheet_03_datahub(conn, 15362090)
        sh_2090 = next(r for r in s3_2090["attack_metrics"] if r["key"] == "shots_total")
        assert s1_2090["scoreboard_kpis"]["home"]["shots"] == sh_2090["home_val"] == s3_2090["home_shot_typology"]["total"] == 14
        assert s1_2090["scoreboard_kpis"]["away"]["shots"] == sh_2090["away_val"] == s3_2090["away_shot_typology"]["total"] == 14

        # 5. Own-goal match 16280779
        s1_og = _build_sheet_01_chances(conn, 16280779)
        s3_og = build_match_sheet_03_datahub(conn, 16280779)
        assert s1_og["module_05_chance_to_goal"]["home"]["scored_goals"] == 3
        assert s1_og["module_05_chance_to_goal"]["home"]["shot_goals"] == 2
        assert s1_og["module_05_chance_to_goal"]["home"]["own_goals_for"] == 1
        sh_og = next(r for r in s3_og["attack_metrics"] if r["key"] == "shots_total")
        assert s1_og["scoreboard_kpis"]["home"]["shots"] == s1_og["module_06_shot_outcomes"]["home"]["total"] == sh_og["home_val"] == s3_og["home_shot_typology"]["total"] == 20

        # 6. Post-match red card (-5') on 15929228
        s3_neg = build_match_sheet_03_datahub(conn, 15929228)
        MatchSheet03DataHubResponse(**s3_neg)
        assert len(s3_neg["card_incidents"]) > 0
        last_card = s3_neg["card_incidents"][-1]
        assert last_card["minute"] == -5
        assert last_card["minute_display"] == "Final"
        assert last_card["is_post_match"] is True
    finally:
        conn.close()
