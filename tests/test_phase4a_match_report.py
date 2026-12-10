"""
Phase 4A unit & integration tests for Match Report (/clubs Modo B: Sheets 01, 02, 03).

Covers all backend fixes in `api/routers/matches.py`, `api/routers/matches_sheet_03.py`,
`api/routers/matches_sheet_03_stadiums.py`, and `api/schemas/match.py`:
- Sheet 01: estimated minute metadata, added_time preservation in flow_points (45+k, 90+k),
  NULL shot coordinate exclusion (no (85, 50) fill), KDE purity (no pass-end double count,
  no defensive actions), provider transparency in Module 05, cross-sheet box_entries parity.
- Sheet 02: PassingShape dy sign (y=100=Left -> 90 deg, y=0=Right -> 270 deg),
  KPI NULL preservation without progressive_carries fallback or 50% tilt,
  unclamped auditable stages without synthetic possessions, BoxEntries coordinate contract
  and cross x_start >= 60 rule.
- Sheet 03: HTTP 200 (no 500) when fouls_source is None, strict NULL preservation (no 0/50%/"42/0"),
  Option B match-level symmetric saves (Flashscore -> Sofascore GK sum -> None),
  GoalIncident.score in HTTP JSON, (period ASC, minute ASC) goal sorting,
  dynamic max(90, max_goal_minute) Game State, subbed_in_minute from match_substitution_incidents,
  GK substitution saves/goals_conceded attribution, unified Campeones del 36 altitude (60m).
"""

import os
import sys
import sqlite3
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.main import app
from api.core.database import get_db
from api.routers.matches import (
    _build_sheet_01_chances,
    _build_sheet_02_buildup,
    _compute_opponent_half_density_grids,
)
from api.routers.matches_sheet_03 import build_match_sheet_03_datahub
from api.routers.matches_sheet_03_stadiums import get_stadium_info
from api.schemas.match import MatchSheet02Response, MatchSheet03DataHubResponse

client = TestClient(app)


def _create_full_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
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
            fouls INTEGER DEFAULT 0,
            was_fouled INTEGER DEFAULT 0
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
            team_id INTEGER,
            period TEXT,
            xg REAL,
            xgot REAL,
            possession REAL,
            shots_total INTEGER,
            shots_on_target INTEGER,
            shots_off_target INTEGER,
            shots_blocked INTEGER,
            shots_inside_box INTEGER,
            shots_outside_box INTEGER,
            hit_woodwork INTEGER,
            big_chances INTEGER,
            big_chances_scored INTEGER,
            big_chances_missed INTEGER,
            passes_total INTEGER,
            passes_completed INTEGER,
            passes_final_third_completed INTEGER,
            passes_final_third_total INTEGER,
            key_passes INTEGER,
            crosses_completed INTEGER,
            crosses_total INTEGER,
            long_balls_completed INTEGER,
            long_balls_total INTEGER,
            touches_in_box INTEGER,
            duels_won INTEGER,
            tackles_won INTEGER,
            tackles_total INTEGER,
            interceptions INTEGER,
            clearances INTEGER,
            saves INTEGER,
            goals_prevented REAL,
            fouls INTEGER,
            yellow_cards INTEGER,
            red_cards INTEGER,
            corner_kicks INTEGER,
            offsides INTEGER,
            free_kicks INTEGER,
            throw_ins INTEGER,
            goal_kicks INTEGER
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

        INSERT INTO teams VALUES (10, 'Club Local', 'LOC', '', '#112233');
        INSERT INTO teams VALUES (20, 'Club Visita', 'VIS', '', '#445566');
        INSERT INTO players VALUES (1, 'Arquero Titular', 1);
        INSERT INTO players VALUES (2, 'Arquero Suplente', 12);
        INSERT INTO players VALUES (3, 'Delantero Local', 9);
        INSERT INTO players VALUES (4, 'Suplente Local', 18);
        INSERT INTO players VALUES (5, 'Arquero Visita', 1);
        INSERT INTO players VALUES (6, 'Delantero Visita', 11);
        INSERT INTO referees VALUES (50, 'Arbitro Prueba', 'Peru', 7, 35, 2);
        """
    )
    conn.commit()
    return conn


# ==============================================================================
# SHEET 01 TESTS
# ==============================================================================


def test_sheet01_estimated_minutes_stoppage_added_time_and_null_shot_coords():
    """
    Verify Sheet 01 fixes:
    1. has_exact_shot_minutes == False and minute_is_estimated distinguishes goals vs interpolated shots.
    2. 45+3 (1T) and 90+4 (2T) preserve added_time and effective_minute in flow_points without detaching.
    3. Shots with NULL coord_x or coord_y are NOT filled with (85, 50); excluded from spatial map
       (counted in unmapped_shots_count) while still counted in xG flow and Module 05/06.
    4. Module 05 exposes xg_source, xgot_source, mixed_providers.
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4001, 10, 20, '2026-08-15T20:00:00', 4, 1, 1, 'played', 88529, 50)"
    )
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (?, ?, ?, ?, ?)",
        [(4001, 3, 10, 90, "FWD"), (4001, 6, 20, 90, "FWD")],
    )
    # Shot 1: Home non-goal with NULL coords (must NOT appear on pitch at 85,50!)
    # Shot 2: Home goal at 48' 1T (45+3)
    # Shot 3: Away goal at 94' 2T (90+4)
    cur.executemany(
        "INSERT INTO player_shots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
        [
            (1, 3, 4001, 1, "save", "regular", "right-foot", None, None, None),
            (2, 3, 4001, 1, "goal", "regular", "right-foot", 10.0, 48.0, 10.2),
            (3, 6, 4001, 0, "goal", "penalty", "left-foot", 11.5, 50.0, 11.5),
        ],
    )
    cur.executemany("INSERT INTO player_shots_xg VALUES (?, ?)", [(1, 0.15), (2, 0.40), (3, 0.78)])
    cur.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) VALUES (?, ?, ?, ?, ?, 0, ?)",
        [
            (4001, 10, "Delantero Local", 48, "1T", "regular"),
            (4001, 20, "Delantero Visita", 94, "2T", "penalty"),
        ],
    )
    cur.executemany(
        "INSERT INTO flashscore_match_team_stats (match_id, team_id, period, xgot) VALUES (?, ?, 'ALL', ?)",
        [(4001, 10, 0.75), (4001, 20, 0.85)],
    )
    conn.commit()

    payload = _build_sheet_01_chances(conn, match_id=4001)
    conn.close()

    assert payload["has_exact_shot_minutes"] is False
    assert payload["module_01_xg_flow"]["has_exact_shot_minutes"] is False
    assert payload["final_minute"] == 94

    # Spatial map must exclude NULL-coord shot (never fabricated at (85, 50))
    m03 = payload["module_03_home_shots"]
    assert len(m03["shots"]) == 1
    assert m03["shots"][0]["shot_id"] == 2
    assert m03["unmapped_shots_count"] == 1
    assert all(s["x"] is not None and s["y"] is not None for s in m03["shots"])

    # Module 05 & 06 still count ALL 2 home shots (0.15 + 0.40 = 0.55 xG)
    m05 = payload["module_05_chance_to_goal"]
    assert m05["home"]["created_xg"] == 0.55
    assert m05["xg_source"] == "l1scan_xg_model"
    assert m05["xgot_source"] == "flashscore"
    assert m05["mixed_providers"] is True
    assert payload["module_06_shot_outcomes"]["home"]["total"] == 2
    assert payload["module_06_shot_outcomes"]["home"]["saved"] == 1
    assert payload["module_06_shot_outcomes"]["home"]["goals"] == 1

    # Flow points: minute_is_estimated & added_time / effective_minute alignment
    pts = payload["module_01_xg_flow"]["points"]
    shot1_pt = next(p for p in pts if p["shot_id"] == 1)
    goal_1t_pt = next(p for p in pts if p["shot_id"] == 2)
    goal_2t_pt = next(p for p in pts if p["shot_id"] == 3)

    assert shot1_pt["minute_is_estimated"] is True
    assert goal_1t_pt["minute_is_estimated"] is False
    assert goal_1t_pt["minute"] == 45
    assert goal_1t_pt["added_time"] == 3
    assert 45.0 < goal_1t_pt["effective_minute"] < 46.0

    assert goal_2t_pt["minute_is_estimated"] is False
    assert goal_2t_pt["minute"] == 94
    assert goal_2t_pt["added_time"] == 4
    assert goal_2t_pt["effective_minute"] == 94.0


def test_sheet01_density_excludes_defensive_actions_and_pass_end_double_count():
    """
    Verify _compute_opponent_half_density_grids counts ONLY in-possession origins
    (pass start, carry start, dribble, valid shot) and excludes defensive actions and pass ends.
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4002, 10, 20, '2026-08-15T20:00:00', 4, 0, 0, 'played', 88529, NULL)"
    )
    cur.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (4002, 3, 10, 90, 'FWD')")
    # 1 completed pass (start at x=60, end at x=85) -> should count ONCE (at origin)
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (4002, 3, 60.0, 50.0, 85.0, 50.0, 1)")
    # 3 defensive actions (clearances/tackles) -> MUST BE EXCLUDED!
    cur.executemany(
        "INSERT INTO player_defensive_actions (match_id, player_id, x, y, action_type, is_home) VALUES (4002, 3, ?, ?, ?, 1)",
        [(15.0, 50.0, "clearance"), (20.0, 45.0, "tackle"), (25.0, 55.0, "interception")],
    )
    conn.commit()

    shots = [
        {"team_id": 10, "raw_x": 88.0, "x": 88.0, "y": 50.0},
        {"team_id": 10, "raw_x": None, "x": None, "y": None},  # NULL-coord shot ignored
    ]
    home_d, _ = _compute_opponent_half_density_grids(
        conn.cursor(), match_id=4002, home_id=10, away_id=20, processed_shots=shots
    )
    conn.close()

    assert home_d is not None
    assert home_d["density_methodology"] == "in_possession_origins_only"
    # Exactly 1 pass origin + 1 valid shot = 2 (NOT 6 with pass end + 3 defensive actions)
    assert home_d["total_actions"] == 2


# ==============================================================================
# SHEET 02 TESTS
# ==============================================================================


def test_sheet02_passing_shape_left_right_orientation_and_cross_rule():
    """
    Verify:
    - Opta y=100=Left -> pass from y=50 to y=80 goes to 90 deg (sector 4 LEFT).
    - Opta y=0=Right -> pass from y=50 to y=20 goes to 270 deg (sector 12 RIGHT).
    - Long diagonal from own half (x_start=35, y_start=10 -> 88, 50) is classified as 'pass', NOT 'cross'.
    - BoxEntriesModule exposes coordinate_convention='opta_y100_left'.
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4003, 10, 20, '2026-08-20T20:00:00', 5, 0, 0, 'played', 88529, NULL)"
    )
    cur.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (4003, 3, 10, 90, 'MID')")
    cur.executemany(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (4003, 3, ?, ?, ?, ?, 1)",
        [
            (50.0, 50.0, 50.0, 80.0),  # Toward LEFT (y=100) -> 90 deg (sector 4)
            (50.0, 50.0, 50.0, 20.0),  # Toward RIGHT (y=0) -> 270 deg (sector 12)
            (35.0, 10.0, 88.0, 50.0),  # Own-half long pass into box -> 'pass' (x_start < 60)
            (72.0, 90.0, 88.0, 50.0),  # Attacking wide cross into box -> 'cross' (x_start >= 60)
        ],
    )
    conn.commit()

    data = _build_sheet_02_buildup(conn, match_id=4003)
    conn.close()

    validated = MatchSheet02Response(**data)
    assert validated.module_01_home_passing_shape.has_passing_data is True
    assert validated.module_02_away_passing_shape.has_passing_data is False

    sectors = data["module_01_home_passing_shape"]["sectors"]
    assert sectors[4]["angle_deg"] == 90.0 and sectors[4]["pass_count"] == 1
    assert sectors[12]["angle_deg"] == 270.0 and sectors[12]["pass_count"] == 1

    m03 = data["module_03_home_box_entries"]
    assert m03["coordinate_convention"] == "opta_y100_left"
    assert m03["density_coordinate_convention"] == "svg_y0_left"
    entry_types = sorted(e["entry_type"] for e in m03["entries"])
    assert entry_types == ["cross", "pass"]


def test_sheet02_no_progressive_carries_fallback_and_unclamped_stages():
    """
    Verify:
    1. When player_ball_carries is empty and tmm.progressive_carries=18, KPI 4 does NOT add 18;
       carries_into_box is None.
    2. When no raw passes/carries and no tmm pass data exist, KPIs return None (not 50.0 or 0).
    3. Module 05 has NO 'possessions' stage and NO forced clamping even when box shots > box entries.
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4004, 10, 20, '2026-08-22T20:00:00', 6, 2, 0, 'played', 88529, NULL)"
    )
    cur.execute("INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, position) VALUES (4004, 3, 10, 90, 'FWD')")
    # Only 1 pass into box, 0 carries, but tmm.progressive_carries = 18!
    cur.execute("INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) VALUES (4004, 3, 75.0, 50.0, 88.0, 50.0, 1)")
    cur.execute(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament, passes_total, passes_into_box, progressive_carries) VALUES (4004, 10, 1, 'Clausura', 300, 1, 18)"
    )
    # 3 shots inside box (> 1 box entry, e.g. rebounds/corners) -> must NOT be clamped to 1!
    cur.executemany(
        "INSERT INTO player_shots (shot_id, player_id, match_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m) VALUES (?, 3, 4004, 1, ?, 'corner', 'head', ?, ?, ?)",
        [
            (101, "goal", 8.0, 50.0, 8.5),
            (102, "save", 12.0, 45.0, 12.5),
            (103, "miss", 14.0, 75.0, 22.0),  # Inside rectangular box corner (dist > 16.5m!)
        ],
    )
    conn.commit()

    data = _build_sheet_02_buildup(conn, match_id=4004)
    assert data["kpis"]["box_entries"]["home"] == 1  # NOT 19!
    assert data["kpis"]["home"]["carries_into_box"] is None
    assert data["kpis"]["home"]["box_entries_source"] == "passes_only"

    m05 = data["module_05_nested_possession_stages"]
    assert m05["methodology"] == "independent_event_counts"
    assert m05["is_nested_possession"] is False
    by_key = {s["key"]: s for s in m05["stages"]}
    assert "possessions" not in by_key
    assert by_key["then_box"]["home_val"] == 1
    assert by_key["then_shot"]["home_val"] == 3  # Unclamped & includes box corner shot!
    assert by_key["on_target"]["home_val"] == 2

    # Match with zero tracking and zero tmm passes -> all 4 KPIs must be None (no 50.0% tilt)
    cur.execute("INSERT INTO matches VALUES (4005, 10, 20, '2026-08-25T20:00:00', 7, 0, 0, 'played', 88529, NULL)")
    conn.commit()
    empty_s2 = _build_sheet_02_buildup(conn, match_id=4005)
    conn.close()

    assert empty_s2["kpis"]["field_tilt"] == {"home": None, "away": None}
    assert empty_s2["kpis"]["progressive_passes"] == {"home": None, "away": None}
    assert empty_s2["kpis"]["line_breaking_passes"] == {"home": None, "away": None}
    assert empty_s2["kpis"]["box_entries"] == {"home": None, "away": None}
    assert empty_s2["module_01_home_passing_shape"]["has_passing_data"] is False


# ==============================================================================
# SHEET 03 TESTS
# ==============================================================================


def test_sheet03_http_200_null_preservation_and_no_42_slash_0():
    """
    Verify:
    1. HTTP GET /api/matches/{id}/sheet-03-datahub returns HTTP 200 (never 500) when fouls_source is None.
    2. Missing Flashscore/Sofascore fields return None (never 0, 0.0, 50.0%, or "0/0").
    3. When Sofascore has final_third_passes_for=42 and crosses_completed=6 while Flashscore is absent,
       passes_final_third & crosses_breakdown return "42" / "6" (never "42/0" or "6/0").
    4. HalfPeriodStats preserves None when match_period_stats is missing (no 50.0% / 0 coercion).
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4010, 10, 20, '2026-08-28T20:00:00', 8, 1, 0, 'played', 88529, 50)"
    )
    cur.executemany(
        "INSERT INTO team_match_metrics (match_id, team_id, is_home, tournament, final_third_passes_for, crosses_completed, shot_dist_sum_for, shot_dist_count_for) VALUES (?, ?, ?, 'Clausura', ?, ?, ?, ?)",
        [(4010, 10, 1, 42, 6, 0.0, 0), (4010, 20, 0, 28, 3, None, None)],
    )
    conn.commit()

    def _override_db():
        yield conn

    app.dependency_overrides[get_db] = _override_db
    try:
        resp = client.get("/api/matches/4010/sheet-03-datahub")
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["fouls_source"] is None

    all_rows = {
        r["key"]: r
        for r in data["attack_metrics"] + data["passing_metrics"] + data["defense_metrics"] + data["discipline_metrics"]
    }
    assert all_rows["fouls"]["home_val"] is None and all_rows["fouls"]["away_val"] is None
    assert all_rows["xg_flashscore"]["home_val"] is None
    assert all_rows["xgot"]["home_val"] is None
    assert all_rows["avg_shot_distance"]["home_val"] is None and all_rows["avg_shot_distance"]["away_val"] is None
    assert all_rows["possession"]["home_val"] is None and all_rows["possession"]["away_val"] is None
    assert all_rows["big_chances_breakdown"]["home_val"] is None
    assert all_rows["long_balls_breakdown"]["home_val"] is None
    assert all_rows["tackles_breakdown"]["home_val"] is None
    assert all_rows["saves"]["home_val"] is None and all_rows["saves"]["away_val"] is None
    assert all_rows["goals_prevented"]["home_val"] is None

    # No "42/0" or "6/0"
    assert all_rows["passes_final_third"]["home_val"] == "42"
    assert all_rows["passes_final_third"]["away_val"] == "28"
    assert all_rows["passes_final_third"]["source"] == "sofascore"
    assert all_rows["crosses_breakdown"]["home_val"] == "6"
    assert all_rows["crosses_breakdown"]["away_val"] == "3"
    assert "/0" not in data["clipboard_text"]
    assert "None" not in data["clipboard_text"]

    # HalfPeriodStats preserves None when match_period_stats is missing
    for h in data["half_period_stats"]:
        assert h["home_possession"] is None and h["away_possession"] is None
        assert h["home_goals"] is None and h["away_goals"] is None

    assert data["referee"]["is_small_sample"] is True
    assert data["referee"]["small_sample_threshold"] == 10


def test_sheet03_goal_period_order_score_and_dynamic_game_state():
    """
    Verify:
    - 48' 1T goal sorts BEFORE 46' 2T goal (period ASC, minute ASC).
    - GoalIncident.score is serialized in HTTP JSON ("1-0", "1-1", "2-1").
    - 94' 2T goal extends Game State total_duration_minutes to 94 (never > 100%).
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4011, 10, 20, '2026-08-29T20:00:00', 8, 2, 1, 'played', 88529, NULL)"
    )
    cur.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) VALUES (?, ?, ?, ?, ?, 0, 'regular')",
        [
            (4011, 20, "Delantero Visita", 46, "2T"),
            (4011, 10, "Delantero Local", 48, "1T"),
            (4011, 10, "Delantero Local", 94, "2T"),
        ],
    )
    conn.commit()

    def _override_db():
        yield conn

    app.dependency_overrides[get_db] = _override_db
    try:
        resp = client.get("/api/matches/4011/sheet-03-datahub")
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()

    assert resp.status_code == 200
    data = resp.json()
    goals = data["goals_chronology"]
    assert [(g["period"], g["minute_display"], g["score"]) for g in goals] == [
        ("1T", "45+3'", "1-0"),
        ("2T", "46'", "1-1"),
        ("2T", "90+4'", "2-1"),
    ]

    gs = data["game_state"]
    assert gs["total_duration_minutes"] == 94
    assert gs["lead_minutes"] + gs["draw_minutes"] + gs["trail_minutes"] == 94
    assert gs["lead_pct"] <= 100.0 and gs["draw_pct"] <= 100.0 and gs["trail_pct"] <= 100.0
    assert abs((gs["lead_pct"] + gs["draw_pct"] + gs["trail_pct"]) - 100.0) <= 0.2


def test_sheet03_subs_from_incidents_gk_attribution_and_option_b_saves():
    """
    Verify:
    - subbed_in_minute comes from match_substitution_incidents (including extra_minute),
      and returns None when absent (never max(0, 90 - mins)).
    - GK substitution splits saves (each GK keeps own pms.saves) and goals_conceded by interval.
    - Option B symmetric saves: when FS saves is NULL, defense_metrics.saves sums active GK pms.saves
      with source='sofascore' (including multi-GK sum 1+4=5).
    """
    conn = _create_full_memory_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO matches VALUES (4012, 10, 20, '2026-08-30T20:00:00', 9, 1, 2, 'played', 88529, NULL)"
    )
    # Home: Starter GK (1) played 10' with 1 save, Sub GK (2) played 80' with 4 saves, Sub FWD (4) without sub incident!
    # Away: Single GK (5) played 90' with 3 saves
    cur.executemany(
        "INSERT INTO player_match_stats (match_id, player_id, team_id, minutes_played, was_substitute, position, saves) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (4012, 1, 10, 10, 0, "GK", 1),
            (4012, 2, 10, 80, 1, "GK", 4),
            (4012, 4, 10, 20, 1, "FWD", None),
            (4012, 5, 20, 90, 0, "GK", 3),
        ],
    )
    cur.execute(
        "INSERT INTO match_substitution_incidents (match_id, team_id, player_in_id, player_in_name, player_out_id, player_out_name, minute, extra_minute) "
        "VALUES (4012, 10, 2, 'Arquero Suplente', 1, 'Arquero Titular', 10, 0)"
    )
    # Away scored at 5' (vs Starter GK) and 75' (vs Sub GK)
    cur.executemany(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) VALUES (?, ?, ?, ?, ?, 0, 'regular')",
        [
            (4012, 20, "Delantero Visita", 5, "1T"),
            (4012, 20, "Delantero Visita", 75, "2T"),
            (4012, 10, "Delantero Local", 60, "2T"),
        ],
    )
    conn.commit()

    data = build_match_sheet_03_datahub(conn, match_id=4012)
    conn.close()

    validated = MatchSheet03DataHubResponse(**data)
    home_by_id = {p.player_id: p for p in validated.home_players}

    assert home_by_id[1].saves == 1
    assert home_by_id[1].goals_conceded == 1  # Only goal at 5'
    assert home_by_id[2].saves == 4
    assert home_by_id[2].goals_conceded == 1  # Only goal at 75'
    assert home_by_id[2].subbed_in_minute == 10
    assert home_by_id[2].replaced_player_name == "Arquero Titular"
    # Sub without incident must NOT be fabricated as 90 - 20 = 70
    assert home_by_id[4].subbed_in_minute is None

    # Option B symmetric saves fallback from GK pms.saves (1 + 4 = 5 vs 3)
    saves_row = next(r for r in data["defense_metrics"] if r["key"] == "saves")
    assert saves_row["home_val"] == 5
    assert saves_row["away_val"] == 3
    assert saves_row["source"] == "sofascore"


def test_stadium_campeones_del_36_altitude_unified():
    """Alianza Atlético (2307) and Atlético Grau (282538) share Estadio Campeones del 36 at 60m."""
    s_aa = get_stadium_info(2307)
    s_grau = get_stadium_info(282538)
    assert s_aa["stadium"] == s_grau["stadium"] == "Estadio Campeones del 36"
    assert s_aa["altitude"] == s_grau["altitude"] == 60


# ==============================================================================
# REAL liga1.db READ-ONLY INTEGRATION CHECKS
# ==============================================================================


def test_real_db_cross_sheet_parity_and_edge_matches():
    """
    Read-only verification on real Liga 1 2026 matches in liga1.db:
    - 16280844: Sheet 01 and Sheet 02 box_entries match (20 vs 12); GoalIncident.score serialized.
    - 15445910: Missing Flashscore ALL -> no "/0", no fake 0.0 xGOT, Option B Sofascore saves.
    - 16281112: Zero passes/carries -> Sheet 02 KPIs are None, Module 05 preserves unclamped box shots.
    - 15929228: GK sub at 8' -> starter (1 save, 0 conceded), sub (4 saves, 2 conceded), Option B saves=5 vs 2.
    - 16280804: GK sub without sub incident -> goals_conceded is None for both GKs, saves 1 & 4.
    """
    if not os.path.exists("liga1.db"):
        pytest.skip("liga1.db not available")

    conn = sqlite3.connect("file:liga1.db?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    # 1. Cross-sheet box_entries parity on 16280844
    s1 = _build_sheet_01_chances(conn, 16280844)
    s2 = _build_sheet_02_buildup(conn, 16280844)
    assert s1["module_02_chance_balance"]["home"]["box_entries"] == s2["kpis"]["box_entries"]["home"] == 20
    assert s1["module_02_chance_balance"]["away"]["box_entries"] == s2["kpis"]["box_entries"]["away"] == 12

    # 2. Missing Flashscore ALL (15445910)
    s3_no_fs = build_match_sheet_03_datahub(conn, 15445910)
    v_no_fs = MatchSheet03DataHubResponse(**s3_no_fs)
    rows_no_fs = {
        r.key: r
        for r in v_no_fs.attack_metrics + v_no_fs.passing_metrics + v_no_fs.defense_metrics + v_no_fs.discipline_metrics
    }
    assert rows_no_fs["xgot"].home_val is None
    assert rows_no_fs["xg_flashscore"].home_val is None
    assert "/0" not in str(rows_no_fs["passes_final_third"].home_val)
    assert "/0" not in str(rows_no_fs["crosses_breakdown"].home_val)
    assert rows_no_fs["saves"].source == "sofascore"
    assert rows_no_fs["saves"].home_val is not None

    # 3. Zero-pass match (16281112)
    s2_zero = _build_sheet_02_buildup(conn, 16281112)
    MatchSheet02Response(**s2_zero)
    assert s2_zero["kpis"]["field_tilt"] == {"home": None, "away": None}
    assert s2_zero["kpis"]["box_entries"] == {"home": None, "away": None}
    assert s2_zero["module_01_home_passing_shape"]["has_passing_data"] is False
    stage_keys = [s["key"] for s in s2_zero["module_05_nested_possession_stages"]["stages"]]
    assert stage_keys == ["then_shot", "on_target"]
    assert s2_zero["module_05_nested_possession_stages"]["stages"][0]["home_val"] > 0

    # 4. GK sub WITH incident (15929228, sub at 8', goals conceded at 69' & 90')
    s3_gk1 = build_match_sheet_03_datahub(conn, 15929228)
    v_gk1 = MatchSheet03DataHubResponse(**s3_gk1)
    h_gks = {p.player_id: p for p in v_gk1.home_players if p.player_id in (876932, 924765)}
    assert h_gks[876932].saves == 1 and h_gks[876932].goals_conceded == 0
    assert h_gks[924765].saves == 4 and h_gks[924765].goals_conceded == 2
    assert h_gks[924765].subbed_in_minute == 8
    saves_gk1 = next(r for r in v_gk1.defense_metrics if r.key == "saves")
    assert saves_gk1.home_val == 5 and saves_gk1.away_val == 2 and saves_gk1.source == "sofascore"

    # 5. GK sub WITHOUT incident (16280804, away team 63760) -> goals_conceded is None
    s3_gk2 = build_match_sheet_03_datahub(conn, 16280804)
    v_gk2 = MatchSheet03DataHubResponse(**s3_gk2)
    a_gks = {p.player_id: p for p in v_gk2.away_players if p.player_id in (973678, 312282)}
    assert a_gks[973678].saves == 1 and a_gks[973678].goals_conceded is None
    assert a_gks[312282].saves == 4 and a_gks[312282].goals_conceded is None

    conn.close()
