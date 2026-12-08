"""Offline unit tests for Sub-phase S1D-2 (Unified kind='mean' Percentile Engine).

Covers without any dependency on `liga1.db`:
1. Exact continuity at value 0 between qualified and unqualified players (normal & inverted metrics),
   absence of qualified P100 inflation, and NULL fallback on empty cohorts (never 50.0).
2. Strict NULL preservation without `fillna(0)` on normal metrics, inverted metrics
   (`goals_conceded_p90`), zero-denominator `save_pct`, and `clean_sheets` for outfield players.
3. Minimum sample attempt thresholds aligned with `ranking_repo.py` (`save_pct` 15 annual / 8 tournament,
   `clean_sheets_rate` 5 / 3 apps, `accurate_passes_percentage` 150 / 75, `ground_duels_won_percentage`
   40 / 20, `accurate_long_balls_percentage` 30 / 15) + `/90` denominator floor (`max(minutes, 90)`).
4. `xt_percentiles.py` & `tournament_percentiles.py` reading `psx/ptx.xt_*_p90` and qualifying via
   `psx/ptx.minutes_played` directly (ML-05: Accel Campos / Mathías Carpio divergence + missing xT -> NULL).
5. `tournament_percentiles.py` consuming `player_tournament_role_groups` (ML-10) with `MIN_COHORT_SIZE = 25`
   fallback (Attacking Mid N = 21 < 25 -> `position_group`).
6. `tournament_percentiles.py` robustness against `position_group IS NULL` (no KeyError) and fixtures
   with zero goalkeepers (`dtype=object` all-NULL columns without TypeError) (ML-17).
7. `role_metric_quality` updates (ML-09): Goalkeeper `clean_sheets` evaluated on `clean_sheets_rate`,
   6 additional GK metrics persisted (`26` GK rows vs `20` outfield role rows), and `tie_share >= 0.90`
   threshold in `compute_low_confidence_flag` without false positives on `0.84`.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Optional

import pytest

from scraper.db import get_connection, run_migrations
from scraper.sources.percentile_engine import (
    compute_low_confidence_flag,
    compute_percentile_mean,
    score_series_against_dist,
)
from scraper.sources.percentiles import compute_and_store_percentiles
from scraper.sources.role_percentiles import (
    EXPECTED_GK_QUALITY_METRICS,
    EXPECTED_ROLE_QUALITY_METRICS,
    compute_and_store_role_percentiles,
)
from scraper.sources.tournament_percentiles import compute_and_store_tournament_percentiles
from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles

MIGRATIONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "migrations"))
SEASON_ID = 88529


@pytest.fixture
def s1d2_db(tmp_path):
    """Clean migrated SQLite DB with teams and Apertura/Clausura matches."""
    db_file = tmp_path / "test_s1d2.db"
    conn = get_connection(str(db_file))
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)

    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name, country, scraped_at) VALUES (?, ?, ?, 'PE', '2026-01-01')",
        [(1, "Club Alfa", "ALF"), (2, "Club Beta", "BET")],
    )
    conn.executemany(
        """
        INSERT INTO matches (
            match_id, home_team_id, away_team_id, match_date, round,
            home_score, away_score, status, season_id, scraped_at
        ) VALUES (?, 1, 2, ?, ?, 1, 0, 'played', ?, '2026-03-01')
        """,
        [
            (1001, "2026-03-01", 1, SEASON_ID),
            (1002, "2026-08-01", 1, SEASON_ID),
        ],
    )
    conn.executemany(
        """
        INSERT INTO team_match_metrics (
            match_id, season_id, tournament, match_date, round,
            team_id, opponent_team_id, is_home, goals_for, goals_against,
            result, points,
            shots_for, shots_against, shots_on_target_for, shots_on_target_against,
            shots_inside_box_for, shots_inside_box_against, shots_outside_box_for, shots_outside_box_against,
            xg_for, xg_against, npxg_for, npxg_against, shot_dist_sum_for, shot_dist_count_for,
            passes_total, passes_completed, opp_passes_total, opp_passes_completed,
            forward_passes, progressive_passes, final_third_passes_for, final_third_passes_against,
            passes_into_box, crosses_completed, progressive_carries, successful_dribbles,
            opp_passes_own_half, defensive_actions_high, high_recoveries,
            tackles, interceptions, clearances, defensive_actions
        ) VALUES (
            ?, ?, ?, ?, 1,
            ?, ?, ?, 1, 0,
            'W', 3,
            10, 5, 4, 2,
            6, 3, 4, 2,
            1.2, 0.5, 1.2, 0.5, 150.0, 10,
            400, 320, 350, 270,
            120, 40, 80, 50,
            15, 4, 25, 10,
            100, 12, 8,
            15, 10, 18, 43
        )
        """,
        [
            (1001, SEASON_ID, "Apertura", "2026-03-01", 1, 2, 1),
            (1001, SEASON_ID, "Apertura", "2026-03-01", 2, 1, 0),
            (1002, SEASON_ID, "Clausura", "2026-08-01", 1, 2, 1),
            (1002, SEASON_ID, "Clausura", "2026-08-01", 2, 1, 0),
        ],
    )
    conn.commit()
    yield conn
    conn.close()


def _seed_player(
    conn: sqlite3.Connection,
    pid: int,
    pos_group: Optional[str],
    pos: str = "M",
) -> None:
    conn.execute(
        """
        INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at)
        VALUES (?, 1, ?, ?, ?, '2026-01-01')
        """,
        (pid, f"Player {pid}", pos, pos_group),
    )


def _seed_season_stats(
    conn: sqlite3.Connection,
    pid: int,
    minutes_played: Optional[int],
    appearances: Optional[int] = 10,
    goals: Optional[int] = 0,
    assists: Optional[int] = 0,
    saves: Optional[int] = 0,
    clean_sheets: Optional[int] = None,
    gc_in: Optional[int] = 0,
    gc_out: Optional[int] = 0,
    rating: Optional[float] = 7.0,
    pass_pct: Optional[float] = 80.0,
    gd_pct: Optional[float] = 55.0,
    lb_pct: Optional[float] = 50.0,
    high_claims: Optional[int] = 5,
    succ_runs_out: Optional[int] = 3,
    punches: Optional[int] = 2,
) -> None:
    conn.execute(
        """
        INSERT INTO player_season_stats (
            player_id, team_id, appearances, started, minutes_played,
            goals, assists, key_passes, successful_dribbles, tackles, interceptions,
            saves, clean_sheets, expected_goals, accurate_final_third_passes, clearances,
            shots_on_target, aerial_duels_won, rating,
            accurate_passes_percentage, ground_duels_won_percentage,
            goals_conceded_inside_box, goals_conceded_outside_box,
            high_claims, successful_runs_out, punches, accurate_long_balls_percentage,
            scraped_at
        ) VALUES (?, 1, ?, ?, ?, ?, ?, 4, 3, 6, 5, ?, ?, 1.0, 12, 8, 3, 4, ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-06-01')
        """,
        (
            pid, appearances, appearances, minutes_played,
            goals, assists, saves, clean_sheets, rating, pass_pct, gd_pct,
            gc_in, gc_out, high_claims, succ_runs_out, punches, lb_pct,
        ),
    )


def _seed_pms_attempts(
    conn: sqlite3.Connection,
    pid: int,
    match_id: int = 1001,
    minutes_played: int = 90,
    position: str = "CM",
    total_passes: Optional[int] = 200,
    gd_won: Optional[int] = 30,
    gd_lost: Optional[int] = 20,
    total_long_balls: Optional[int] = 40,
) -> None:
    conn.execute(
        """
        INSERT INTO player_match_stats (
            player_id, match_id, team_id, minutes_played, was_substitute, position,
            total_passes, ground_duels_won, ground_duels_lost, total_long_balls, scraped_at
        ) VALUES (?, ?, 1, ?, 0, ?, ?, ?, ?, ?, '2026-03-01')
        """,
        (pid, match_id, minutes_played, position, total_passes, gd_won, gd_lost, total_long_balls),
    )


def _seed_season_xt(
    conn: sqlite3.Connection,
    pid: int,
    xt_minutes: int,
    xt_total_p90: float,
    xt_pass_p90: Optional[float] = None,
    xt_carry_p90: Optional[float] = None,
) -> None:
    p_p90 = xt_total_p90 * 0.6 if xt_pass_p90 is None else xt_pass_p90
    c_p90 = xt_total_p90 * 0.4 if xt_carry_p90 is None else xt_carry_p90
    factor = max(xt_minutes, 90) / 90.0
    conn.execute(
        """
        INSERT INTO player_season_xt (
            player_id, season_id, team_id, minutes_played,
            xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
            xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
            xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
            prog_xt_passes, prog_xt_carries, model_version, calculated_at
        ) VALUES (?, ?, 1, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?, ?, 2, 1, 'v1.1-xt', '2026-06-01')
        """,
        (
            pid, SEASON_ID, xt_minutes,
            p_p90 * factor, p_p90 * factor,
            c_p90 * factor, c_p90 * factor,
            xt_total_p90 * factor, xt_total_p90 * factor,
            xt_total_p90, p_p90, c_p90, xt_total_p90,
        ),
    )


# ---------------------------------------------------------------------------
# 1. Continuity kind='mean' at value 0 & no synthetic 50.0 on empty cohort
# ---------------------------------------------------------------------------


def test_1_kind_mean_continuity_at_zero_and_empty_cohort_returns_null(s1d2_db):
    conn = s1d2_db
    # Unit-level engine check
    dist = [0.0, 0.0, 0.0, 1.0, 2.0]  # N=5 -> 0.0 has 0 less, 3 eq -> (0 + 1.5)/5*100 = 30.0
    assert compute_percentile_mean(dist, 0.0) == pytest.approx(30.0)
    assert score_series_against_dist([0.0, 1.0, 2.0, None], dist) == [
        pytest.approx(30.0),
        pytest.approx(70.0),
        pytest.approx(90.0),
        None,
    ]
    assert compute_percentile_mean([], 1.0) is None
    assert compute_percentile_mean([None, float("nan")], 1.0) is None
    assert compute_percentile_mean(dist, None) is None

    # End-to-end DB check: 4 qualified Defenders (2 with goals=0, 2 with goals>0) + 1 unqualified Defender with goals=0
    # Plus 1 unqualified Forward whose cohort has 0 qualified players -> must get NULL (never 50.0!)
    for pid, mins, goals in [(1, 900, 0), (2, 900, 0), (3, 900, 1), (4, 900, 2), (5, 180, 0)]:
        _seed_player(conn, pid, "Defender", "CB")
        _seed_season_stats(conn, pid, minutes_played=mins, goals=goals)
        _seed_pms_attempts(conn, pid, minutes_played=mins, position="CB")

    _seed_player(conn, 99, "Forward", "ST")
    _seed_season_stats(conn, 99, minutes_played=120, goals=0)
    _seed_pms_attempts(conn, 99, minutes_played=120, position="ST")
    conn.commit()

    compute_and_store_percentiles(conn)

    rows = {
        r["player_id"]: dict(r)
        for r in conn.execute("SELECT player_id, goals_pct, rating_pct FROM player_season_percentiles").fetchall()
    }
    # 2 of 4 qualified Defenders have goals_p90 == 0 -> (0 + 0.5*2)/4 * 100 = 25.0 for BOTH qual and unqual!
    assert rows[1]["goals_pct"] == pytest.approx(25.0)
    assert rows[2]["goals_pct"] == pytest.approx(25.0)
    assert rows[5]["goals_pct"] == pytest.approx(25.0)  # Exact continuity (0.0 jump!)
    # Highest qualified gets (3 + 0.5)/4 * 100 = 87.5 (no P100 inflation for qualified!)
    assert rows[4]["goals_pct"] == pytest.approx(87.5)
    # Forward with empty qualified cohort gets NULL, never 50.0
    assert rows[99]["goals_pct"] is None
    assert rows[99]["rating_pct"] is None


# ---------------------------------------------------------------------------
# 2. Strict NULL preservation (normal & inverted metrics, zero denominator)
# ---------------------------------------------------------------------------


def test_2_null_preservation_normal_and_inverted_metrics(s1d2_db):
    conn = s1d2_db
    # 3 qualified GKs:
    # GK 1: valid (30 saves, 10 gc -> 40 shots faced, 1.0 gc/90)
    # GK 2: valid (20 saves, 20 gc -> 40 shots faced, 2.0 gc/90)
    # GK 3: NULL gc_in/gc_out & NULL rating -> MUST get NULL goals_conceded_p90_pct (NEVER P100.0!), NULL save_pct_pct, NULL rating_pct
    # GK 4 (unqualified): saves=0, gc=0 (denominator 0) -> save_pct_pct MUST be NULL (never 0.0)
    _seed_player(conn, 1, "Goalkeeper", "G")
    _seed_season_stats(conn, 1, minutes_played=900, appearances=10, saves=30, gc_in=8, gc_out=2, rating=7.2)
    _seed_pms_attempts(conn, 1, minutes_played=900, position="G")

    _seed_player(conn, 2, "Goalkeeper", "G")
    _seed_season_stats(conn, 2, minutes_played=900, appearances=10, saves=20, gc_in=15, gc_out=5, rating=6.5)
    _seed_pms_attempts(conn, 2, minutes_played=900, position="G")

    _seed_player(conn, 3, "Goalkeeper", "G")
    _seed_season_stats(conn, 3, minutes_played=900, appearances=10, saves=25, gc_in=None, gc_out=None, rating=None)
    _seed_pms_attempts(conn, 3, minutes_played=900, position="G")

    _seed_player(conn, 4, "Goalkeeper", "G")
    _seed_season_stats(conn, 4, minutes_played=90, appearances=1, saves=0, gc_in=0, gc_out=0, rating=6.0)
    _seed_pms_attempts(conn, 4, minutes_played=90, position="G")
    conn.commit()

    compute_and_store_percentiles(conn)

    r3 = conn.execute(
        "SELECT goals_conceded_p90_pct, save_pct_pct, rating_pct FROM player_season_percentiles WHERE player_id = 3"
    ).fetchone()
    r4 = conn.execute(
        "SELECT save_pct_pct, clean_sheets_pct FROM player_season_percentiles WHERE player_id = 4"
    ).fetchone()

    assert r3["goals_conceded_p90_pct"] is None
    assert r3["save_pct_pct"] is None
    assert r3["rating_pct"] is None
    assert r4["save_pct_pct"] is None
    assert r4["clean_sheets_pct"] is None


# ---------------------------------------------------------------------------
# 3. Sample thresholds (save_pct 15/8, clean_sheets 5/3, percentage attempts, /90 floor)
# ---------------------------------------------------------------------------


def test_3_sample_thresholds_and_floor_90_annual_and_tournament(s1d2_db):
    conn = s1d2_db
    # Seed 2 qualified GKs + 2 sub-threshold GKs:
    # GK 10 (900m, 10 apps, 20 saves + 10 gc = 30 sf >= 15)
    # GK 11 (900m, 10 apps, 12 saves + 8 gc = 20 sf >= 15)
    # GK 12 (270m, 3 apps, 10 saves + 2 gc = 12 sf -> < 15 annual [NULL], >= 8 tournament [VALID!])
    # GK 13 (90m, 1 app, 1 save + 0 gc = 1 sf -> Ángel de la Cruz case: NULL in both annual & tournament!)
    # Plus GK 14 with 30m (< 90m floor test: 2 saves in 30m -> 2/90*90 = 2.0 saves/90, NOT 6.0 saves/90)
    gks = [
        (10, 900, 10, 20, 8, 2, 200, 50),
        (11, 900, 10, 12, 6, 2, 160, 40),
        (12, 270, 3, 10, 2, 0, 80, 20),   # 80 passes: <150 annual (NULL), >=75 tournament (VALID); 20 lb: <30 annual, >=15 tourn
        (13, 90, 1, 1, 0, 0, 20, 5),
        (14, 30, 1, 2, 0, 0, 10, 2),
    ]
    for pid, mins, apps, sv, gci, gco, tot_p, tot_lb in gks:
        _seed_player(conn, pid, "Goalkeeper", "G")
        _seed_season_stats(
            conn, pid, minutes_played=mins, appearances=apps, saves=sv, gc_in=gci, gc_out=gco,
            pass_pct=85.0, lb_pct=60.0,
        )
        _seed_pms_attempts(
            conn, pid, match_id=1001, minutes_played=mins, position="G",
            total_passes=tot_p, gd_won=1, gd_lost=0, total_long_balls=tot_lb,
        )
        conn.execute(
            """
            INSERT INTO player_tournament_stats (
                player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box,
                high_claims, successful_runs_out, punches,
                rating, accurate_passes_percentage, ground_duels_won_percentage,
                accurate_long_balls_percentage, calculated_at
            ) VALUES (?, ?, 'Apertura', 1, ?, ?, ?, ?, ?, ?, ?, 4, 2, 1, 7.0, 85.0, 50.0, 60.0, '2026-06-01')
            """,
            (pid, SEASON_ID, apps, apps, mins, sv, 1, gci, gco),
        )
    conn.commit()

    # Annual percentiles (save_pct >= 15, clean_sheets apps >= 5, passes >= 150, long_balls >= 30)
    compute_and_store_percentiles(conn)
    ann = {
        r["player_id"]: dict(r)
        for r in conn.execute(
            "SELECT player_id, save_pct_pct, clean_sheets_pct, accurate_passes_percentage_pct, "
            "accurate_long_balls_percentage_pct, saves_pct FROM player_season_percentiles"
        ).fetchall()
    }
    assert ann[10]["save_pct_pct"] is not None
    assert ann[11]["save_pct_pct"] is not None
    assert ann[12]["save_pct_pct"] is None  # 12 < 15 shots faced
    assert ann[12]["clean_sheets_pct"] is None  # 3 < 5 apps
    assert ann[12]["accurate_passes_percentage_pct"] is None  # 80 < 150
    assert ann[12]["accurate_long_balls_percentage_pct"] is None  # 20 < 30
    assert ann[13]["save_pct_pct"] is None  # 1 < 15 (Ángel de la Cruz case)
    assert ann[13]["clean_sheets_pct"] is None  # 1 < 5 apps
    # /90 floor check on GK 14 (30m -> denom=90 -> saves_p90 = 2.0 == GK 10's 20/900*90 = 2.0!)
    # Qualified dist for saves_p90 is [1.2 (GK 11), 2.0 (GK 10)] -> 2.0 gives (1 + 0.5*1)/2*100 = 75.0 (NOT 100.0 from 6.0/90!)
    assert ann[14]["saves_pct"] == pytest.approx(75.0)
    assert ann[10]["saves_pct"] == pytest.approx(75.0)

    # Tournament percentiles (min_minutes=225, save_pct >= 8, clean_sheets apps >= 3, passes >= 75, long_balls >= 15)
    compute_and_store_tournament_percentiles(
        conn, season_id=SEASON_ID, tournament="Apertura", tourney_matches=153, total_season_matches=306
    )
    tourn = {
        r["player_id"]: dict(r)
        for r in conn.execute(
            "SELECT player_id, save_pct_pct, clean_sheets_pct, accurate_passes_percentage_pct, "
            "accurate_long_balls_percentage_pct FROM player_tournament_percentiles WHERE tournament = 'Apertura'"
        ).fetchall()
    }
    # GK 12 qualifies on tournament thresholds (12 >= 8 sf, 3 >= 3 apps, 80 >= 75 passes, 20 >= 15 lb)
    assert tourn[12]["save_pct_pct"] is not None
    assert tourn[12]["clean_sheets_pct"] is not None
    assert tourn[12]["accurate_passes_percentage_pct"] is not None
    assert tourn[12]["accurate_long_balls_percentage_pct"] is not None
    # GK 13 still fails tournament thresholds (1 < 8 sf, 1 < 3 apps)
    assert tourn[13]["save_pct_pct"] is None
    assert tourn[13]["clean_sheets_pct"] is None


# ---------------------------------------------------------------------------
# 4. xt_percentiles uses psx.xt_*_p90 and psx.minutes_played directly (ML-05)
# ---------------------------------------------------------------------------


def test_4_xt_percentiles_uses_psx_minutes_and_p90_directly(s1d2_db):
    conn = s1d2_db
    # 4 qualified Forwards (both pss & psx >= 450m) with xt_total_pos_p90 = [0.10, 0.20, 0.30, 0.40]
    for idx, val in enumerate([0.10, 0.20, 0.30, 0.40], start=1):
        _seed_player(conn, idx, "Forward", "ST")
        _seed_season_stats(conn, idx, minutes_played=900)
        _seed_season_xt(conn, idx, xt_minutes=900, xt_total_p90=val)
        conn.execute("INSERT INTO player_season_percentiles (player_id) VALUES (?)", (idx,))
        conn.execute("INSERT INTO player_season_role_percentiles (player_id, role_group, cohort_size) VALUES (?, NULL, 0)", (idx,))

    # Player 5 (Accel Campos case): pss_min = 367, psx_min = 123, psx.xt_total_pos_p90 = 0.25
    # Under old buggy logic: xt_total_pos (0.25 * 123/90 = 0.3417) / 367 * 90 = 0.0838 -> P0.0!
    # Under S1D-2: directly reads 0.25 against [0.10, 0.20, 0.30, 0.40] -> 2 less, 0 eq -> 50.0!
    _seed_player(conn, 5, "Forward", "ST")
    _seed_season_stats(conn, 5, minutes_played=367)
    _seed_season_xt(conn, 5, xt_minutes=123, xt_total_p90=0.25)
    conn.execute("INSERT INTO player_season_percentiles (player_id) VALUES (5)")
    conn.execute("INSERT INTO player_season_role_percentiles (player_id, role_group, cohort_size) VALUES (5, NULL, 0)")

    # Player 6 (Mathías Carpio case): pss_min = 506 (>= 450) BUT psx_min = 439 (< 450), huge xt = 9.99
    # Must NOT enter the qualified xT reference cohort (so player 4 stays at (3+0.5)/4*100 = 87.5, NOT 70.0!)
    _seed_player(conn, 6, "Forward", "ST")
    _seed_season_stats(conn, 6, minutes_played=506)
    _seed_season_xt(conn, 6, xt_minutes=439, xt_total_p90=9.99)
    conn.execute("INSERT INTO player_season_percentiles (player_id) VALUES (6)")
    conn.execute("INSERT INTO player_season_role_percentiles (player_id, role_group, cohort_size) VALUES (6, NULL, 0)")

    # Player 7: in player_season_stats with NO row in player_season_xt -> MUST stay NULL
    _seed_player(conn, 7, "Forward", "ST")
    _seed_season_stats(conn, 7, minutes_played=20)
    conn.execute("INSERT INTO player_season_percentiles (player_id) VALUES (7)")
    conn.execute("INSERT INTO player_season_role_percentiles (player_id, role_group, cohort_size) VALUES (7, NULL, 0)")
    conn.commit()

    compute_and_store_xt_percentiles(conn, season_id=SEASON_ID)

    pcts = {
        r["player_id"]: r["xt_total_pos_pct"]
        for r in conn.execute("SELECT player_id, xt_total_pos_pct FROM player_season_percentiles").fetchall()
    }
    assert pcts[4] == pytest.approx(87.5)   # Player 6 (psx=439 < 450) did NOT pollute reference cohort
    assert pcts[5] == pytest.approx(50.0)   # Accel Campos evaluated on 0.25, not 0.0838
    assert pcts[6] == pytest.approx(100.0)  # Unqualified 9.99 > all 4 qualified
    assert pcts[7] is None                  # Missing psx row -> NULL (never 0.0)


# ---------------------------------------------------------------------------
# 5. tournament_percentiles uses player_tournament_role_groups + fallback < 25
# ---------------------------------------------------------------------------


def test_5_tournament_percentiles_uses_tournament_roles_and_fallback_below_25(s1d2_db):
    conn = s1d2_db
    # Seed 25 qualified Central Mid (valid cohort >= 25) + 21 qualified Attacking Mid (< 25 -> fallback Midfielder)
    # Also seed annual player_role_groups with DIFFERENT roles to prove tournament_percentiles ignores annual table!
    for i in range(1, 26):
        pid = 100 + i
        _seed_player(conn, pid, "Midfielder", "CM")
        conn.execute(
            """
            INSERT INTO player_tournament_stats (
                player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                goals, assists, key_passes, rating, calculated_at
            ) VALUES (?, ?, 'Apertura', 1, 5, 5, 450, ?, 1, 5, 7.0, '2026-06-01')
            """,
            (pid, SEASON_ID, i),
        )
        conn.execute(
            """
            INSERT INTO player_tournament_xt (
                player_id, season_id, tournament, team_id, minutes_played,
                xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
                xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
                xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
                prog_xt_passes, prog_xt_carries, model_version, calculated_at
            ) VALUES (?, ?, 'Apertura', 1, 450, 0.5, 0.5, 0.0, 0.3, 0.3, 0.8, 0.8, ?, 0.1, 0.05, 0.15, 2, 1, 'v1.1-xt', '2026-06-01')
            """,
            (pid, SEASON_ID, 0.01 * i),
        )
        # Deliberately put 'Attacking Mid' in annual table, 'Central Mid' in tournament table
        conn.execute("INSERT INTO player_role_groups VALUES (?, 'Attacking Mid', 900)", (pid,))
        conn.execute(
            "INSERT INTO player_tournament_role_groups VALUES (?, ?, 'Apertura', 'Central Mid', 450)",
            (pid, SEASON_ID),
        )

    for i in range(1, 22):  # N = 21 < 25 -> must fall back to Midfielder
        pid = 200 + i
        _seed_player(conn, pid, "Midfielder", "CAM")
        conn.execute(
            """
            INSERT INTO player_tournament_stats (
                player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                goals, assists, key_passes, rating, calculated_at
            ) VALUES (?, ?, 'Apertura', 1, 5, 5, 450, ?, 2, 8, 7.2, '2026-06-01')
            """,
            (pid, SEASON_ID, 50 + i),
        )
        conn.execute(
            """
            INSERT INTO player_tournament_xt (
                player_id, season_id, tournament, team_id, minutes_played,
                xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
                xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
                xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
                prog_xt_passes, prog_xt_carries, model_version, calculated_at
            ) VALUES (?, ?, 'Apertura', 1, 450, 1.0, 1.0, 0.0, 0.5, 0.5, 1.5, 1.5, ?, 0.2, 0.1, 0.3, 4, 2, 'v1.1-xt', '2026-06-01')
            """,
            (pid, SEASON_ID, 0.50 + 0.01 * i),
        )
        conn.execute("INSERT INTO player_role_groups VALUES (?, 'Central Mid', 900)", (pid,))
        conn.execute(
            "INSERT INTO player_tournament_role_groups VALUES (?, ?, 'Apertura', 'Attacking Mid', 450)",
            (pid, SEASON_ID),
        )
    conn.commit()

    report = compute_and_store_tournament_percentiles(
        conn, season_id=SEASON_ID, tournament="Apertura", tourney_matches=153, total_season_matches=306
    )

    assert report["valid_role_cohorts"] == {"Central Mid": 25}
    assert report["fallback_roles_below_25"] == {"Attacking Mid": 21}

    # Central Mid players have role_group='Central Mid' (cohort_size=25)
    cm_row = conn.execute(
        "SELECT role_group, cohort_size, goals_pct FROM player_tournament_role_percentiles WHERE player_id = 125"
    ).fetchone()
    assert cm_row["role_group"] == "Central Mid"
    assert cm_row["cohort_size"] == 25
    assert cm_row["goals_pct"] == pytest.approx((24.5 / 25.0) * 100.0)

    # Attacking Mid players (N=21 < 25) fell back to position_group='Midfielder' (cohort_size=46)
    am_role = conn.execute(
        "SELECT role_group, cohort_size, goals_pct FROM player_tournament_role_percentiles WHERE player_id = 201"
    ).fetchone()
    am_pos = conn.execute(
        "SELECT goals_pct FROM player_tournament_percentiles WHERE player_id = 201"
    ).fetchone()
    assert am_role["role_group"] is None
    assert am_role["cohort_size"] == 46
    assert am_role["goals_pct"] == pytest.approx(am_pos["goals_pct"])


# ---------------------------------------------------------------------------
# 6. position_group IS NULL (no KeyError) & zero-GK fixture (dtype=object safe)
# ---------------------------------------------------------------------------


def test_6_tournament_percentiles_null_position_group_and_zero_gk_fixture(s1d2_db):
    conn = s1d2_db
    # Fixture with ZERO Goalkeepers (all GK columns are NULL -> pandas reads as dtype=object)
    # Plus qualified & unqualified players with position_group IS NULL!
    for pid, pos_group, mins, goals in [
        (1, "Defender", 450, 1),
        (2, "Defender", 450, 2),
        (3, None, 450, 3),  # Qualified with position_group IS NULL -> formerly raised KeyError!
        (4, None, 90, 0),   # Unqualified with position_group IS NULL
    ]:
        _seed_player(conn, pid, pos_group, "D" if pos_group else "U")
        conn.execute(
            """
            INSERT INTO player_tournament_stats (
                player_id, season_id, tournament, team_id, appearances, started, minutes_played,
                goals, assists, saves, clean_sheets, goals_conceded_inside_box, goals_conceded_outside_box,
                high_claims, successful_runs_out, punches, rating, calculated_at
            ) VALUES (?, ?, 'Clausura', 1, 5, 5, ?, ?, 0, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 6.8, '2026-09-01')
            """,
            (pid, SEASON_ID, mins, goals),
        )
    conn.commit()

    report = compute_and_store_tournament_percentiles(
        conn, season_id=SEASON_ID, tournament="Clausura", tourney_matches=153, total_season_matches=306
    )
    assert report["gk_total"] == 0
    assert report["gk_qualified"] == 0

    for pid in (3, 4):
        ptp = conn.execute(
            "SELECT goals_pct, save_pct_pct, xt_total_pos_pct FROM player_tournament_percentiles WHERE player_id = ?",
            (pid,),
        ).fetchone()
        ptrp = conn.execute(
            "SELECT role_group, cohort_size, goals_pct FROM player_tournament_role_percentiles WHERE player_id = ?",
            (pid,),
        ).fetchone()
        assert ptp is not None
        assert ptp["goals_pct"] is None
        assert ptp["save_pct_pct"] is None
        assert ptp["xt_total_pos_pct"] is None
        assert ptrp["role_group"] is None
        assert ptrp["cohort_size"] == 0
        assert ptrp["goals_pct"] is None


# ---------------------------------------------------------------------------
# 7. role_metric_quality: GK clean_sheets_rate, 6 extra GK metrics & tie_share >= 0.90
# ---------------------------------------------------------------------------


def test_7_role_metric_quality_gk_metrics_clean_sheets_rate_and_tie_share(s1d2_db):
    conn = s1d2_db
    # Direct unit checks for compute_low_confidence_flag
    assert compute_low_confidence_flag(0.0, 25) == 0
    assert compute_low_confidence_flag(0.0, 24) == 1
    assert compute_low_confidence_flag(0.30, 25) == 1
    assert compute_low_confidence_flag(0.0, 25, tie_share=0.8425) == 0  # rating 2-dec ties must NOT false-positive
    assert compute_low_confidence_flag(0.0, 25, tie_share=0.90) == 1    # degenerate >= 90% ties flagged

    # Seed 25 qualified Goalkeepers with identical minutes (900) and clean_sheets (1 from match 1001 1-0),
    # but DISTINCT appearances (5 + i): clean_sheets_p90 would have tie_share=1.0 (low_confidence=1),
    # whereas clean_sheets_rate = 1 / (5 + i) has tie_share=0.0 (low_confidence=0) -> proves rate is evaluated!
    for i in range(1, 26):
        gk_id = 500 + i
        _seed_player(conn, gk_id, "Goalkeeper", "G")
        _seed_season_stats(
            conn, gk_id, minutes_played=900, appearances=5 + i,
            saves=20 + i, clean_sheets=1, gc_in=5 + i, gc_out=2,
            rating=6.5 + 0.03 * i, pass_pct=65.0 + i * 0.5, gd_pct=50.0, lb_pct=40.0 + i * 0.8,
            high_claims=5 + i, succ_runs_out=2 + i, punches=1 + i,
        )
        _seed_pms_attempts(
            conn, gk_id, match_id=1001, minutes_played=900, position="G",
            total_passes=200, gd_won=1, gd_lost=1, total_long_balls=60,
        )
        _seed_season_xt(conn, gk_id, xt_minutes=900, xt_total_p90=0.02 + 0.002 * i)

        cb_id = 600 + i
        _seed_player(conn, cb_id, "Defender", "CB")
        _seed_season_stats(
            conn, cb_id, minutes_played=900, appearances=10,
            goals=1 + (i % 3), assists=1, clean_sheets=None,
            rating=6.6 + 0.02 * i, pass_pct=78.0 + i * 0.4, gd_pct=52.0 + i * 0.5,
        )
        _seed_pms_attempts(
            conn, cb_id, match_id=1001, minutes_played=900, position="CB",
            total_passes=300, gd_won=30, gd_lost=20, total_long_balls=50,
        )
        _seed_season_xt(conn, cb_id, xt_minutes=900, xt_total_p90=0.05 + 0.004 * i)
    conn.commit()

    compute_and_store_percentiles(conn)
    compute_and_store_role_percentiles(conn)
    compute_and_store_xt_percentiles(conn, season_id=SEASON_ID)

    gk_rows = {
        r["metric"]: dict(r)
        for r in conn.execute(
            "SELECT metric, cohort_size, zero_share, tie_share, low_confidence "
            "FROM role_metric_quality WHERE role_group = 'Goalkeeper'"
        ).fetchall()
    }
    cb_rows = {
        r["metric"]: dict(r)
        for r in conn.execute(
            "SELECT metric, cohort_size, zero_share, tie_share, low_confidence "
            "FROM role_metric_quality WHERE role_group = 'Centre Back'"
        ).fetchall()
    }

    assert len(gk_rows) == EXPECTED_GK_QUALITY_METRICS == 26
    assert len(cb_rows) == EXPECTED_ROLE_QUALITY_METRICS == 20
    for extra_gk_m in (
        "save_pct", "goals_conceded_p90", "high_claims",
        "successful_runs_out", "punches", "accurate_long_balls_percentage",
    ):
        assert extra_gk_m in gk_rows
        assert gk_rows[extra_gk_m]["cohort_size"] == 25
        assert gk_rows[extra_gk_m]["low_confidence"] == 0
        assert extra_gk_m not in cb_rows

    # GK clean_sheets evaluated on clean_sheets_rate (apps = 5 + i distinct) -> tie_share == 0.0, low_confidence == 0
    assert gk_rows["clean_sheets"]["cohort_size"] == 25
    assert gk_rows["clean_sheets"]["zero_share"] == 0.0
    assert gk_rows["clean_sheets"]["tie_share"] == 0.0
    assert gk_rows["clean_sheets"]["low_confidence"] == 0
    # GK ground_duels_won_percentage (each GK had only 2 ground duels < 40) -> cohort_size=0, low_confidence=1
    assert gk_rows["ground_duels_won_percentage"]["cohort_size"] == 0
    assert gk_rows["ground_duels_won_percentage"]["low_confidence"] == 1
    # CB clean_sheets is NULL for all outfield players -> cohort_size=0, low_confidence=1
    assert cb_rows["clean_sheets"]["cohort_size"] == 0
    assert cb_rows["clean_sheets"]["low_confidence"] == 1
