"""
Offline unit and integration tests for Sub-phase S1C:
  - xT v1.1-xt geometric shot-value prior (ML-06), [0, 100] coord validation & expanded corner filter (ML-14)
  - NULL semantics in team_match_metrics.xt_* for non-spatial matches & stale version purge (ML-22)
  - FIFA 16.5 x 40.32m rectangular penalty box & own-goal xG alignment in tournament_stats.py (ML-08, DB-14)
  - Batch orchestration coupling in scraper/run.py and scraper/unified_runner.py (DB-06)
"""

import math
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
from scraper.run import main as run_cli_main
from scraper.sources.team_metrics import recompute_all_team_metrics, recompute_match_team_metrics
from scraper.sources.tournament_stats import (
    _compute_gk_tournament_conceded_and_cs,
    aggregate_player_tournament_stats,
    aggregate_player_tournament_xt,
    compute_all_tournament_tables,
    is_shot_inside_fifa_box,
)
from scraper.sources.xt_aggregation import compute_and_store_xt
from scraper.sources.xt_model import (
    GRID_COLS,
    GRID_ROWS,
    MODEL_VERSION,
    compute_geometric_shot_prior,
    compute_geometric_shot_prior_grid,
    compute_shot_values_eb,
    coord_to_cell,
    is_corner_g1,
)
from scraper.unified_runner import parse_args as parse_runner_args, run_pipeline

MIGRATIONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "migrations"))


@pytest.fixture
def migrated_db(tmp_path):
    """Creates an isolated migrated SQLite DB seeded with teams, players, and 2026 matches."""
    db_file = tmp_path / "test_s1c.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)

    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) VALUES (?, ?, ?, 'PE', '2026-01-01')",
        [
            (1, "Club Uno", "UNO"),
            (2, "Club Dos", "DOS"),
        ],
    )
    conn.executemany(
        "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) VALUES (?, ?, ?, ?, ?, '2026-01-01')",
        [
            (101, 1, "Mid Uno", "M", "Midfielder"),
            (102, 2, "Mid Dos", "M", "Midfielder"),
            (201, 1, "Keeper Uno", "G", "Goalkeeper"),
        ],
    )
    # Match 2001: Apertura with spatial coverage
    # Match 2002: Clausura with spatial coverage
    # Match 16281112: Clausura WITHOUT spatial coverage
    conn.executemany(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'played', 88529, '2026-01-01')
        """,
        [
            (2001, 1, 2, "2026-03-10T15:00:00", 5, 1, 2, ),
            (2002, 2, 1, "2026-08-15T18:00:00", 6, 1, 1, ),
            (16281112, 1, 2, "2026-07-18T16:00:00", 1, 0, 0, ),
        ],
    )
    conn.commit()
    recompute_all_team_metrics(conn, season_id=88529)
    yield conn, db_file
    conn.close()


# =====================================================================
# 1. Geometric shot prior & compute_shot_values_eb (ML-06)
# =====================================================================
def test_geometric_prior_symmetry_monotonicity_and_corner_sanity():
    assert MODEL_VERSION == "v1.1-xt"
    prior = compute_geometric_shot_prior_grid()
    assert prior.shape == (GRID_COLS, GRID_ROWS)
    assert np.all((prior > 0.0) & (prior < 1.0))

    # Exact left-right symmetry: row r == row 7-r for every column
    for c in range(GRID_COLS):
        for r in range(GRID_ROWS // 2):
            assert prior[c, r] == pytest.approx(prior[c, GRID_ROWS - 1 - r], abs=1e-12)

    # Strict monotonicity across columns 0..11 for every row
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS - 1):
            assert prior[c, r] < prior[c + 1, r], f"Non-monotonic prior at col {c}->{c+1}, row {r}"

    # Col=11 corner flags (row 0/7) must be drastically lower than interior box flanks (row 2/5) and six-yard box (row 3/4)
    assert prior[11, 0] < prior[11, 1] < prior[11, 2] < prior[11, 3]
    assert prior[11, 7] < prior[11, 6] < prior[11, 5] < prior[11, 4]
    assert prior[11, 0] < 0.03
    assert prior[11, 2] > 0.07
    assert prior[11, 3] > 0.25


def test_compute_shot_values_eb_shrinkage_toward_geometric_prior():
    counts = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    xg_sums = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)

    counts[11, 3] = 20
    xg_sums[11, 3] = 6.0  # empirical mean 0.30
    counts[11, 4] = 20
    xg_sums[11, 4] = 6.0

    v_shot = compute_shot_values_eb(counts, xg_sums, m=10.0)
    mu_11_0 = compute_geometric_shot_prior(11, 0)
    mu_11_3 = compute_geometric_shot_prior(11, 3)

    # Corner cells with 0 shots stay at geometric prior (~0.0196), NOT pulled to col=11 mean (0.30)
    assert v_shot[11, 0] == pytest.approx(mu_11_0)
    assert v_shot[11, 7] == pytest.approx(mu_11_0)
    assert v_shot[11, 0] < v_shot[11, 2] < v_shot[11, 3]

    # Empirical Bayes formula check
    assert v_shot[11, 3] == pytest.approx((6.0 + 10.0 * mu_11_3) / 30.0)
    assert v_shot[11, 4] == pytest.approx(v_shot[11, 3])

    # Edge case: m = 0 with n_z = 0 returns 0.0 without ZeroDivisionError
    v_zero_m = compute_shot_values_eb(counts, xg_sums, m=0.0)
    assert v_zero_m[11, 0] == 0.0
    assert v_zero_m[11, 3] == pytest.approx(0.30)


# =====================================================================
# 2. coord_to_cell [0, 100] validation & expanded is_corner_g1 (ML-14)
# =====================================================================
@pytest.mark.parametrize(
    "x,y,expected",
    [
        (0.0, 0.0, (0, 0)),
        (100.0, 100.0, (11, 7)),
        (0.0, 100.0, (0, 7)),
        (100.0, 0.0, (11, 0)),
        (50.0, 50.0, (6, 4)),
        (-0.001, 50.0, None),
        (50.0, -0.001, None),
        (100.001, 50.0, None),
        (50.0, 100.001, None),
        (-5.0, 105.0, None),
        (math.nan, 50.0, None),
        (50.0, math.inf, None),
        (-math.inf, 50.0, None),
        (None, 50.0, None),
        (50.0, None, None),
    ],
)
def test_coord_to_cell_strict_bounds(x, y, expected):
    assert coord_to_cell(x, y) == expected


@pytest.mark.parametrize(
    "x,y,expected",
    [
        # Expanded attacking corners: x >= 98 and (y <= 2 or y >= 98)
        (98.0, 2.0, True),
        (98.5, 1.5, True),
        (98.0, 98.0, True),
        (99.2, 98.5, True),
        (100.0, 0.0, True),
        (100.0, 100.0, True),
        # Defensive G1 corners preserved: x <= 1 and (y <= 1 or y >= 99)
        (0.0, 0.0, True),
        (1.0, 1.0, True),
        (0.5, 99.5, True),
        (1.0, 99.0, True),
        # Outside corner boxes -> must NOT be excluded
        (97.99, 1.0, False),
        (98.5, 2.01, False),
        (98.5, 97.99, False),
        (1.01, 0.5, False),
        (0.5, 1.5, False),
        (50.0, 0.5, False),
        (99.5, 50.0, False),
    ],
)
def test_is_corner_g1_expanded_region(x, y, expected):
    assert is_corner_g1(x, y) is expected


# =====================================================================
# 3. xt_aggregation v1.1-xt: purge stale version, discard OOB, own-goal
#    exclusion, NULL in non-spatial match & cross-table parity (ML-06/22)
# =====================================================================
def test_xt_v11_aggregation_null_non_spatial_oob_discard_and_parity(migrated_db):
    conn, _ = migrated_db

    # Pre-seed stale v1.0-xt rows in xt_grid_cells to verify full purge for season 88529
    conn.execute(
        """
        INSERT INTO xt_grid_cells (
            season_id, model_version, col_idx, row_idx,
            x_min, x_max, y_min, y_max,
            shots_count, move_succ_count, move_fail_count, total_actions,
            shot_prob, shot_value, xt_value, calculated_at
        ) VALUES (88529, 'v1.0-xt', 0, 0, 0, 8.33, 0, 12.5, 0, 0, 0, 0, 0, 0, 0.01, '2026-01-01')
        """
    )

    conn.executemany(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (?, ?, ?, 90, '2026-03-10')",
        [
            (101, 2001, 1),
            (102, 2001, 2),
            (101, 2002, 1),
            (102, 2002, 2),
            (101, 16281112, 1),
        ],
    )

    # Valid passes + expanded corner pass (98.5, 1.5) + OOB passes (-5, 50) & dest (105, 50)
    conn.executemany(
        """
        INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-10')
        """,
        [
            (2001, 101, 55.0, 50.0, 95.0, 50.0, 1),   # valid progressive (6,4)->(11,4)
            (2001, 101, 55.0, 50.0, 60.0, 50.0, 0),   # valid fail in (6,4)
            (2001, 101, 98.5, 1.5, 92.0, 50.0, 1),    # expanded corner -> excluded
            (2001, 101, -5.0, 50.0, 50.0, 50.0, 1),   # OOB origin -> discarded
            (2001, 101, 55.0, 50.0, 105.0, 50.0, 1),  # OOB dest -> discarded
            (2002, 102, 45.0, 50.0, 95.0, 50.0, 1),   # valid progressive in Clausura
            (2002, 102, 45.0, 50.0, 50.0, 50.0, 0),   # valid fail in Clausura
        ],
    )

    # Valid carry + OOB carry
    conn.executemany(
        """
        INSERT INTO player_ball_carries (match_id, player_id, season_id, x_start, y_start, x_end, y_end, is_home, created_at)
        VALUES (?, ?, 88529, ?, ?, ?, ?, 1, '2026-03-10')
        """,
        [
            (2001, 101, 62.0, 50.0, 95.0, 50.0),   # valid carry (7,4)->(11,4)
            (2001, 101, 62.0, 50.0, 102.0, 50.0),  # OOB dest -> discarded
        ],
    )
    # Fail pass in (7,4) so Q row sum < 1
    conn.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) VALUES (2001, 101, 62.0, 50.0, 65.0, 50.0, 0, '2026-03-10')"
    )

    # Shots: 1 valid regular shot (raw 5,50 -> aligned 95,50 = cell (11,4)),
    #        1 own goal (player 102 on away team, ps.is_home=1 -> must be excluded from shots_count),
    #        1 OOB shot (raw -5,50 -> aligned 105,50 -> discarded)
    conn.executemany(
        """
        INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
        VALUES (?, ?, 2001, 88529, ?, 'goal', 'regular', 'right-foot', ?, ?, '2026-03-10')
        """,
        [
            (9001, 101, 1, 5.0, 50.0),
            (9002, 102, 1, 5.0, 50.0),   # Own goal: team_id=2 (away) with is_home=1
            (9003, 101, 1, -5.0, 50.0),  # OOB aligned x=105.0
        ],
    )
    conn.executemany(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (?, ?, 'v1.1-pipeline', '2026-03-10')",
        [(9001, 0.35), (9002, 0.0), (9003, 0.25)],
    )
    conn.commit()

    res = compute_and_store_xt(conn, season_id=88529)
    assert res["cells"] == 96

    # 1. Exactly 96 cells in v1.1-xt and 0 stale v1.0-xt rows
    versions = {
        r["model_version"]: r["c"]
        for r in conn.execute(
            "SELECT model_version, COUNT(*) AS c FROM xt_grid_cells WHERE season_id = 88529 GROUP BY model_version"
        ).fetchall()
    }
    assert versions == {"v1.1-xt": 96}

    # 2. Expanded corner cell (11, 0) has 0 moves, and cell (11, 4) has exactly 1 shot (OG + OOB excluded)
    c_11_0 = conn.execute(
        "SELECT move_succ_count, shot_value FROM xt_grid_cells WHERE season_id = 88529 AND col_idx = 11 AND row_idx = 0"
    ).fetchone()
    c_11_4 = conn.execute(
        "SELECT shots_count, shot_value FROM xt_grid_cells WHERE season_id = 88529 AND col_idx = 11 AND row_idx = 4"
    ).fetchone()
    assert c_11_0["move_succ_count"] == 0
    assert c_11_4["shots_count"] == 1
    assert c_11_0["shot_value"] < c_11_4["shot_value"]

    # 3. Non-spatial match 16281112 has NULL in all 6 xt_* columns (and survives team_metrics recompute)
    for r in conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 16281112").fetchall():
        assert r["xt_pass_pos"] is None
        assert r["xt_carry_pos"] is None
        assert r["xt_total_pos"] is None
        assert r["xt_total_net"] is None
        assert r["xt_against_pos"] is None
        assert r["xt_against_net"] is None

    recompute_match_team_metrics(conn, 16281112)
    for r in conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 16281112").fetchall():
        assert r["xt_total_pos"] is None

    # 4. Aggregate tournament xT and verify 0 discrepancies across all 4 tables
    aggregate_player_tournament_xt(conn, 88529, "Apertura", [2001], "2026-03-10")
    aggregate_player_tournament_xt(conn, 88529, "Clausura", [2002, 16281112], "2026-08-15")
    conn.commit()

    sum_pmx = conn.execute("SELECT SUM(xt_total_pos), SUM(xt_total_net) FROM player_match_xt WHERE season_id = 88529").fetchone()
    sum_psx = conn.execute("SELECT SUM(xt_total_pos), SUM(xt_total_net) FROM player_season_xt WHERE season_id = 88529").fetchone()
    sum_ptx = conn.execute("SELECT SUM(xt_total_pos), SUM(xt_total_net) FROM player_tournament_xt WHERE season_id = 88529").fetchone()
    sum_tmm = conn.execute("SELECT SUM(xt_total_pos), SUM(xt_total_net) FROM team_match_metrics WHERE season_id = 88529").fetchone()

    assert sum_pmx[0] == pytest.approx(sum_psx[0], abs=1e-9)
    assert sum_pmx[0] == pytest.approx(sum_ptx[0], abs=1e-9)
    assert sum_pmx[0] == pytest.approx(sum_tmm[0], abs=1e-9)
    assert sum_pmx[1] == pytest.approx(sum_psx[1], abs=1e-9)
    assert sum_pmx[1] == pytest.approx(sum_ptx[1], abs=1e-9)
    assert sum_pmx[1] == pytest.approx(sum_tmm[1], abs=1e-9)

    ptx_versions = {
        r[0] for r in conn.execute("SELECT DISTINCT model_version FROM player_tournament_xt").fetchall()
    }
    assert ptx_versions == {"v1.1-xt"}


# =====================================================================
# 4. FIFA rectangular penalty box & own-goal xG guard in tournament_stats (ML-08, DB-14)
# =====================================================================
@pytest.mark.parametrize(
    "cx,cy,expected",
    [
        # 16.0 * 1.05 = 16.8m > 16.5m -> OUTSIDE (previously misclassified as inside by coord_x <= 16.5)
        (16.0, 50.0, False),
        # 15.7 * 1.05 = 16.485m <= 16.5m, |20.5*0.68 - 34| = 20.06m <= 20.16m -> INSIDE (previously outside under y>=21.1)
        (15.7, 20.5, True),
        # 15.7 * 1.05 = 16.485m, |79.5*0.68 - 34| = 20.06m <= 20.16m -> INSIDE
        (15.7, 79.5, True),
        # 15.7 * 1.05 = 16.485m, |20.0*0.68 - 34| = 20.4m > 20.16m -> OUTSIDE
        (15.7, 20.0, False),
        (0.0, 50.0, True),
        (None, 50.0, False),
        (10.0, None, False),
    ],
)
def test_is_shot_inside_fifa_box_boundaries(cx, cy, expected):
    assert is_shot_inside_fifa_box(cx, cy) is expected


def test_tournament_stats_gk_fifa_box_and_own_goal_xg_exclusion(migrated_db):
    conn, _ = migrated_db

    # Match 2001: Club Uno (home, GK 201) lost 1-2 to Club Dos (away, player 102)
    conn.executemany(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, scraped_at) VALUES (?, 2001, ?, 90, 0, '2026-03-10')",
        [(201, 1), (101, 1), (102, 2)],
    )
    # Away (is_home=0) scored 2 goals against GK 201:
    #   shot 1: (16.0, 50.0) -> 16.8m -> OUTSIDE FIFA box
    #   shot 2: (15.7, 20.5) -> 16.485m, y_offset=20.06m -> INSIDE FIFA box
    # Plus an own goal attributed to defender/mid 101 (team_id=1 home, is_home=0) with synthetic non-zero xG=0.50 -> must be zeroed in xg_map!
    conn.executemany(
        """
        INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at)
        VALUES (?, ?, 2001, 88529, ?, ?, 'regular', 'right-foot', ?, ?, '2026-03-10')
        """,
        [
            (9101, 102, 0, "goal", 16.0, 50.0),
            (9102, 102, 0, "goal", 15.7, 20.5),
            (9103, 101, 1, "goal", 10.0, 50.0),
            (9104, 101, 0, "miss", 12.0, 50.0),  # Own-goal mismatch: team 1 (home) with is_home=0
        ],
    )
    conn.executemany(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (?, ?, 'v1.1-pipeline', '2026-03-10')",
        [(9101, 0.12), (9102, 0.18), (9103, 0.40), (9104, 0.50)],
    )
    conn.commit()

    gk_map = _compute_gk_tournament_conceded_and_cs(conn, [2001])
    cs, gc_in, gc_out = gk_map[201]
    assert (cs, gc_in, gc_out) == (0, 1, 1)

    aggregate_player_tournament_stats(conn, 88529, "Apertura", [2001], "2026-03-10")
    conn.commit()

    p101 = conn.execute(
        "SELECT expected_goals FROM player_tournament_stats WHERE player_id = 101 AND tournament = 'Apertura'"
    ).fetchone()
    p102 = conn.execute(
        "SELECT expected_goals FROM player_tournament_stats WHERE player_id = 102 AND tournament = 'Apertura'"
    ).fetchone()
    # Player 101 only gets 0.40 (shot 9104 own-goal excluded!)
    assert p101["expected_goals"] == pytest.approx(0.40)
    assert p102["expected_goals"] == pytest.approx(0.30)


# =====================================================================
# 5. Pipeline orchestration coupling in scraper/run.py & unified_runner.py (DB-06)
# =====================================================================
def test_run_py_percentiles_only_calls_xt_percentiles():
    with patch("scraper.run.run_migrations"), \
         patch("scraper.run.get_connection"), \
         patch("scraper.run.SofaScoreAPIClient"), \
         patch("scraper.run.compute_and_store_percentiles") as mock_base, \
         patch("scraper.run.compute_and_store_role_percentiles") as mock_role, \
         patch("scraper.run.compute_and_store_xt_percentiles") as mock_xt_pct, \
         patch("scraper.run.compute_and_store_xt") as mock_xt:
        run_cli_main(["--percentiles-only"])
        mock_base.assert_called_once()
        mock_role.assert_called_once()
        mock_xt_pct.assert_called_once()
        mock_xt.assert_not_called()


def test_run_py_team_metrics_chains_xt_and_tournament_flag():
    with patch("scraper.run.run_migrations"), \
         patch("scraper.run.get_connection"), \
         patch("scraper.run.SofaScoreAPIClient"), \
         patch("scraper.run.recompute_all_team_metrics") as mock_tm, \
         patch("scraper.run.compute_and_store_xt") as mock_xt, \
         patch("scraper.run.compute_all_tournament_tables") as mock_ts:
        run_cli_main(["--team-metrics-only"])
        mock_tm.assert_called_once()
        mock_xt.assert_called_once()
        mock_ts.assert_not_called()

    with patch("scraper.run.run_migrations"), \
         patch("scraper.run.get_connection"), \
         patch("scraper.run.SofaScoreAPIClient"), \
         patch("scraper.run.compute_all_tournament_tables") as mock_ts:
        run_cli_main(["--tournament-stats-only"])
        mock_ts.assert_called_once()
        _, kwargs = mock_ts.call_args
        assert kwargs.get("require_lineups_cache") is True


def test_unified_runner_aggregates_chains_xt_and_tournament_tables(migrated_db, tmp_path):
    conn, db_file = migrated_db
    conn.executemany(
        "INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, scraped_at) VALUES (?, ?, ?, 90, '2026-03-10')",
        [(101, 2001, 1), (102, 2001, 2)],
    )
    conn.executemany(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) VALUES (2001, ?, ?, 50.0, ?, 50.0, ?, '2026-03-10')",
        [
            (101, 55.0, 95.0, 1),
            (101, 55.0, 60.0, 0),
        ],
    )
    conn.execute(
        "INSERT INTO player_shots (shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part, coord_x, coord_y, scraped_at) VALUES (9201, 101, 2001, 88529, 1, 'goal', 'regular', 'right-foot', 5.0, 50.0, '2026-03-10')"
    )
    conn.execute(
        "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (9201, 0.35, 'v1.1-pipeline', '2026-03-10')"
    )
    conn.commit()

    lock_file = str(tmp_path / ".s1c.lock")
    args = parse_runner_args([
        "--round", "5",
        "--tournament", "Apertura",
        "--only", "aggregates",
        "--db-path", str(db_file),
        "--lock-file", lock_file,
    ])
    # Point snapshot backups to tmp_path so workspace backups/ stays clean
    with patch("scraper.unified_runner.create_snapshot_backup", return_value=str(tmp_path / "snap.db")):
        exit_code = run_pipeline(args)

    assert exit_code == 0
    assert conn.execute("SELECT COUNT(*) FROM xt_grid_cells WHERE model_version = 'v1.1-xt'").fetchone()[0] == 96
    assert conn.execute("SELECT COUNT(*) FROM player_tournament_xt WHERE tournament = 'Apertura' AND model_version = 'v1.1-xt'").fetchone()[0] >= 1
    assert conn.execute("SELECT COUNT(*) FROM player_tournament_stats WHERE tournament = 'Apertura'").fetchone()[0] >= 1
