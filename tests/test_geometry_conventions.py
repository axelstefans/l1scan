"""
Synthetic in-memory unit tests safeguarding spatial coordinate conventions across
team_repo (`get_team_attack_zones`, `_get_team_shot_map_impl`) and matches router
(`_build_sheet_01_chances`, `_build_sheet_02_buildup`, `_compute_opponent_half_density_grids`).

All tests run on isolated SQLite `:memory:` fixtures without reading `liga1.db`.
"""

import os
import sys
import sqlite3

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.repositories import team_repo
from api.routers.matches import (
    _build_sheet_01_chances,
    _build_sheet_02_buildup,
    _compute_opponent_half_density_grids,
)


def _create_synthetic_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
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

        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            home_team_id INTEGER,
            away_team_id INTEGER,
            match_date TEXT,
            round INTEGER,
            home_score INTEGER,
            away_score INTEGER,
            status TEXT,
            season_id INTEGER
        );

        CREATE TABLE player_match_stats (
            match_id INTEGER,
            player_id INTEGER,
            team_id INTEGER,
            minutes_played INTEGER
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
            xg_for REAL,
            npxg_for REAL,
            passes_total INTEGER,
            passes_completed INTEGER,
            final_third_passes_for INTEGER,
            final_third_passes_against INTEGER,
            passes_into_box INTEGER,
            progressive_passes INTEGER,
            progressive_carries INTEGER
        );

        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            team_id INTEGER,
            period TEXT,
            xg REAL,
            xgot REAL,
            big_chances INTEGER
        );

        CREATE TABLE player_shots (
            shot_id INTEGER PRIMARY KEY,
            player_id INTEGER,
            match_id INTEGER,
            season_id INTEGER,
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

        CREATE TABLE player_passes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_successful INTEGER,
            created_at TEXT DEFAULT ''
        );

        CREATE TABLE player_ball_carries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            player_id INTEGER,
            season_id INTEGER,
            x_start REAL,
            y_start REAL,
            x_end REAL,
            y_end REAL,
            is_home INTEGER,
            created_at TEXT DEFAULT ''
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

        INSERT INTO teams VALUES (10, 'Club Local', 'LOC', 'https://example.com/10.png', '#112233');
        INSERT INTO teams VALUES (20, 'Club Visita', 'VIS', 'https://example.com/20.png', '#445566');

        INSERT INTO players VALUES (101, 'Lateral Izquierdo', 3);
        INSERT INTO players VALUES (102, 'Lateral Derecho', 2);
        INSERT INTO players VALUES (201, 'Delantero Visita', 9);

        INSERT INTO matches VALUES (9001, 10, 20, '2026-08-15T20:00:00', 7, 1, 0, 'played', 88529);

        INSERT INTO player_match_stats VALUES (9001, 101, 10, 90);
        INSERT INTO player_match_stats VALUES (9001, 102, 10, 90);
        INSERT INTO player_match_stats VALUES (9001, 201, 20, 90);
        """
    )
    conn.commit()
    return conn


def test_attack_zones_multitable_left_right_polarity():
    """
    Opta/Sofascore passes/carries/dribbles use y=100=Left, y=0=Right, whereas
    player_shots uses coord_y=0=Left, coord_y=100=Right.
    All actions, threat_xg and top_players of the left-flank player must land in
    `left_flank`, and those of the right-flank player in `right_flank`.
    """
    conn = _create_synthetic_db()
    cur = conn.cursor()

    # Left-flank player (101):
    # - pass into final third: y_start = 90.0 (Left)
    # - carry into penalty box: y_start = 88.0 (Left) -> ends inside box (86, 70)
    # - dribble in final third: y = 92.0 (Left)
    # - shot from left flank: coord_x = 12.0, coord_y = 10.0 (Left), xg = 0.35
    cur.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) "
        "VALUES (9001, 101, 55.0, 90.0, 75.0, 85.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home) "
        "VALUES (9001, 101, 88529, 60.0, 88.0, 86.0, 70.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_dribbles (match_id, player_id, x, y, is_successful) "
        "VALUES (9001, 101, 75.0, 92.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m) "
        "VALUES (5001, 101, 9001, 88529, 1, 'goal', 'regular', 'left-foot', 12.0, 10.0, 29.9)"
    )
    cur.execute("INSERT INTO player_shots_xg VALUES (5001, 0.35)")

    # Right-flank player (102):
    # - pass into final third: y_start = 10.0 (Right)
    # - carry into penalty box: y_start = 12.0 (Right) -> ends inside box (86, 30)
    # - dribble in final third: y = 8.0 (Right)
    # - shot from right flank: coord_x = 12.0, coord_y = 90.0 (Right), xg = 0.25
    cur.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) "
        "VALUES (9001, 102, 55.0, 10.0, 75.0, 15.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home) "
        "VALUES (9001, 102, 88529, 60.0, 12.0, 86.0, 30.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_dribbles (match_id, player_id, x, y, is_successful) "
        "VALUES (9001, 102, 75.0, 8.0, 1)"
    )
    cur.execute(
        "INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m) "
        "VALUES (5002, 102, 9001, 88529, 1, 'save', 'regular', 'right-foot', 12.0, 90.0, 29.9)"
    )
    cur.execute("INSERT INTO player_shots_xg VALUES (5002, 0.25)")
    conn.commit()

    res = team_repo.get_team_attack_zones(conn, team_id=10, tournament="all", mode="for")
    assert res is not None
    by_ch = {c["channel_id"]: c for c in res["channels"]}

    left = by_ch["left_flank"]
    left_hs = by_ch["left_half_space"]
    # Pass enters final third in left_flank (y_end=85 -> 100-y=15);
    # Carry enters final third in left_half_space (y_end=70 -> 100-y=30) and infiltrates box from left_flank (y_start=88)
    assert left["entries_count"] == 1
    assert left_hs["entries_count"] == 1
    assert left["box_infiltrations"] == 1
    assert left["threat_xg"] == 0.35
    assert left["top_players"] == [{"name": "Lateral Izquierdo", "actions_count": 3}]

    right = by_ch["right_flank"]
    right_hs = by_ch["right_half_space"]
    assert right["entries_count"] == 1
    assert right_hs["entries_count"] == 1
    assert right["box_infiltrations"] == 1
    assert right["threat_xg"] == 0.25
    assert right["top_players"] == [{"name": "Lateral Derecho", "actions_count": 3}]

    assert by_ch["center"]["entries_count"] == 0
    assert by_ch["center"]["threat_xg"] == 0.0
    assert by_ch["center"]["top_players"] == []

    assert res["most_dangerous_channel"] == "left_flank"
    conn.close()


def test_shot_map_and_sheet01_scale_0_100_and_own_half_crossing():
    """
    Verify 100.0 - coord_x (without erroneous /105.0) in both `_get_team_shot_map_impl`
    and `_build_sheet_01_chances`:
    - Penalty (coord_x=11.5, coord_y=50.0) -> norm_x == 88.5, norm_y == 50.0 (not 89.0).
    - Own-half shot (coord_x=51.0, coord_y=40.0) -> raw_norm_x == 49.0 and from_own_half == True
      (previously 51.4 and False under /105.0).
    """
    conn = _create_synthetic_db()
    cur = conn.cursor()

    cur.executemany(
        "INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, distance_m) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (6001, 101, 9001, 88529, 1, "goal", "penalty", "right-foot", 11.5, 50.0, 12.076),
            (6002, 201, 9001, 88529, 0, "miss", "regular", "right-foot", 51.0, 40.0, 53.98),
        ],
    )
    cur.executemany(
        "INSERT INTO player_shots_xg VALUES (?, ?)",
        [(6001, 0.79), (6002, 0.01)],
    )
    cur.execute(
        "INSERT INTO match_goal_incidents (match_id, team_id, player_name, minute, period, is_corner_origin, incident_type) "
        "VALUES (9001, 10, 'Lateral Izquierdo', 33, '1T', 0, 'penalty')"
    )
    conn.commit()

    # 1. team_repo._get_team_shot_map_impl
    sm_home = team_repo.get_team_shot_map(conn, team_id=10, tournament="all", mode="for")
    assert sm_home is not None and len(sm_home["shots"]) == 1
    assert sm_home["shots"][0]["x"] == 88.5
    assert sm_home["shots"][0]["y"] == 50.0

    sm_away = team_repo.get_team_shot_map(conn, team_id=20, tournament="all", mode="for")
    assert sm_away is not None and len(sm_away["shots"]) == 1
    assert sm_away["shots"][0]["x"] == 49.0
    assert sm_away["shots"][0]["y"] == 40.0

    # 2. matches._build_sheet_01_chances
    sheet01 = _build_sheet_01_chances(conn, match_id=9001)
    h_shot = sheet01["module_03_home_shots"]["shots"][0]
    assert h_shot["raw_x"] == 88.5
    assert h_shot["x"] == 88.5
    assert h_shot["y"] == 50.0
    assert h_shot["from_own_half"] is False

    a_shot = sheet01["module_04_away_shots"]["shots"][0]
    assert a_shot["raw_x"] == 49.0
    assert a_shot["x"] == 50.0
    assert a_shot["y"] == 40.0
    assert a_shot["from_own_half"] is True
    assert sheet01["module_04_away_shots"]["own_half_shots_count"] == 1
    conn.close()


def test_sheet02_entry_origin_lane_and_sheet01_density_underlay_alignment():
    """
    1. Sheet 02 `module_06_entry_origin_lane`:
       - box entry with y_start=85.0 -> 'left'
       - box entry with y_start=15.0 -> 'right'
       - box entry with y_start=50.0 -> 'centre'
    2. Sheet 01 density underlay (`_compute_opponent_half_density_grids`):
       - left-flank pass (y_start=90.0, y_end=90.0) and left-flank shot (coord_y=10.0)
         must BOTH project to y = 10.0 (top/left row 0: y_min=0.0..y_max=14.3), with 0
         counts in bottom/right row 6.
    """
    conn = _create_synthetic_db()
    cur = conn.cursor()

    # Home box entries: 1 left (y_start=85), 1 centre (y_start=50), 2 right (y_start=15)
    cur.executemany(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (9001, 101, 75.0, 85.0, 88.0, 65.0, 1),  # Left origin
            (9001, 101, 75.0, 50.0, 88.0, 50.0, 1),  # Centre origin
            (9001, 102, 75.0, 15.0, 88.0, 35.0, 1),  # Right origin
            (9001, 102, 72.0, 15.0, 87.0, 30.0, 1),  # Right origin
        ],
    )
    conn.commit()

    sheet02 = _build_sheet_02_buildup(conn, match_id=9001)
    lanes = {lane["key"]: lane for lane in sheet02["module_06_entry_origin_lane"]["lanes"]}
    assert lanes["left"]["home_val"] == 1
    assert lanes["centre"]["home_val"] == 1
    assert lanes["right"]["home_val"] == 2
    conn.close()

    # Isolated density underlay check: left-flank pass (y=90.0) + left-flank shot (coord_y=10.0)
    conn2 = _create_synthetic_db()
    cur2 = conn2.cursor()
    cur2.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful) "
        "VALUES (9001, 101, 75.0, 90.0, 85.0, 90.0, 1)"
    )
    conn2.commit()

    # Shot on left flank: coord_x=15.0 -> raw_x=85.0, coord_y=10.0 -> y=10.0
    processed_shots = [{"team_id": 10, "raw_x": 85.0, "x": 85.0, "y": 10.0}]
    home_density, _ = _compute_opponent_half_density_grids(
        conn2.cursor(), match_id=9001, home_id=10, away_id=20, processed_shots=processed_shots
    )
    assert home_density is not None
    assert home_density["density_methodology"] == "in_possession_origins_only"
    # 1 pass origin (no pass-end double count) + 1 shot = 2 points, ALL at y = 10.0 -> row 0 (0..14.3), 0 in row 6 (85.7..100)
    assert home_density["total_actions"] == 2
    row0_sum = sum(home_density["grid"][0])
    row6_sum = sum(home_density["grid"][6])
    assert row0_sum == 2, f"Expected all 2 left-flank points in top/left row 0, got grid={home_density['grid']}"
    assert row6_sum == 0, f"Expected 0 points in bottom/right row 6, got grid={home_density['grid']}"
    conn2.close()
