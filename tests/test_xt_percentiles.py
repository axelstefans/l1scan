import os
import sqlite3
import sys
from unittest.mock import patch
import pytest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scraper.db import get_connection, run_migrations
from scraper.run import main as run_cli_main
from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles

MIGRATIONS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "migrations")
)


@pytest.fixture
def pct_db(tmp_path):
    """Creates a temporary SQLite DB with migrations 001..025 and active season 88529."""
    db_file = tmp_path / "test_xt_pct.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)

    conn.execute(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) VALUES (1, 'Club A', 'CLA', 'PE', '2026-01-01')"
    )
    conn.execute(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES (1001, 1, 1, '2026-03-01', 1, 1, 0, 'played', 88529, '2026-03-01')
        """
    )
    conn.commit()
    yield conn, db_file
    conn.close()


def _seed_player(
    conn: sqlite3.Connection,
    player_id: int,
    position_group: str,
    pos_code: str | None,
    minutes_played: int,
    xt_total_pos: float,
    xt_pass_pos: float,
    xt_carry_pos: float,
    season_id: int = 88529,
):
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at)
        VALUES (?, 1, ?, 'M', ?, '2026-01-01')
        """,
        (player_id, f"Player {player_id}", position_group),
    )
    conn.execute(
        """
        INSERT INTO player_season_stats (player_id, appearances, started, minutes_played, scraped_at)
        VALUES (?, 10, 10, ?, '2026-01-01')
        """,
        (player_id, minutes_played),
    )
    if pos_code is not None:
        conn.execute(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, position, scraped_at)
            VALUES (?, 1001, 1, ?, ?, '2026-03-01')
            """,
            (player_id, minutes_played, pos_code),
        )
    denom = max(minutes_played, 90) if minutes_played > 0 else 90
    p90_factor = 90.0 / denom if minutes_played > 0 else 0.0
    conn.execute(
        """
        INSERT INTO player_season_xt (
            player_id, season_id, team_id, minutes_played,
            xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
            xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
            xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
            prog_xt_passes, prog_xt_carries, model_version, calculated_at
        ) VALUES (?, ?, 1, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 'v1.1-xt', '2026-03-01')
        """,
        (
            player_id,
            season_id,
            minutes_played,
            xt_pass_pos,
            xt_pass_pos,
            xt_carry_pos,
            xt_carry_pos,
            xt_total_pos,
            xt_total_pos,
            xt_total_pos * p90_factor,
            xt_pass_pos * p90_factor,
            xt_carry_pos * p90_factor,
            xt_total_pos * p90_factor,
        ),
    )
    conn.execute(
        "INSERT INTO player_season_percentiles (player_id) VALUES (?)",
        (player_id,),
    )
    conn.execute(
        "INSERT INTO player_season_role_percentiles (player_id, role_group, cohort_size) VALUES (?, NULL, 0)",
        (player_id,),
    )


def test_1_and_2_role_cohort_min_25_fallback_and_under_450_min_handling(pct_db):
    """
    1. Cohorte con menos de 25 jugadores → fallback al percentil global en player_season_role_percentiles.
    2. Jugadores con < 450 min excluidos de la cohorte de referencia (pero evaluados contra la cohorte
       si tienen role_group válido >= 25).
    """
    conn, _ = pct_db

    # Seed 25 qualified Midfielders in valid role 'Central Mid' (pos_code='LCM') with xt_total_pos = 1.0..25.0 (at 900 min)
    for i in range(1, 26):
        _seed_player(
            conn,
            player_id=100 + i,
            position_group="Midfielder",
            pos_code="LCM",
            minutes_played=900,
            xt_total_pos=float(i),
            xt_pass_pos=float(i) * 0.6,
            xt_carry_pos=float(i) * 0.4,
        )

    # Seed 5 qualified Midfielders in small role 'Attacking Mid' (pos_code='CAM', size 5 < 25 -> fallback to global Midfielder cohort of 30)
    for i in range(1, 6):
        _seed_player(
            conn,
            player_id=200 + i,
            position_group="Midfielder",
            pos_code="CAM",
            minutes_played=900,
            xt_total_pos=100.0 + float(i),
            xt_pass_pos=60.0 + float(i),
            xt_carry_pos=40.0 + float(i),
        )

    # Seed 1 unqualified player (< 450 min, 360 min >= 270 min so player_role_groups assigns 'Central Mid') with extreme xt_total_pos = 999.0
    # Must NOT pollute the 25-player reference cohort, so player 125 (value 25.0) must still be 100.0th percentile in 'Central Mid'!
    _seed_player(
        conn,
        player_id=301,
        position_group="Midfielder",
        pos_code="LCM",
        minutes_played=360,
        xt_total_pos=999.0,
        xt_pass_pos=500.0,
        xt_carry_pos=499.0,
    )
    conn.commit()

    res = compute_and_store_xt_percentiles(conn)
    assert res["skipped"] is False
    assert res["updated_group"] == 31
    assert res["updated_role"] == 31

    # Check player 125 (highest qualified in Central Mid, mid-rank kind='mean': (24 + 0.5)/25 = 98.0 in role, (24 + 0.5)/30 = 81.667 in global Midfielder)
    p125_group = conn.execute(
        "SELECT xt_total_pos_pct FROM player_season_percentiles WHERE player_id = 125"
    ).fetchone()
    p125_role = conn.execute(
        "SELECT xt_total_pos_pct FROM player_season_role_percentiles WHERE player_id = 125"
    ).fetchone()
    assert p125_role["xt_total_pos_pct"] == pytest.approx((24.5 / 25.0) * 100.0)
    assert p125_group["xt_total_pos_pct"] == pytest.approx((24.5 / 30.0) * 100.0)

    # Check unqualified player 301 (< 450 min) in valid role 'Central Mid' exceeds all 25 qualified -> 100.0
    p301_role = conn.execute(
        "SELECT xt_total_pos_pct FROM player_season_role_percentiles WHERE player_id = 301"
    ).fetchone()
    assert p301_role["xt_total_pos_pct"] == pytest.approx(100.0)

    # Check player 201 in small role 'Attacking Mid' (cohort size 5 < 25) -> falls back to global Midfielder percentile ((25 + 0.5)/30 * 100 = 85.0)
    p201_group = conn.execute(
        "SELECT xt_total_pos_pct FROM player_season_percentiles WHERE player_id = 201"
    ).fetchone()
    p201_role = conn.execute(
        "SELECT xt_total_pos_pct FROM player_season_role_percentiles WHERE player_id = 201"
    ).fetchone()
    assert p201_group["xt_total_pos_pct"] == pytest.approx((25.5 / 30.0) * 100.0)
    assert p201_role["xt_total_pos_pct"] == pytest.approx(p201_group["xt_total_pos_pct"])


def test_3_mean_percentile_on_known_small_set_with_ties(pct_db):
    """3. Percentil mid-rank kind='mean' correcto sobre un set pequeño conocido (incluyendo empates)."""
    conn, _ = pct_db

    # 4 qualified Defenders with p90 values: [1.0, 2.0, 2.0, 4.0]
    # Mid-rank kind='mean' (# < x + 0.5 * # == x) / 4 * 100:
    #   1.0 -> (0 + 0.5*1)/4 = 12.5
    #   2.0 -> (1 + 0.5*2)/4 = 50.0 (both tied players get 50.0 under kind='mean')
    #   4.0 -> (3 + 0.5*1)/4 = 87.5
    values = [(1, 1.0), (2, 2.0), (3, 2.0), (4, 4.0)]
    for pid, val in values:
        _seed_player(
            conn,
            player_id=pid,
            position_group="Defender",
            pos_code=None,
            minutes_played=900,
            xt_total_pos=val * 10.0,  # at 900 min (10x90), p90 == val
            xt_pass_pos=val * 5.0,
            xt_carry_pos=val * 5.0,
        )
    conn.commit()

    compute_and_store_xt_percentiles(conn)

    rows = conn.execute(
        "SELECT player_id, xt_total_pos_pct FROM player_season_percentiles ORDER BY player_id ASC"
    ).fetchall()
    pct_map = {r["player_id"]: r["xt_total_pos_pct"] for r in rows}
    assert pct_map[1] == pytest.approx(12.5)
    assert pct_map[2] == pytest.approx(50.0)
    assert pct_map[3] == pytest.approx(50.0)
    assert pct_map[4] == pytest.approx(87.5)


def test_4_idempotency_and_no_residue_when_player_removed(pct_db):
    """4. Idempotencia de percentiles (dos ejecuciones → mismos valores, sin residuos si un jugador deja de calificar/sale)."""
    conn, _ = pct_db

    for pid, val in [(10, 1.0), (11, 2.0), (12, 3.0)]:
        _seed_player(
            conn,
            player_id=pid,
            position_group="Forward",
            pos_code=None,
            minutes_played=900,
            xt_total_pos=val,
            xt_pass_pos=val,
            xt_carry_pos=val,
        )
    conn.commit()

    compute_and_store_xt_percentiles(conn)
    snap1 = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM player_season_percentiles ORDER BY player_id"
        ).fetchall()
    ]

    # Run a second time -> identical values
    compute_and_store_xt_percentiles(conn)
    snap2 = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM player_season_percentiles ORDER BY player_id"
        ).fetchall()
    ]
    assert snap1 == snap2

    # Remove player 12 from player_season_stats (leaves stale row in player_season_percentiles)
    conn.execute("DELETE FROM player_season_stats WHERE player_id = 12")
    conn.commit()

    compute_and_store_xt_percentiles(conn)
    p12 = conn.execute(
        "SELECT xt_total_pos_pct, xt_pass_pos_pct, xt_carry_pos_pct FROM player_season_percentiles WHERE player_id = 12"
    ).fetchone()
    assert p12["xt_total_pos_pct"] is None
    assert p12["xt_pass_pos_pct"] is None
    assert p12["xt_carry_pos_pct"] is None


def test_5_cli_xt_only_flag_runs_only_xt_on_temp_db(pct_db):
    """5. El flag --xt-only en scraper/run.py ejecuta solo xT (sin scraping ni xG) sobre BD temporal."""
    conn, db_file = pct_db
    _seed_player(
        conn,
        player_id=501,
        position_group="Midfielder",
        pos_code="LCM",
        minutes_played=900,
        xt_total_pos=0.0,
        xt_pass_pos=0.0,
        xt_carry_pos=0.0,
    )
    conn.execute(
        "INSERT INTO player_passes (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at) VALUES (1001, 501, 50.0, 50.0, 90.0, 50.0, 1, '2026-03-01')"
    )
    conn.commit()

    with patch("scraper.run.DB_PATH", str(db_file)), \
         patch("scraper.run.SofaScoreAPIClient") as mock_client, \
         patch("scraper.run.scrape_and_store_teams") as mock_teams, \
         patch("scraper.run.scrape_and_store_matches") as mock_matches, \
         patch("scraper.run.scrape_and_store_shotmaps") as mock_shotmaps, \
         patch("scraper.run.compute_and_store_percentiles") as mock_base_pcts, \
         patch("scraper.run.run_sync") as mock_flashscore:

        run_cli_main(["--xt-only"])

        mock_teams.assert_not_called()
        mock_matches.assert_not_called()
        mock_shotmaps.assert_not_called()
        mock_base_pcts.assert_not_called()
        mock_flashscore.assert_not_called()

    # Verify xT tables and percentiles were populated in the temporary DB (N=1 -> kind='mean' = 50.0)
    cells_count = conn.execute("SELECT COUNT(*) FROM xt_grid_cells WHERE season_id = 88529").fetchone()[0]
    assert cells_count == 96
    pct_row = conn.execute("SELECT xt_total_pos_pct FROM player_season_percentiles WHERE player_id = 501").fetchone()
    assert pct_row["xt_total_pos_pct"] == pytest.approx(50.0)
