"""
Offline unit tests for Flashscore club-level discovery (`--flashscore-discover-teams`),
event filtering/deduplication, ±1-day Apertura DB matching, and CLI flag propagation.
Zero live HTTP requests are made.
"""

import json
import sqlite3
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from scraper.flashscore_client import FlashscoreClient, extract_team_events_from_text
from scraper.flashscore_mapping import KNOWN_FLASHSCORE_TEAMS
from scripts.sync_discovered_matches import (
    match_discovered_events_to_pending_db,
    run_sync,
)


def _ts(iso_utc: str) -> int:
    return int(datetime.strptime(iso_utc, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp())


@pytest.fixture
def apertura_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            short_name TEXT,
            flashscore_id TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE matches (
            match_id INTEGER PRIMARY KEY,
            home_team_id INTEGER,
            away_team_id INTEGER,
            match_date TEXT NOT NULL,
            round INTEGER,
            status TEXT NOT NULL,
            season_id INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE flashscore_match_team_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER,
            flashscore_event_id TEXT,
            team_id INTEGER,
            flashscore_team_id TEXT,
            period TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name) VALUES (?, ?, ?)",
        [
            (2311, "Alianza Lima", "Alianza Lima"),
            (2305, "Universitario de Deportes", "Universitario"),
            (2302, "Club Sporting Cristal", "Sporting Cristal"),
            (87854, "Universidad Técnica de Cajamarca", "UTC"),
        ],
    )
    # 2 pending Apertura matches + 1 already-synced Clausura match
    conn.executemany(
        "INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, status, season_id) VALUES (?, ?, ?, ?, ?, 'played', 88529)",
        [
            (15371001, 2311, 2305, "2026-03-15T01:00:00", 5),  # UTC next-day vs Lima 2026-03-14 20:00
            (15371002, 2302, 87854, "2026-04-10T20:00:00", 10),
            (16280900, 2305, 2311, "2026-09-20T20:00:00", 11),
        ],
    )
    conn.execute(
        "INSERT INTO flashscore_match_team_stats (match_id, flashscore_event_id, team_id, flashscore_team_id, period) VALUES (16280900, 'CLSync01', 2305, 'xhw3JTnU', 'ALL')"
    )
    conn.commit()
    yield conn
    conn.close()


def test_extract_team_events_filters_to_liga1_2026_only():
    ts_ap_1 = _ts("2026-03-14T23:30:00")
    ts_ap_2 = _ts("2026-04-10T20:00:00")
    ts_lib = _ts("2026-04-02T22:00:00")
    ts_2025 = _ts("2025-10-18T20:00:00")
    ts_fem = _ts("2026-05-05T15:00:00")

    feed_html = (
        f"~ZA÷SUDAMÉRICA: Copa Libertadores¬"
        f"~AA÷LibEvt01¬AD÷{ts_lib}¬AE÷Alianza Lima¬AF÷Boca Juniors¬"
        f"~ZA÷PERÚ: Liga 1 - Apertura¬"
        f"~AA÷ApEvt001¬AD÷{ts_ap_1}¬AE÷Alianza Lima¬AF÷Universitario¬PX÷tSWpiWmI¬PY÷xhw3JTnU¬"
        f"~AA÷ApEvt002¬AD÷{ts_ap_2}¬AE÷Sporting Cristal¬AF÷UTC¬"
        f"~AA÷Old2025A¬AD÷{ts_2025}¬AE÷Alianza Lima¬AF÷Universitario¬"
        f"~ZA÷PERÚ: Liga 1 Femenina¬"
        f"~AA÷FemEvt01¬AD÷{ts_fem}¬AE÷Alianza Lima F¬AF÷Universitario F¬"
    )

    events = extract_team_events_from_text(feed_html, target_year=2026, liga1_only=True)
    assert [e["event_id"] for e in events] == ["ApEvt001", "ApEvt002"]
    assert events[0]["home_name"] == "Alianza Lima"
    assert events[0]["away_name"] == "Universitario"
    assert events[0]["home_fs_id"] == "tSWpiWmI"
    assert events[0]["away_fs_id"] == "xhw3JTnU"
    assert events[0]["match_date"] == "2026-03-14T23:30:00"
    assert events[1]["home_name"] == "Sporting Cristal"
    assert events[1]["away_name"] == "UTC"


@patch("curl_cffi.requests.get")
def test_discover_league_teams_matches_deduplicates_across_clubs(mock_get):
    ts_ap = _ts("2026-03-14T23:30:00")
    resp_home = MagicMock(
        status_code=200,
        text=f"~ZA÷PERÚ: Liga 1 - Apertura¬~AA÷Shared01¬AD÷{ts_ap}¬AE÷Alianza Lima¬AF÷Universitario¬",
    )
    resp_away = MagicMock(
        status_code=200,
        text=(
            f"~ZA÷PERÚ: Liga 1 - Apertura¬"
            f"~AA÷Shared01¬AD÷{ts_ap}¬AE÷Alianza Lima¬AF÷Universitario¬PX÷tSWpiWmI¬PY÷xhw3JTnU¬"
            f"~AA÷UniOnly2¬AD÷{_ts('2026-04-01T20:00:00')}¬AE÷Universitario¬AF÷Melgar¬"
        ),
    )
    mock_get.side_effect = [resp_home, resp_away]

    subset_teams = {
        "tSWpiWmI": KNOWN_FLASHSCORE_TEAMS["tSWpiWmI"],
        "xhw3JTnU": KNOWN_FLASHSCORE_TEAMS["xhw3JTnU"],
    }
    client = FlashscoreClient()
    events = client.discover_league_teams_matches(teams_map=subset_teams, delay_range=(0.0, 0.0))

    assert [e["event_id"] for e in events] == ["Shared01", "UniOnly2"]
    # Enriched fs IDs from second club page
    assert events[0]["home_fs_id"] == "tSWpiWmI"
    assert events[0]["away_fs_id"] == "xhw3JTnU"
    assert mock_get.call_count == 2
    assert "/equipo/alianza-lima/tSWpiWmI/resultados/" in mock_get.call_args_list[0][0][0]
    assert "/equipo/universitario/xhw3JTnU/resultados/" in mock_get.call_args_list[1][0][0]

    # Verify the 8 corrected canonical Flashscore.pe URL slugs
    expected_fixed_slugs = {
        "EsfgJz9N": "ad-tarma",
        "bXJtZt18": "juan-pablo-ii",
        "rVwaK9XN": "sporting-cristal",
        "GlLFjAIU": "alianza-atl",
        "6o4srhvP": "atletico-grau",
        "hfMxvE6a": "los-chankas",
        "OtSVKjtb": "moquegua",
        "6cko2SpQ": "utc",
    }
    for fs_id, expected_slug in expected_fixed_slugs.items():
        assert KNOWN_FLASHSCORE_TEAMS[fs_id]["flashscore_slug"] == expected_slug


@patch("curl_cffi.requests.get")
def test_discover_league_teams_matches_stops_on_circuit_breaker(mock_get):
    resp_429 = MagicMock(status_code=429, text="")
    mock_get.return_value = resp_429

    subset_teams = {
        "tSWpiWmI": KNOWN_FLASHSCORE_TEAMS["tSWpiWmI"],
        "xhw3JTnU": KNOWN_FLASHSCORE_TEAMS["xhw3JTnU"],
    }
    client = FlashscoreClient()
    events = client.discover_league_teams_matches(teams_map=subset_teams, delay_range=(0.0, 0.0))

    assert events == []
    assert client.circuit_breaker_triggered is True
    assert mock_get.call_count == 1


def test_match_discovered_events_to_pending_db_with_date_tolerance(apertura_db):
    discovered = [
        # Exact ±1 day offset (2026-03-14 vs DB 2026-03-15 UTC)
        {"event_id": "ApEvt001", "match_date": "2026-03-14T23:30:00", "home_name": "Alianza Lima", "away_name": "Universitario"},
        # Exact date with alias "UTC" -> "Universidad Técnica de Cajamarca"
        {"event_id": "ApEvt002", "match_date": "2026-04-10T20:00:00", "home_name": "Sporting Cristal", "away_name": "UTC"},
        # Out-of-tolerance date (> 1 day off) -> must NOT match
        {"event_id": "WrongDt1", "match_date": "2026-04-14T20:00:00", "home_name": "Sporting Cristal", "away_name": "UTC"},
        # Already-synced Clausura match -> must NOT match pending
        {"event_id": "CLSync01", "match_date": "2026-09-20T20:00:00", "home_name": "Universitario", "away_name": "Alianza Lima"},
    ]

    report = match_discovered_events_to_pending_db(apertura_db, discovered, season_id=88529, date_tolerance_days=1)

    assert report["pending_db_total"] == 2
    assert report["pending_apertura_total"] == 2
    assert report["pending_clausura_total"] == 0
    assert report["matched_total"] == 2
    assert report["matched_apertura"] == 2
    assert report["matched_event_ids"] == ["ApEvt001", "ApEvt002"]
    assert report["event_metadata"]["ApEvt001"]["match_id"] == 15371001
    assert report["event_metadata"]["ApEvt002"]["match_id"] == 15371002
    assert report["unmatched_discovered_events"] == 2


def test_run_sync_discover_teams_dry_run_and_merge_no_duplicates(tmp_path):
    db_file = tmp_path / "apertura_test.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE teams (team_id INTEGER PRIMARY KEY, name TEXT NOT NULL, short_name TEXT, flashscore_id TEXT)")
    conn.execute("CREATE TABLE matches (match_id INTEGER PRIMARY KEY, home_team_id INTEGER, away_team_id INTEGER, match_date TEXT NOT NULL, round INTEGER, status TEXT NOT NULL, season_id INTEGER)")
    conn.execute("CREATE TABLE flashscore_match_team_stats (id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER, flashscore_event_id TEXT, team_id INTEGER, flashscore_team_id TEXT, period TEXT)")
    conn.executemany(
        "INSERT INTO teams (team_id, name, short_name) VALUES (?, ?, ?)",
        [
            (2311, "Alianza Lima", "Alianza Lima"),
            (2305, "Universitario de Deportes", "Universitario"),
            (2302, "Club Sporting Cristal", "Sporting Cristal"),
            (87854, "Universidad Técnica de Cajamarca", "UTC"),
        ],
    )
    conn.executemany(
        "INSERT INTO matches (match_id, home_team_id, away_team_id, match_date, round, status, season_id) VALUES (?, ?, ?, ?, ?, 'played', 88529)",
        [
            (15371001, 2311, 2305, "2026-03-15T01:00:00", 5),
            (15371002, 2302, 87854, "2026-04-10T20:00:00", 10),
            (16280900, 2305, 2311, "2026-09-20T20:00:00", 11),
        ],
    )
    conn.execute(
        "INSERT INTO flashscore_match_team_stats (match_id, flashscore_event_id, team_id, flashscore_team_id, period) VALUES (16280900, 'CLSync01', 2305, 'xhw3JTnU', 'ALL')"
    )
    conn.commit()
    conn.close()

    events_file = tmp_path / "discovered_matches.json"
    events_file.write_text(json.dumps(["CLSync01"]), encoding="utf-8")

    mock_client = MagicMock()
    mock_client.circuit_breaker_triggered = False
    mock_client.discover_league_teams_matches.return_value = [
        {"event_id": "ApEvt001", "match_date": "2026-03-14T23:30:00", "home_name": "Alianza Lima", "away_name": "Universitario"},
        {"event_id": "ApEvt002", "match_date": "2026-04-10T20:00:00", "home_name": "Sporting Cristal", "away_name": "UTC"},
    ]

    # 1. Dry-run: must report matched Apertura count WITHOUT mutating JSON or calling sync_batch_matches
    dry_summary = run_sync(
        db_path=str(db_file),
        events_file=str(events_file),
        client=mock_client,
        discover_teams=True,
        dry_run=True,
    )

    assert dry_summary["dry_run"] is True
    assert dry_summary["team_discovery"]["matched_apertura"] == 2
    assert dry_summary["team_discovery"]["pending_apertura_total"] == 2
    assert dry_summary["newly_discovered"] == 2
    assert dry_summary["queued_count"] == 2
    mock_client.sync_batch_matches.assert_not_called()
    # File untouched on disk in dry-run
    assert json.loads(events_file.read_text(encoding="utf-8")) == ["CLSync01"]

    # 2. Real sync: merges without duplicates, preserves existing CLSync01, passes event_metadata
    mock_client.sync_batch_matches.return_value = [
        {"event_id": "ApEvt001", "success": True, "rows_inserted": 6, "match_id": 15371001},
        {"event_id": "ApEvt002", "success": True, "rows_inserted": 6, "match_id": 15371002},
    ]
    real_summary = run_sync(
        db_path=str(db_file),
        events_file=str(events_file),
        client=mock_client,
        discover_teams=True,
        dry_run=False,
    )

    assert real_summary["processed_count"] == 2
    assert real_summary["matches_linked_count"] == 2
    assert json.loads(events_file.read_text(encoding="utf-8")) == ["CLSync01", "ApEvt001", "ApEvt002"]
    call_kwargs = mock_client.sync_batch_matches.call_args[1]
    assert call_kwargs["event_ids"] == ["ApEvt001", "ApEvt002"]
    assert call_kwargs["event_metadata"]["ApEvt001"]["match_id"] == 15371001
    assert call_kwargs["event_metadata"]["ApEvt002"]["match_id"] == 15371002


@patch("scraper.run.print_summary_report")
@patch("scraper.run.run_sync")
@patch("scraper.run.SofaScoreAPIClient")
@patch("scraper.run.run_migrations")
@patch("scraper.run.get_connection")
def test_scraper_run_cli_passes_flashscore_discover_teams_flag(
    mock_conn, mock_mig, mock_sofa, mock_run_sync, mock_print
):
    from scraper.run import main

    mock_run_sync.return_value = {"dry_run": True}

    # With --flashscore-discover-teams
    main(["--flashscore-only", "--flashscore-discover-teams", "--flashscore-dry-run"])
    assert mock_run_sync.call_args[1]["discover_teams"] is True
    assert mock_run_sync.call_args[1]["dry_run"] is True

    # Without --flashscore-discover-teams (existing behavior & kwargs intact)
    main(["--flashscore-only", "--flashscore-dry-run"])
    assert "discover_teams" not in mock_run_sync.call_args[1]
    assert mock_run_sync.call_args[1]["dry_run"] is True
