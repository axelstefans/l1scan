"""
Deterministic Goalkeeper metrics helper (`clean_sheets` derivation and GK percentile constants).

Implements the Opta/Sofascore clean-sheet rule verified in audit P1:
a goalkeeper is credited with a clean sheet in a played match when they played
at least 60 minutes and conceded 0 goals during their on-pitch interval.
"""

import logging
import sqlite3
from typing import Optional, Set, Tuple
from scraper import config

logger = logging.getLogger(__name__)

MIN_CLEAN_SHEET_MINUTES = 60

GK_PERCENTILE_COLUMNS = [
    "save_pct_pct",
    "goals_conceded_p90_pct",
    "high_claims_pct",
    "successful_runs_out_pct",
    "punches_pct",
    "accurate_long_balls_percentage_pct",
]

INVERTED_METRICS: Set[str] = {"goals_conceded_p90"}


def _existing_tables(conn: sqlite3.Connection) -> Set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def _resolve_on_pitch_interval(
    conn: sqlite3.Connection,
    match_id: int,
    player_id: int,
    minutes_played: int,
    was_substitute: int,
    tables: Set[str],
) -> Tuple[int, int]:
    """
    Determine [start_minute, end_minute] that a goalkeeper spent on the pitch
    for a partial appearance (< 90 min).
    """
    if "match_substitution_incidents" in tables:
        subs = conn.execute(
            """
            SELECT player_in_id, player_out_id, minute
            FROM match_substitution_incidents
            WHERE match_id = ? AND (player_in_id = ? OR player_out_id = ?)
            ORDER BY minute ASC
            """,
            (match_id, player_id, player_id),
        ).fetchall()
        if subs:
            in_min = next((int(s[2]) for s in subs if s[0] == player_id and s[2] is not None), None)
            out_min = next((int(s[2]) for s in subs if s[1] == player_id and s[2] is not None), None)
            if in_min is not None and out_min is not None:
                return (in_min, out_min)
            if in_min is not None:
                return (in_min, 999)
            if out_min is not None:
                return (0, out_min)

    if "match_card_incidents" in tables:
        cards = conn.execute(
            """
            SELECT card_type, minute
            FROM match_card_incidents
            WHERE match_id = ? AND player_id = ?
            ORDER BY minute ASC
            """,
            (match_id, player_id),
        ).fetchall()
        for card_type, minute in cards:
            if minute is not None and "red" in str(card_type or "").lower():
                return (0, int(minute))

    if was_substitute == 0:
        return (0, int(minutes_played))
    return (max(0, 90 - int(minutes_played)), 999)


def _resolve_target_season_id(
    conn: sqlite3.Connection,
    season_id: Optional[int] = None,
) -> Optional[int]:
    if season_id is not None:
        return int(season_id)
    row = conn.execute(
        "SELECT MAX(season_id) FROM matches WHERE status = 'played'"
    ).fetchone()
    if row and row[0] is not None:
        return int(row[0])
    return int(config.SEASON_ID)


def compute_gk_clean_sheets_for_player(
    conn: sqlite3.Connection,
    player_id: int,
    tables: Optional[Set[str]] = None,
    season_id: Optional[int] = None,
) -> int:
    """
    Compute deterministic clean sheets count for a single goalkeeper across all
    played matches of the target season in `player_match_stats`.
    """
    tbls = tables if tables is not None else _existing_tables(conn)
    if not {"player_match_stats", "matches"}.issubset(tbls):
        return 0

    target_season = _resolve_target_season_id(conn, season_id)
    if target_season is None:
        return 0

    mrows = conn.execute(
        """
        SELECT
            pms.match_id,
            COALESCE(pms.minutes_played, 0) AS minutes_played,
            COALESCE(pms.was_substitute, 0) AS was_substitute,
            pms.team_id,
            m.home_team_id,
            m.away_team_id,
            m.home_score,
            m.away_score
        FROM player_match_stats pms
        JOIN matches m ON pms.match_id = m.match_id
        WHERE pms.player_id = ?
          AND COALESCE(pms.minutes_played, 0) >= ?
          AND m.status = 'played'
          AND m.season_id = ?
        """,
        (player_id, MIN_CLEAN_SHEET_MINUTES, target_season),
    ).fetchall()

    clean_sheets = 0
    has_goal_incidents = "match_goal_incidents" in tbls

    for mr in mrows:
        match_id = int(mr[0])
        mins = int(mr[1])
        was_sub = int(mr[2])
        team_id = mr[3]
        home_team_id, away_team_id = mr[4], mr[5]
        home_score, away_score = mr[6], mr[7]

        if home_score is None or away_score is None:
            continue

        is_home = team_id == home_team_id
        opp_team_id = away_team_id if is_home else home_team_id
        opp_score = int(away_score if is_home else home_score)

        if opp_score == 0:
            clean_sheets += 1
            continue

        if mins >= 90:
            continue

        # Partial appearance (>= 60 and < 90 min) in a match where opponent scored >= 1:
        # Credit clean sheet only when goal incidents exist and 0 opponent goals occurred on pitch.
        if not has_goal_incidents:
            continue

        opp_goals = conn.execute(
            """
            SELECT minute
            FROM match_goal_incidents
            WHERE match_id = ? AND team_id = ? AND minute IS NOT NULL
            """,
            (match_id, opp_team_id),
        ).fetchall()
        if not opp_goals:
            continue

        on_start, on_end = _resolve_on_pitch_interval(
            conn, match_id, player_id, mins, was_sub, tbls
        )
        goals_on_pitch = sum(1 for g in opp_goals if on_start <= int(g[0]) <= on_end)
        if goals_on_pitch == 0:
            clean_sheets += 1

    return clean_sheets


def compute_and_store_gk_clean_sheets(
    conn: sqlite3.Connection,
    season_id: Optional[int] = None,
) -> int:
    """
    Idempotently derive and persist `player_season_stats.clean_sheets` for all goalkeepers
    for the target season (`season_id` or latest played season).
    Returns the number of goalkeeper rows updated.
    """
    if not isinstance(conn, sqlite3.Connection):
        return 0

    tables = _existing_tables(conn)
    if not {"players", "player_season_stats", "player_match_stats", "matches"}.issubset(tables):
        logger.debug("Skipping GK clean_sheets derivation: required tables not present.")
        return 0

    target_season = _resolve_target_season_id(conn, season_id)

    gk_rows = conn.execute(
        """
        SELECT pss.player_id
        FROM player_season_stats pss
        JOIN players p ON pss.player_id = p.player_id
        WHERE p.position_group = 'Goalkeeper'
        """
    ).fetchall()

    if not gk_rows:
        return 0

    updates = []
    for row in gk_rows:
        pid = int(row[0])
        cs = compute_gk_clean_sheets_for_player(
            conn, pid, tables=tables, season_id=target_season
        )
        updates.append((cs, pid))

    cursor = conn.cursor()
    cursor.executemany(
        "UPDATE player_season_stats SET clean_sheets = ? WHERE player_id = ?",
        updates,
    )
    conn.commit()
    logger.info(
        "Derived and stored deterministic clean_sheets for %d goalkeepers (season_id=%s).",
        len(updates),
        target_season,
    )
    return len(updates)
