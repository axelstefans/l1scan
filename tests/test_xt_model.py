import os
import sqlite3
import sys
from unittest.mock import patch
import numpy as np
import pytest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scraper.db import get_connection, run_migrations
from scraper.sources.team_metrics import recompute_all_team_metrics
from scraper.sources.xt_model import compute_geometric_shot_prior
from scraper.sources.xt_aggregation import (
    GRID_COLS,
    GRID_ROWS,
    MODEL_VERSION,
    NUM_CELLS,
    aggregate_player_season_xt,
    align_shot_coords,
    cell_to_flat_idx,
    compute_and_store_xt,
    compute_p90,
    compute_shot_values_eb,
    coord_to_cell,
    is_corner_g1,
    solve_xt_linear,
    solve_xt_system,
    solve_xt_value_iteration,
)

MIGRATIONS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "migrations")
)


@pytest.fixture
def synth_db(tmp_path):
    """Creates a migrated temporary SQLite database seeded with base teams and matches."""
    db_file = tmp_path / "test_xt_model.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)

    # Seed teams
    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) VALUES (?, ?, ?, 'PE', '2026-01-01T00:00:00')",
        [
            (1, "Club Alpha", "ALP"),
            (2, "Club Beta", "BET"),
        ],
    )

    # Seed players (note: player 103 is intentionally NOT in `players` to test no-FK + fallback team_id)
    conn.executemany(
        "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) VALUES (?, ?, ?, 'M', 'Midfielder', '2026-01-01T00:00:00')",
        [
            (101, 1, "Alpha Creator"),
            (102, 1, "Alpha Silent"),
            (104, 2, "Transferred Mid"),  # Currently at team 2 in players table
        ],
    )

    # Seed matches:
    # - match 1001: 2026 played match WITH spatial coverage
    # - match 1002: 2026 played match WITH spatial coverage (for transfer test)
    # - match 16281112: 2026 played match WITHOUT spatial coverage
    # - match 900: 2025 historical played match (for historical EB shots)
    conn.executemany(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'played', ?, '2026-01-01T00:00:00')
        """,
        [
            (900, 1, 2, "2025-05-10", 10, 1, 0, 70000),
            (1001, 1, 2, "2026-03-01", 1, 2, 1, 88529),
            (1002, 2, 1, "2026-03-08", 2, 1, 1, 88529),
            (16281112, 1, 2, "2026-03-15", 3, 0, 0, 88529),
        ],
    )

    # Seed team_match_metrics rows for 2026 matches using standard team_metrics builder
    recompute_all_team_metrics(conn, season_id=88529)
    yield conn
    conn.close()


def test_1_shot_rotation_180_and_boundary_clipping():
    """1. Rotación 180° de tiros (10,20 → 90,80), bordes exactos (0, 100) y rechazo None fuera de [0, 100]."""
    x_al, y_al = align_shot_coords(10.0, 20.0)
    assert x_al == pytest.approx(90.0)
    assert y_al == pytest.approx(80.0)
    assert coord_to_cell(x_al, y_al) == (10, 6)

    # Exact boundaries 0 and 100 remain valid; out-of-range coordinates return None (no silent clipping)
    assert coord_to_cell(0.0, 0.0) == (0, 0)
    assert coord_to_cell(100.0, 100.0) == (11, 7)
    assert coord_to_cell(-2.0, -5.0) is None
    assert coord_to_cell(102.0, 105.0) is None


def test_2_and_3_g1_corner_exclusion_and_carry_deduplication(synth_db):
    """2 & 3. Exclusión de esquinas G1 en pases y conducciones + deduplicación de conducciones."""
    assert is_corner_g1(0.5, 0.5) is True
    assert is_corner_g1(99.5, 99.2) is True
    assert is_corner_g1(99.0, 1.0) is True
    assert is_corner_g1(1.0, 99.0) is True
    # Sideline non-corner (G2) or open-play interior must NOT be excluded
    assert is_corner_g1(50.0, 0.5) is False
    assert is_corner_g1(99.5, 50.0) is False

    # Seed player_match_stats for match 1001
    synth_db.execute(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (101, 1001, 1, 90, '2026-03-01')"
    )

    # Insert 1 corner pass (G1, should be excluded), 1 open-play succ pass + 1 fail pass from (6, 4), and 1 fail pass from (5, 4)
    synth_db.executemany(
        """
        INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        [
            (1001, 101, 99.5, 99.5, 92.0, 50.0, 1),  # G1 corner -> excluded
            (1001, 101, 55.0, 55.0, 95.0, 55.0, 1),  # Open play succ (6, 4) -> (11, 4)
            (1001, 101, 55.0, 55.0, 60.0, 55.0, 0),  # Open play fail in (6, 4) so Q < 1
            (1001, 101, 45.0, 55.0, 50.0, 55.0, 0),  # Open play fail in (5, 4) so Q < 1
        ],
    )

    # Insert duplicate ball carries + 1 G1 corner carry (INSERT OR IGNORE respects Migration 030 UNIQUE index)
    synth_db.executemany(
        """
        INSERT OR IGNORE INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home, created_at)
        VALUES (?, ?, 88529, ?, ?, ?, ?, 1, '2026-03-01')
        """,
        [
            (1001, 101, 45.0, 55.0, 95.0, 55.0),  # (5, 4) -> (11, 4)
            (1001, 101, 45.0, 55.0, 95.0, 55.0),  # Exact duplicate -> must be deduplicated!
            (1001, 101, 0.5, 99.5, 20.0, 80.0),   # G1 corner carry -> excluded
        ],
    )

    # Add a shot in cell (11, 4) (raw coord_x=5, coord_y=45 -> aligned x=95, y=55)
    synth_db.execute(
        """
        INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
        VALUES (501, 101, 1001, 88529, 1, 'goal', 'regular', 'right-foot', 5.0, 45.0, '2026-03-01')
        """
    )
    synth_db.execute(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (501, 0.30, 'v1.0', '2026-03-01')"
    )
    synth_db.commit()

    compute_and_store_xt(synth_db, season_id=88529)

    # Corner cells (11, 7) and (0, 7) must have 0 move_succ_count
    c_11_7 = synth_db.execute(
        "SELECT move_succ_count FROM xt_grid_cells WHERE season_id = 88529 AND col_idx = 11 AND row_idx = 7"
    ).fetchone()
    c_0_7 = synth_db.execute(
        "SELECT move_succ_count FROM xt_grid_cells WHERE season_id = 88529 AND col_idx = 0 AND row_idx = 7"
    ).fetchone()
    assert c_11_7["move_succ_count"] == 0
    assert c_0_7["move_succ_count"] == 0

    # Carry start cell (5, 4) must have move_succ_count == 1 (deduplicated from 2 identical rows)
    c_5_4 = synth_db.execute(
        "SELECT move_succ_count FROM xt_grid_cells WHERE season_id = 88529 AND col_idx = 5 AND row_idx = 4"
    ).fetchone()
    assert c_5_4["move_succ_count"] == 1

    pmx = synth_db.execute(
        "SELECT prog_xt_passes, prog_xt_carries FROM player_match_xt WHERE match_id = 1001 AND player_id = 101"
    ).fetchone()
    assert pmx["prog_xt_passes"] == 1
    assert pmx["prog_xt_carries"] == 1


def test_4_empirical_bayes_shrinkage():
    """4. Shrinkage geométrico (v1.1-xt): con n_z = 0 → V_shot = mu_geom(c, r), simétrico y sin inflación en banderines."""
    counts = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    xg_sums = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)

    counts[11, 3] = 10
    xg_sums[11, 3] = 2.0  # cell mean 0.20
    counts[11, 4] = 10
    xg_sums[11, 4] = 4.0  # cell mean 0.40

    v_shot = compute_shot_values_eb(counts, xg_sums, m=10.0)

    # Zero-shot cells fall back to symmetric geometric prior mu_geom(c, r)
    mu_11_0 = compute_geometric_shot_prior(11, 0)
    mu_11_2 = compute_geometric_shot_prior(11, 2)
    mu_11_3 = compute_geometric_shot_prior(11, 3)
    assert v_shot[11, 0] == pytest.approx(mu_11_0)
    assert v_shot[11, 7] == pytest.approx(mu_11_0)
    assert v_shot[11, 0] < v_shot[11, 2] == pytest.approx(mu_11_2)
    assert v_shot[11, 0] < 0.05

    # Shrinkage toward cell geometric prior mu_geom(11, 3) == mu_geom(11, 4)
    assert v_shot[11, 3] == pytest.approx((2.0 + 10.0 * mu_11_3) / 20.0)
    assert v_shot[11, 4] == pytest.approx((4.0 + 10.0 * mu_11_3) / 20.0)


def test_5_and_6_xt_bounds_96_cells_monotonicity_and_solver_fallback(synth_db):
    """
    5. xt_value en [0, 1], 96 celdas, y monotonicidad hacia el arco rival en un set sintético
       donde el ataque converge a la zona de tiro.
    6. Fallback de iteración de valor da el mismo resultado que linalg.solve (tolerancia 1e-6).
    """
    synth_db.execute(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (101, 1001, 1, 90, '2026-03-01')"
    )

    # Build a synthetic chain along row 4 (y = 55.0) from col 0 to col 11:
    # In each col c in 0..10, 4 successful passes go from col c to col c+1, and 1 failed pass stays/loses ball
    pass_rows = []
    for c in range(11):
        xs = (c + 0.5) * (100.0 / 12.0)
        xe = (c + 1.5) * (100.0 / 12.0)
        for _ in range(4):
            pass_rows.append((1001, 101, xs, 55.0, xe, 55.0, 1))
        pass_rows.append((1001, 101, xs, 55.0, None, None, 0))

    synth_db.executemany(
        """
        INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        pass_rows,
    )

    # In col 11, row 4 (aligned x=95.0, y=55.0 -> raw coord_x=5.0, coord_y=45.0), insert 5 open-play shots with xG=0.40
    for s_idx in range(1, 6):
        synth_db.execute(
            """
            INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
            VALUES (?, 101, 1001, 88529, 1, 'goal', 'regular', 'right-foot', 5.0, 45.0, '2026-03-01')
            """,
            (600 + s_idx,),
        )
        synth_db.execute(
            "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (?, 0.40, 'v1.0', '2026-03-01')",
            (600 + s_idx,),
        )
    synth_db.commit()

    res = compute_and_store_xt(synth_db, season_id=88529)
    assert res["cells"] == 96

    cells = synth_db.execute(
        "SELECT col_idx, row_idx, xt_value FROM xt_grid_cells WHERE season_id = 88529 ORDER BY col_idx ASC, row_idx ASC"
    ).fetchall()
    assert len(cells) == 96
    for cell in cells:
        assert 0.0 <= cell["xt_value"] <= 1.0

    # Verify strict monotonicity along row_idx = 4 from col 0 to col 11
    row4_xt = [
        cell["xt_value"] for cell in cells if cell["row_idx"] == 4
    ]
    assert len(row4_xt) == 12
    for c in range(11):
        assert row4_xt[c] < row4_xt[c + 1], f"Expected xT(col {c}) < xT(col {c+1})"

    # Compare linear solver vs value iteration fallback on the exact same (Q, r)
    Q = np.zeros((NUM_CELLS, NUM_CELLS), dtype=float)
    r = np.zeros(NUM_CELLS, dtype=float)
    for c in range(11):
        Q[cell_to_flat_idx(c, 4), cell_to_flat_idx(c + 1, 4)] = 0.8
    r[cell_to_flat_idx(11, 4)] = 0.40

    xt_lin = solve_xt_linear(Q, r)
    xt_vi = solve_xt_value_iteration(Q, r, tol=1e-9)
    assert np.max(np.abs(xt_lin - xt_vi)) < 1e-6

    # Also test automatic fallback when solve_xt_linear raises LinAlgError
    with patch(
        "scraper.sources.xt_aggregation.solve_xt_linear",
        side_effect=np.linalg.LinAlgError("Mock singular matrix"),
    ):
        xt_fallback = solve_xt_system(Q, r, tol=1e-9)
    assert np.max(np.abs(xt_lin - xt_fallback)) < 1e-6


def test_7_zero_action_players_midseason_transfers_and_p90_floor(synth_db):
    """
    7. Jugador con minutos y sin acciones (y jugador transferido entre 2 clubes en la misma temporada)
       → fila única en player_season_xt; _p90 con piso de 90 min y 0.0 si minutes_played <= 0.
    """
    # Player 102: 45 minutes in match 1001, zero passes/carries
    # Player 104: transferred mid-season (team 1 in match 1001 for 30 min, team 2 in match 1002 for 30 min -> total 60 min < 90)
    # Player 103: NOT in `players` table, played in match 1001 (team 1) and match 1002 (team 2) -> resolves team_id=2 from latest match 1002
    synth_db.execute("PRAGMA foreign_keys = OFF")
    synth_db.executemany(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (?, ?, ?, ?, '2026-03-01')",
        [
            (102, 1001, 1, 45),
            (104, 1001, 1, 30),
            (104, 1002, 2, 30),
            (103, 1001, 1, 45),
            (103, 1002, 2, 45),
        ],
    )
    synth_db.execute("PRAGMA foreign_keys = ON")

    # Give matches 1001 and 1002 spatial coverage and progressive passes for player 104
    synth_db.executemany(
        """
        INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        [
            (1001, 104, 55.0, 55.0, 95.0, 55.0, 1),
            (1001, 104, 55.0, 55.0, 60.0, 55.0, 0),
            (1002, 104, 55.0, 55.0, 95.0, 55.0, 1),
        ],
    )
    synth_db.execute(
        """
        INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
        VALUES (701, 104, 1001, 88529, 1, 'goal', 'regular', 'right-foot', 5.0, 45.0, '2026-03-01')
        """
    )
    synth_db.execute(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (701, 0.50, 'v1.0', '2026-03-01')"
    )
    synth_db.commit()

    compute_and_store_xt(synth_db, season_id=88529)

    # 1. Player 102 (minutes > 0, zero actions) has a row with 0.0
    p102 = synth_db.execute(
        "SELECT * FROM player_season_xt WHERE player_id = 102 AND season_id = 88529"
    ).fetchone()
    assert p102 is not None
    assert p102["minutes_played"] == 45
    assert p102["xt_total_pos"] == 0.0
    assert p102["xt_total_pos_p90"] == 0.0

    # 2. Player 104 (transferred between team 1 and team 2, total 60 mins) -> single row in player_season_xt
    p104_rows = synth_db.execute(
        "SELECT * FROM player_season_xt WHERE player_id = 104 AND season_id = 88529"
    ).fetchall()
    assert len(p104_rows) == 1
    p104 = p104_rows[0]
    assert p104["team_id"] == 2
    assert p104["minutes_played"] == 60
    assert p104["xt_total_pos"] > 0.0
    # Because minutes_played = 60 < 90, p90 denominator floor is max(60, 90) = 90 -> p90 == total!
    assert p104["xt_total_pos_p90"] == pytest.approx(p104["xt_total_pos"])

    # 3. Player 103 (absent from `players` table, transferred 1 -> 2) -> resolves team_id = 2 from latest match 1002
    p103 = synth_db.execute(
        "SELECT * FROM player_season_xt WHERE player_id = 103 AND season_id = 88529"
    ).fetchone()
    assert p103 is not None
    assert p103["team_id"] == 2
    assert p103["minutes_played"] == 90

    # 4. Verify minutes_played <= 0 gives 0.0 for _p90 both in helper and in SQL/season aggregation
    assert compute_p90(1.25, 0) == 0.0
    assert compute_p90(1.25, -10) == 0.0
    synth_db.execute("UPDATE player_match_xt SET minutes_played = 0 WHERE player_id = 104")
    aggregate_player_season_xt(synth_db, 88529)
    p104_zero = synth_db.execute(
        "SELECT minutes_played, xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90 FROM player_season_xt WHERE player_id = 104"
    ).fetchone()
    assert p104_zero["minutes_played"] == 0
    assert p104_zero["xt_total_pos_p90"] == 0.0
    assert p104_zero["xt_pass_pos_p90"] == 0.0
    assert p104_zero["xt_carry_pos_p90"] == 0.0
    assert p104_zero["xt_total_net_p90"] == 0.0


def test_8_and_9_idempotency_and_non_spatial_match_team_metrics(synth_db):
    """
    8. Idempotencia: dos ejecuciones consecutivas → mismos conteos y valores (excepto calculated_at).
    9. Partido sin cobertura espacial (16281112) → team_match_metrics con 0.0.
    """
    synth_db.executemany(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (?, ?, ?, 90, '2026-03-01')",
        [
            (101, 1001, 1),
            (104, 1001, 2),
            (101, 16281112, 1),
        ],
    )
    synth_db.executemany(
        """
        INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        [
            (1001, 101, 45.0, 55.0, 95.0, 55.0, 1),
            (1001, 101, 45.0, 55.0, 50.0, 55.0, 0),
            (1001, 104, 55.0, 55.0, 95.0, 55.0, 1),
            (1001, 104, 55.0, 55.0, 60.0, 55.0, 0),
            (1001, 101, 62.0, 55.0, 65.0, 55.0, 0),
        ],
    )
    synth_db.execute(
        """
        INSERT INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home, created_at)
        VALUES (1001, 101, 88529, 62.0, 55.0, 95.0, 55.0, 1, '2026-03-01')
        """
    )
    synth_db.execute(
        """
        INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
        VALUES (801, 101, 1001, 88529, 1, 'goal', 'assisted', 'right-foot', 5.0, 45.0, '2026-03-01')
        """
    )
    synth_db.execute(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (801, 0.45, 'v1.0', '2026-03-01')"
    )
    # Pre-pollute non-spatial match 16281112 in team_match_metrics to verify it gets reset to 0.0
    synth_db.execute(
        "UPDATE team_match_metrics SET xt_total_pos = 99.9, xt_against_pos = 88.8 WHERE match_id = 16281112"
    )
    synth_db.commit()

    compute_and_store_xt(synth_db, season_id=88529)

    def _snapshot(conn):
        grid = [
            {k: row[k] for k in row.keys() if k != "calculated_at"}
            for row in conn.execute(
                "SELECT * FROM xt_grid_cells ORDER BY col_idx, row_idx"
            ).fetchall()
        ]
        pmx = [
            {k: row[k] for k in row.keys() if k != "calculated_at"}
            for row in conn.execute(
                "SELECT * FROM player_match_xt ORDER BY match_id, player_id"
            ).fetchall()
        ]
        psx = [
            {k: row[k] for k in row.keys() if k != "calculated_at"}
            for row in conn.execute(
                "SELECT * FROM player_season_xt ORDER BY player_id, season_id"
            ).fetchall()
        ]
        tmm = [
            dict(row)
            for row in conn.execute(
                """
                SELECT match_id, team_id, xt_pass_pos, xt_carry_pos, xt_total_pos,
                       xt_total_net, xt_against_pos, xt_against_net
                FROM team_match_metrics
                ORDER BY match_id, team_id
                """
            ).fetchall()
        ]
        return grid, pmx, psx, tmm

    snap1 = _snapshot(synth_db)

    # Run a second time consecutively -> must be identical (except calculated_at)
    compute_and_store_xt(synth_db, season_id=88529)
    snap2 = _snapshot(synth_db)
    assert snap1 == snap2

    # Check team_match_metrics for spatial match 1001 (own vs opponent symmetry)
    t1_1001 = synth_db.execute(
        "SELECT * FROM team_match_metrics WHERE match_id = 1001 AND team_id = 1"
    ).fetchone()
    t2_1001 = synth_db.execute(
        "SELECT * FROM team_match_metrics WHERE match_id = 1001 AND team_id = 2"
    ).fetchone()
    assert t1_1001["xt_total_pos"] > 0.0
    assert t1_1001["xt_against_pos"] == pytest.approx(t2_1001["xt_total_pos"])
    assert t2_1001["xt_against_pos"] == pytest.approx(t1_1001["xt_total_pos"])
    assert t1_1001["xt_against_net"] == pytest.approx(t2_1001["xt_total_net"])

    # Check non-spatial match 16281112 has NULL across all xt_* columns (v1.1-xt / ML-22)
    non_spatial_rows = synth_db.execute(
        "SELECT * FROM team_match_metrics WHERE match_id = 16281112"
    ).fetchall()
    assert len(non_spatial_rows) == 2
    for r in non_spatial_rows:
        assert r["xt_pass_pos"] is None
        assert r["xt_carry_pos"] is None
        assert r["xt_total_pos"] is None
        assert r["xt_total_net"] is None
        assert r["xt_against_pos"] is None
        assert r["xt_against_net"] is None
