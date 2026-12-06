"""
Offline unit tests for Sub-phase S1B (Reproducible xG pipeline + batch alignment).

All tests run strictly offline on in-memory / tmp_path SQLite databases migrated
via `run_migrations` — zero network calls and zero writes to `liga1.db`.
"""

import os
import sqlite3
from unittest.mock import MagicMock

import joblib
import numpy as np
import pandas as pd
import pytest

from scraper.db import run_migrations
from scraper.sources.gk_metrics import (
    compute_and_store_gk_clean_sheets,
    compute_gk_clean_sheets_for_player,
)
from scraper.sources.shotmap import (
    MODEL_VERSION,
    PENALTY_XG,
    calculate_and_store_pending_xg,
    group_shot_situation,
    scrape_and_store_shotmaps,
)
from scraper.sources.team_metrics import (
    XT_PRESERVED_COLUMNS,
    recompute_all_team_metrics,
    recompute_match_team_metrics,
)
from scraper.sources.xg_aggregation import backfill_xg
from scripts.train_xg_model import (
    FEATURE_COLUMNS,
    build_xgb_pipeline,
    compute_ece,
)

MIGRATIONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "migrations"))


def _create_migrated_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    run_migrations(conn, MIGRATIONS_DIR)
    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name, scraped_at) VALUES (?, ?, ?, '2026-01-01')",
        [
            (1, "Club Local", "LOC"),
            (2, "Club Visita", "VIS"),
        ],
    )
    conn.executemany(
        "INSERT INTO players (player_id, team_id, name, position, position_group, scraped_at) VALUES (?, ?, ?, ?, ?, '2026-01-01')",
        [
            (10, 1, "Delantero Local", "ST", "Forward"),
            (11, 1, "Defensa Local", "CB", "Defender"),
            (20, 2, "Delantero Visita", "ST", "Forward"),
            (99, 1, "Arquero Local", "G", "Goalkeeper"),
        ],
    )
    conn.commit()
    return conn


def _train_tiny_pipeline(tmp_path) -> str:
    """Trains a tiny deterministic native XGBoost pipeline with fast-break preserved."""
    rows = []
    rng = np.random.default_rng(42)
    situations = ["assisted", "corner", "fast-break", "free-kick", "regular", "set-piece"]
    body_parts = ["right-foot", "left-foot", "head", "other"]
    for i in range(180):
        sit = situations[i % len(situations)]
        bp = body_parts[i % len(body_parts)]
        dist = float(rng.uniform(4.0, 28.0))
        angle = float(rng.uniform(0.1, 1.2))
        prob = 0.45 if (dist < 12.0 and sit == "fast-break") else (0.25 if dist < 12.0 else 0.05)
        y = int(rng.random() < prob)
        rows.append(
            {
                "distance_m": dist,
                "angle_rad": angle,
                "body_part": bp,
                "situation_grouped": sit,
                "y": y,
            }
        )
    df = pd.DataFrame(rows)
    pipe = build_xgb_pipeline(max_depth=2, min_child_weight=2.0, reg_lambda=2.0, n_estimators=20)
    pipe.fit(df[FEATURE_COLUMNS], df["y"].to_numpy())
    model_path = str(tmp_path / "tiny_xg_pipeline.pkl")
    joblib.dump(pipe, model_path)
    return model_path


def test_group_shot_situation_preserves_fast_break_and_pipeline_has_no_scaler(tmp_path):
    assert group_shot_situation("fast-break") == "fast-break"
    assert group_shot_situation("regular") == "regular"
    assert group_shot_situation("throw-in-set-piece") == "set-piece"
    assert group_shot_situation("assisted") == "assisted"
    assert group_shot_situation(None) is None

    model_path = _train_tiny_pipeline(tmp_path)
    pipe = joblib.load(model_path)

    # Confirm no StandardScaler in tree-based preprocessor and 'fast-break' is a dedicated OHE category
    pre = pipe.named_steps["preprocessor"]
    num_spec = next(trans for name, trans, _cols in pre.transformers if name == "num")
    assert num_spec == "passthrough"
    assert not isinstance(pre.named_transformers_["num"], type(None))
    assert type(pre.named_transformers_["num"]).__name__ != "StandardScaler"

    cat_encoder = pre.named_transformers_["cat"]
    sit_categories = set(cat_encoder.categories_[1].tolist())
    assert "fast-break" in sit_categories
    assert "regular" in sit_categories

    # Confirm compute_ece sanity
    ece = compute_ece(np.array([0, 0, 1, 1]), np.array([0.0, 0.0, 1.0, 1.0]))
    assert ece == pytest.approx(0.0)


def test_shotmap_xg_excludes_own_goals_filters_played_preserves_penalty_and_null_coords(tmp_path):
    conn = _create_migrated_db()
    try:
        model_path = _train_tiny_pipeline(tmp_path)

        # Match 1001: played; Match 1002: postponed (must be ignored)
        conn.executemany(
            """
            INSERT INTO matches (
                match_id, season_id, match_date, round, home_team_id, away_team_id,
                home_score, away_score, status, scraped_at
            ) VALUES (?, 88529, ?, 1, 1, 2, 2, 1, ?, '2026-03-01')
            """,
            [
                (1001, "2026-03-01", "played"),
                (1002, "2026-03-08", "postponed"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO player_match_stats (
                player_id, match_id, team_id, minutes_played, was_substitute, position, expected_goals, scraped_at
            ) VALUES (?, ?, ?, 90, 0, ?, 0.0, '2026-03-01')
            """,
            [
                (10, 1001, 1, "ST"),
                (11, 1001, 1, "CB"),
                (20, 1001, 2, "ST"),
                (10, 1002, 1, "ST"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO player_season_stats (player_id, team_id, appearances, minutes_played, expected_goals, scraped_at)
            VALUES (?, ?, 1, 90, 0.0, '2026-03-01')
            """,
            [
                (10, 1),
                (11, 1),
                (20, 2),
            ],
        )

        # Shots in match 1001 (played) & 1002 (postponed):
        # 1: valid fast-break shot by home striker (player 10, is_home=1)
        # 2: valid penalty by home striker (player 10, is_home=1) -> 0.79
        # 3: OWN GOAL by home defender (player 11, team=1, but is_home=0 -> credited to away) -> 0.0 xG
        # 4: missing coordinates shot by away striker (player 20, is_home=0) -> NULL xG
        # 5: shot in postponed match 1002 -> must NOT be stored in player_shots_xg
        conn.executemany(
            """
            INSERT INTO player_shots (
                shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part,
                coord_x, coord_y, distance_m, angle_rad, scraped_at
            ) VALUES (?, ?, ?, 88529, ?, ?, ?, ?, ?, ?, ?, ?, '2026-03-01')
            """,
            [
                (1, 10, 1001, 1, "goal", "fast-break", "right-foot", 10.0, 50.0, 10.5, 0.65),
                (2, 10, 1001, 1, "goal", "penalty", "right-foot", 11.5, 50.0, 11.0, 0.62),
                (3, 11, 1001, 0, "goal", "regular", "head", 5.0, 48.0, 5.4, 1.15),
                (4, 20, 1001, 0, "miss", "regular", "left-foot", None, None, None, None),
                (5, 10, 1002, 1, "goal", "regular", "right-foot", 9.0, 50.0, 9.45, 0.72),
            ],
        )
        conn.commit()

        count = calculate_and_store_pending_xg(conn, model_path=model_path, force_all=True)
        assert count == 4  # postponed shot 5 excluded

        rows = {
            r["shot_id"]: dict(r)
            for r in conn.execute("SELECT shot_id, calculated_xg, model_version FROM player_shots_xg").fetchall()
        }
        assert set(rows.keys()) == {1, 2, 3, 4}
        assert all(r["model_version"] == MODEL_VERSION for r in rows.values())

        # Shot 1: valid 4-decimal prediction in (0, 1)
        s1_xg = rows[1]["calculated_xg"]
        assert s1_xg is not None and 0.0 < s1_xg < 1.0
        assert round(s1_xg, 4) == s1_xg

        # Shot 2: exact PENALTY_XG = 0.79
        assert rows[2]["calculated_xg"] == pytest.approx(PENALTY_XG, abs=1e-9)

        # Shot 3: own goal explicitly assigned 0.0
        assert rows[3]["calculated_xg"] == 0.0

        # Shot 4: missing coordinates -> NULL (never fabricated as (0,0) or 0.0)
        assert rows[4]["calculated_xg"] is None

        # Now run backfill_xg (without downstream xT/percentiles) and verify aggregation
        # Even if we artificially poison shot 3 (own goal) and shot 5 (postponed) in player_shots_xg,
        # xg_aggregation & team_metrics must STILL exclude them!
        backfill_xg(conn, force_all=True, recompute_downstream=False, model_path=model_path)

        p10_match_xg = conn.execute(
            "SELECT expected_goals FROM player_match_stats WHERE match_id = 1001 AND player_id = 10"
        ).fetchone()[0]
        p11_match_xg = conn.execute(
            "SELECT expected_goals FROM player_match_stats WHERE match_id = 1001 AND player_id = 11"
        ).fetchone()[0]
        p10_season_xg = conn.execute(
            "SELECT expected_goals FROM player_season_stats WHERE player_id = 10"
        ).fetchone()[0]
        p11_season_xg = conn.execute(
            "SELECT expected_goals FROM player_season_stats WHERE player_id = 11"
        ).fetchone()[0]

        expected_p10 = round(s1_xg + PENALTY_XG, 4)
        assert p10_match_xg == pytest.approx(expected_p10, abs=1e-6)
        assert p10_season_xg == pytest.approx(expected_p10, abs=1e-6)
        assert p11_match_xg == 0.0
        assert p11_season_xg == 0.0

        tmm_home = dict(
            conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 1001 AND team_id = 1").fetchone()
        )
        tmm_away = dict(
            conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 1001 AND team_id = 2").fetchone()
        )
        assert tmm_home["xg_for"] == pytest.approx(expected_p10, abs=1e-6)
        assert tmm_home["npxg_for"] == pytest.approx(round(s1_xg, 4), abs=1e-6)
        # Away side only had an own goal from home CB (shot 3) and a NULL-coord shot (shot 4) -> 0.0 xG
        assert tmm_away["xg_for"] == 0.0
        assert tmm_away["npxg_for"] == 0.0
        # Postponed match 1002 must NOT appear in team_match_metrics
        assert conn.execute("SELECT COUNT(*) FROM team_match_metrics WHERE match_id = 1002").fetchone()[0] == 0
    finally:
        conn.close()


def test_scrape_and_store_shotmaps_does_not_default_missing_coords_to_zero():
    conn = _create_migrated_db()
    try:
        conn.execute(
            """
            INSERT INTO matches (
                match_id, season_id, match_date, round, home_team_id, away_team_id,
                home_score, away_score, status, scraped_at
            ) VALUES (2001, 88529, '2026-03-01', 1, 1, 2, 1, 0, 'played', '2026-03-01')
            """
        )
        conn.commit()

        fake_client = MagicMock()
        fake_client._polite_get.return_value = {
            "shotmap": [
                {
                    "id": 9001,
                    "player": {"id": 10},
                    "isHome": True,
                    "shotType": "miss",
                    "situation": "fast-break",
                    "bodyPart": "right-foot",
                    # Missing playerCoordinates entirely -> must store NULL, never (0, 0)
                },
                {
                    "id": 9002,
                    "player": {"id": 10},
                    "isHome": True,
                    "shotType": "goal",
                    "situation": "fast-break",
                    "bodyPart": "right-foot",
                    "playerCoordinates": {"x": 10.0, "y": 50.0},
                },
            ]
        }

        inserted = scrape_and_store_shotmaps(conn, fake_client, test_mode=True)
        assert inserted == 2

        s_null = dict(conn.execute("SELECT * FROM player_shots WHERE shot_id = 9001").fetchone())
        assert s_null["coord_x"] is None
        assert s_null["coord_y"] is None
        assert s_null["distance_m"] is None
        assert s_null["angle_rad"] is None

        s_ok = dict(conn.execute("SELECT * FROM player_shots WHERE shot_id = 9002").fetchone())
        assert s_ok["coord_x"] == 10.0
        assert s_ok["coord_y"] == 50.0
        assert s_ok["distance_m"] == pytest.approx(10.5, abs=1e-6)
    finally:
        conn.close()


def test_team_metrics_preserves_xt_columns_and_aligns_fifa_box_and_passes_into_box():
    conn = _create_migrated_db()
    try:
        conn.executemany(
            """
            INSERT INTO matches (
                match_id, season_id, match_date, round, home_team_id, away_team_id,
                home_score, away_score, status, scraped_at
            ) VALUES (?, 88529, ?, 1, 1, 2, 1, 0, 'played', '2026-03-01')
            """,
            [
                (3001, "2026-03-01"),
                (3002, "2026-03-08"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, scraped_at)
            VALUES (?, ?, ?, 90, 0, 'ST', '2026-03-01')
            """,
            [
                (10, 3001, 1),
                (11, 3001, 1),
                (20, 3001, 2),
                (10, 3002, 1),
                (20, 3002, 2),
            ],
        )

        # Match 3001 shots:
        # 1) Corner of FIFA box: coord_x=14.0 (x_m=14.7<=16.5), coord_y=23.0 (|y_m-34|=18.36<=20.16),
        #    distance_m=23.52 > 16.5 -> MUST be shots_inside_box=1 under FIFA rectangle!
        #    Also situation IS NULL -> MUST be included in npxg_for via LOWER(COALESCE(situation,'')) != 'penalty'!
        # 2) Outside FIFA box width: coord_x=10.0 (10.5m), coord_y=15.0 (|10.2-34|=23.8 > 20.16) -> shots_outside_box=1
        # 3) Penalty shot by home -> included in xg_for, excluded from npxg_for
        # 4) Own goal by home CB (player 11, team=1, is_home=0) with poisoned non-zero psx -> excluded from away xg_for!
        conn.executemany(
            """
            INSERT INTO player_shots (
                shot_id, player_id, match_id, season_id, is_home, shot_type, situation, body_part,
                coord_x, coord_y, distance_m, angle_rad, scraped_at
            ) VALUES (?, ?, 3001, 88529, ?, ?, ?, 'right-foot', ?, ?, ?, 0.4, '2026-03-01')
            """,
            [
                (31, 10, 1, "save", None, 14.0, 23.0, 23.52),
                (32, 10, 1, "miss", "regular", 10.0, 15.0, 26.01),
                (33, 10, 1, "goal", "penalty", 11.5, 50.0, 11.00),
                (34, 11, 0, "goal", "regular", 6.0, 50.0, 6.30),
            ],
        )
        conn.executemany(
            "INSERT INTO player_shots_xg (shot_id, calculated_xg, model_version, calculated_at) VALUES (?, ?, ?, '2026-03-01')",
            [
                (31, 0.1234, MODEL_VERSION),
                (32, 0.0500, MODEL_VERSION),
                (33, 0.7900, MODEL_VERSION),
                (34, 0.4500, MODEL_VERSION),  # Poisoned value to prove team_metrics excludes own goals in SQL too
            ],
        )

        # Match 3001 passes by home team (player 10):
        # - Pass A: outside box (75, 50) -> inside box (90, 50), successful -> COUNTS
        # - Pass B: outside box flank (86, 15) -> inside box (90, 50), successful -> COUNTS
        # - Pass C: INSIDE box (88, 40) -> inside box (92, 50), successful -> EXCLUDED (internal box pass)
        # - Pass D: outside box (75, 50) -> inside box (90, 50), unsuccessful -> EXCLUDED
        conn.executemany(
            """
            INSERT INTO player_passes (
                match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at
            ) VALUES (3001, 10, ?, ?, ?, ?, ?, '2026-03-01')
            """,
            [
                (75.0, 50.0, 90.0, 50.0, 1),
                (86.0, 15.0, 90.0, 50.0, 1),
                (88.0, 40.0, 92.0, 50.0, 1),
                (75.0, 50.0, 90.0, 50.0, 0),
            ],
        )
        conn.commit()

        # First compute
        assert recompute_all_team_metrics(conn, season_id=88529) == 4

        # Populate xt_* columns (including explicit NULLs on match 3002 to verify NULL preservation)
        conn.execute(
            """
            UPDATE team_match_metrics
            SET xt_pass_pos = 1.2345, xt_carry_pos = 0.4567, xt_total_pos = 1.6912,
                xt_total_net = 1.1111, xt_against_pos = 0.8888, xt_against_net = 0.7777
            WHERE match_id = 3001 AND team_id = 1
            """
        )
        conn.execute(
            """
            UPDATE team_match_metrics
            SET xt_pass_pos = NULL, xt_carry_pos = NULL, xt_total_pos = NULL,
                xt_total_net = NULL, xt_against_pos = NULL, xt_against_net = NULL
            WHERE match_id = 3002 AND team_id = 1
            """
        )
        conn.commit()

        # Recompute all + recompute single match -> xt_* MUST be preserved verbatim
        assert recompute_all_team_metrics(conn, season_id=88529) == 4
        assert recompute_match_team_metrics(conn, 3001) == 2

        home_3001 = dict(
            conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 3001 AND team_id = 1").fetchone()
        )
        away_3001 = dict(
            conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 3001 AND team_id = 2").fetchone()
        )
        home_3002 = dict(
            conn.execute("SELECT * FROM team_match_metrics WHERE match_id = 3002 AND team_id = 1").fetchone()
        )

        # FIFA box geometry (shots 31 & 33 inside, shot 32 outside)
        assert home_3001["shots_inside_box_for"] == 2
        assert home_3001["shots_outside_box_for"] == 1
        # External-origin passes_into_box (Pass A + Pass B only; Pass C excluded)
        assert home_3001["passes_into_box"] == 2
        # xg_for & npxg_for with NULL situation preserved and own goal excluded
        assert home_3001["xg_for"] == pytest.approx(0.9634, abs=1e-6)
        assert home_3001["npxg_for"] == pytest.approx(0.1734, abs=1e-6)
        assert away_3001["xg_for"] == 0.0
        assert away_3001["npxg_for"] == 0.0

        # Exact xt_* preservation (non-null and NULL)
        assert home_3001["xt_pass_pos"] == pytest.approx(1.2345, abs=1e-9)
        assert home_3001["xt_carry_pos"] == pytest.approx(0.4567, abs=1e-9)
        assert home_3001["xt_total_pos"] == pytest.approx(1.6912, abs=1e-9)
        assert home_3001["xt_total_net"] == pytest.approx(1.1111, abs=1e-9)
        assert home_3001["xt_against_pos"] == pytest.approx(0.8888, abs=1e-9)
        assert home_3001["xt_against_net"] == pytest.approx(0.7777, abs=1e-9)
        for col in XT_PRESERVED_COLUMNS:
            assert home_3002[col] is None
    finally:
        conn.close()


def test_gk_metrics_filters_clean_sheets_by_season_id():
    conn = _create_migrated_db()
    try:
        conn.execute(
            """
            INSERT INTO player_season_stats (player_id, team_id, appearances, minutes_played, clean_sheets, scraped_at)
            VALUES (99, 1, 2, 180, NULL, '2026-03-01')
            """
        )
        # 2 clean sheets in 2025 (season_id=70962), 1 clean sheet in 2026 (season_id=88529)
        conn.executemany(
            """
            INSERT INTO matches (
                match_id, season_id, match_date, round, home_team_id, away_team_id,
                home_score, away_score, status, scraped_at
            ) VALUES (?, ?, ?, 1, 1, 2, 1, 0, 'played', '2026-01-01')
            """,
            [
                (4001, 70962, "2025-05-01"),
                (4002, 70962, "2025-05-08"),
                (4003, 88529, "2026-03-01"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO player_match_stats (player_id, match_id, team_id, minutes_played, was_substitute, position, scraped_at)
            VALUES (99, ?, 1, 90, 0, 'G', '2026-01-01')
            """,
            [(4001,), (4002,), (4003,)],
        )
        conn.commit()

        # Explicit season_id filtering
        assert compute_gk_clean_sheets_for_player(conn, 99, season_id=70962) == 2
        assert compute_gk_clean_sheets_for_player(conn, 99, season_id=88529) == 1

        # Default resolves latest played season (88529) -> must NOT include 2025 clean sheets
        updated = compute_and_store_gk_clean_sheets(conn)
        assert updated == 1
        stored = conn.execute("SELECT clean_sheets FROM player_season_stats WHERE player_id = 99").fetchone()[0]
        assert stored == 1
    finally:
        conn.close()
