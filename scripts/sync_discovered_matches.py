"""
Orchestrator script to synchronize discovered Flashscore matches into SQLite.

Reads discovered event IDs from JSON, filters out already synced events,
and processes pending matches using FlashscoreClient with defensive rate limiting,
cooldown blocks, and circuit breaker protection.
"""

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scraper.db import get_connection
from scraper.flashscore_client import (
    FlashscoreClient,
    discover_tournament_matches,
    extract_event_ids_from_text,
)
from scraper.flashscore_mapping import KNOWN_FLASHSCORE_TEAMS, FLASHSCORE_TO_TEAM_ID

DEFAULT_EVENTS_FILE = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "discovered_matches.json")
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("sync_discovered_matches")


def load_discovered_events(json_path: str) -> List[str]:
    """Loads list of discovered Flashscore event IDs from a JSON file."""
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"Discovered matches file not found: {json_path}")
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list of event IDs in {json_path}, got {type(data)}")
    return [str(item).strip() for item in data if item]


def merge_discovered_events(events_file: str, new_ids: List[str]) -> Tuple[List[str], int]:
    """
    Merges newly discovered event IDs into the events JSON file without losing existing IDs.
    Preserves original ID order, appends newly discovered IDs, and persists updates to disk.

    Args:
        events_file: Path to JSON file storing event IDs.
        new_ids: List of newly discovered event IDs.

    Returns:
        Tuple of (merged_list_of_ids, count_of_newly_added_ids).
    """
    existing_ids: List[str] = []
    if os.path.exists(events_file):
        try:
            existing_ids = load_discovered_events(events_file)
        except Exception as e:
            logger.warning(f"Could not load existing events from {events_file}: {e}")
            existing_ids = []

    existing_set = set(existing_ids)
    added_count = 0
    merged_list = list(existing_ids)

    for eid in new_ids:
        if eid not in existing_set:
            existing_set.add(eid)
            merged_list.append(eid)
            added_count += 1

    if added_count > 0:
        dir_path = os.path.dirname(os.path.abspath(events_file))
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
        with open(events_file, "w", encoding="utf-8") as f:
            json.dump(merged_list, f, indent=4)
            f.write("\n")
        logger.info(
            f"Merged {added_count} new event IDs into {events_file} (Total: {len(merged_list)})"
        )

    return merged_list, added_count


def get_synced_event_ids(conn: sqlite3.Connection) -> Set[str]:
    """Retrieves set of flashscore_event_id already stored in flashscore_match_team_stats."""
    try:
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT DISTINCT flashscore_event_id FROM flashscore_match_team_stats WHERE flashscore_event_id IS NOT NULL"
        ).fetchall()
        return {r[0] for r in rows if r[0]}
    except sqlite3.OperationalError as e:
        logger.warning(f"Could not query flashscore_match_team_stats: {e}")
        return set()


def _normalize_club_name(name: Optional[str]) -> str:
    """Normalize club name for deterministic matching (lowercase, no accents, alphanumeric spaces)."""
    if not name:
        return ""
    nfkd = unicodedata.normalize("NFD", str(name))
    no_accents = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", no_accents).lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def _build_normalized_team_lookup(conn: Optional[sqlite3.Connection] = None) -> Dict[str, int]:
    """Builds normalized name/alias -> internal team_id lookup from KNOWN_FLASHSCORE_TEAMS and DB."""
    lookup: Dict[str, int] = {}
    for _fs_id, info in KNOWN_FLASHSCORE_TEAMS.items():
        tid = info.get("team_id")
        if tid is None:
            continue
        candidates = [info.get("name"), info.get("short_name"), info.get("slug")] + list(info.get("aliases", []))
        for cand in candidates:
            norm = _normalize_club_name(cand)
            if norm:
                lookup[norm] = int(tid)

    if conn is not None:
        try:
            for row in conn.execute("SELECT team_id, name, short_name FROM teams").fetchall():
                tid = int(row[0])
                for cand in (row[1], row[2]):
                    norm = _normalize_club_name(cand)
                    if norm and norm not in lookup:
                        lookup[norm] = tid
        except sqlite3.OperationalError:
            pass
    return lookup


def _resolve_team_id_from_event_side(
    fs_team_id: Optional[str],
    team_name: Optional[str],
    name_lookup: Dict[str, int],
) -> Optional[int]:
    if fs_team_id and fs_team_id in FLASHSCORE_TO_TEAM_ID:
        return FLASHSCORE_TO_TEAM_ID[fs_team_id]
    norm = _normalize_club_name(team_name)
    if not norm:
        return None
    if norm in name_lookup:
        return name_lookup[norm]
    for alias_norm, tid in name_lookup.items():
        if len(alias_norm) >= 4 and (alias_norm in norm or norm in alias_norm):
            return tid
    return None


def _parse_date_day(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str or len(str(date_str)) < 10:
        return None
    try:
        return datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
    except ValueError:
        return None


def match_discovered_events_to_pending_db(
    conn: sqlite3.Connection,
    discovered_events: List[Dict[str, Any]],
    season_id: int = 88529,
    date_tolerance_days: int = 1,
) -> Dict[str, Any]:
    """
    Matches structured Flashscore events discovered from club pages against played matches
    in `liga1.db` lacking Flashscore stats (`flashscore_match_team_stats`), pairing by
    normalized (home_team_id, away_team_id) + date within ±`date_tolerance_days` days.
    """
    pending_rows = conn.execute(
        """
        SELECT m.match_id, m.match_date, m.round, m.home_team_id, m.away_team_id,
               CASE WHEN strftime('%m', m.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END AS tournament
        FROM matches m
        WHERE m.season_id = ?
          AND m.status = 'played'
          AND m.match_id NOT IN (
              SELECT DISTINCT match_id FROM flashscore_match_team_stats WHERE match_id IS NOT NULL
          )
        ORDER BY m.match_date ASC, m.match_id ASC
        """,
        (season_id,),
    ).fetchall()

    pending_by_pair: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    pending_apertura_total = 0
    pending_clausura_total = 0
    for r in pending_rows:
        tourn = r[5]
        if tourn == "Apertura":
            pending_apertura_total += 1
        else:
            pending_clausura_total += 1
        entry = {
            "match_id": int(r[0]),
            "match_date": str(r[1]),
            "day": _parse_date_day(r[1]),
            "round": r[2],
            "home_team_id": int(r[3]),
            "away_team_id": int(r[4]),
            "tournament": tourn,
        }
        pending_by_pair.setdefault((entry["home_team_id"], entry["away_team_id"]), []).append(entry)

    name_lookup = _build_normalized_team_lookup(conn)
    matched_event_ids: List[str] = []
    event_metadata: Dict[str, Dict[str, Any]] = {}
    matched_match_ids: Set[int] = set()
    matched_apertura_ids: Set[int] = set()
    matched_clausura_ids: Set[int] = set()
    unmatched_events = 0

    for ev in discovered_events:
        eid = ev.get("event_id")
        if not eid or eid in event_metadata:
            continue

        h_tid = _resolve_team_id_from_event_side(ev.get("home_fs_id"), ev.get("home_name"), name_lookup)
        a_tid = _resolve_team_id_from_event_side(ev.get("away_fs_id"), ev.get("away_name"), name_lookup)
        ev_day = _parse_date_day(ev.get("match_date"))

        if h_tid is None or a_tid is None or ev_day is None:
            unmatched_events += 1
            continue

        candidates = pending_by_pair.get((h_tid, a_tid), [])
        best_match: Optional[Dict[str, Any]] = None
        best_diff = date_tolerance_days + 1
        for cand in candidates:
            if cand["match_id"] in matched_match_ids or cand["day"] is None:
                continue
            diff = abs((cand["day"] - ev_day).days)
            if diff <= date_tolerance_days and diff < best_diff:
                best_diff = diff
                best_match = cand

        if best_match is not None:
            mid = best_match["match_id"]
            matched_match_ids.add(mid)
            matched_event_ids.append(eid)
            event_metadata[eid] = {
                "match_id": mid,
                "match_date": best_match["match_date"],
                "tournament": best_match["tournament"],
                "round": best_match["round"],
            }
            if best_match["tournament"] == "Apertura":
                matched_apertura_ids.add(mid)
            else:
                matched_clausura_ids.add(mid)
        else:
            unmatched_events += 1

    return {
        "pending_db_total": len(pending_rows),
        "pending_apertura_total": pending_apertura_total,
        "pending_clausura_total": pending_clausura_total,
        "matched_event_ids": matched_event_ids,
        "event_metadata": event_metadata,
        "matched_total": len(matched_match_ids),
        "matched_apertura": len(matched_apertura_ids),
        "matched_clausura": len(matched_clausura_ids),
        "unmatched_discovered_events": unmatched_events,
    }


def filter_pending_events(
    discovered_ids: List[str],
    synced_ids: Set[str],
    limit: Optional[int] = None,
) -> List[str]:
    """
    Filters out already synced event IDs and optionally limits the batch size.
    Preserves original discovery order.
    """
    pending = [eid for eid in discovered_ids if eid not in synced_ids]
    if limit is not None and limit > 0:
        pending = pending[:limit]
    return pending


def run_sync(
    db_path: str = "liga1.db",
    events_file: str = "scripts/discovered_matches.json",
    limit: Optional[int] = None,
    dry_run: bool = False,
    client: Optional[FlashscoreClient] = None,
    delay_range: tuple = (3.5, 6.0),
    cooldown_every: int = 5,
    cooldown_range: tuple = (12.0, 18.0),
    auto_discover: bool = False,
    discover_teams: bool = False,
    tournament_url: str = "https://www.flashscore.pe/futbol/peru/liga-1/resultados/",
    events_file_explicitly_set: bool = False,
) -> Dict[str, Any]:
    """
    Main orchestrator execution function.
    When `discover_teams=True`, iterates the 18 Liga 1 clubs in KNOWN_FLASHSCORE_TEAMS,
    matches discovered Liga 1 2026 events against pending DB matches (normalized teams + ±1 day),
    and merges matched IDs into `events_file` (skipped in dry-run to remain side-effect free).
    """
    norm_events_file = os.path.normpath(os.path.abspath(events_file))
    norm_default_file = os.path.normpath(os.path.abspath(DEFAULT_EVENTS_FILE))
    is_default_file = (norm_events_file == norm_default_file) and not events_file_explicitly_set

    discovered_ids: List[str] = []
    if os.path.exists(events_file):
        discovered_ids = load_discovered_events(events_file)
    elif not auto_discover and not discover_teams:
        discovered_ids = load_discovered_events(events_file)

    conn = get_connection(db_path)

    try:
        synced_ids = get_synced_event_ids(conn)
        pending_before_discovery = [eid for eid in discovered_ids if eid not in synced_ids]

        should_discover = auto_discover or (is_default_file and len(pending_before_discovery) == 0)
        newly_discovered_count = 0
        team_discovery_report: Optional[Dict[str, Any]] = None
        event_metadata: Dict[str, Dict[str, Any]] = {}

        if discover_teams:
            if client is None:
                client = FlashscoreClient()
            logger.info(
                "Club-level Flashscore discovery enabled: scanning all 18 Liga 1 clubs for 2026 results..."
            )
            team_events = client.discover_league_teams_matches(
                target_year=2026,
                liga1_only=True,
            )
            match_report = match_discovered_events_to_pending_db(
                conn=conn,
                discovered_events=team_events,
                season_id=88529,
                date_tolerance_days=1,
            )
            event_metadata = match_report["event_metadata"]
            matched_ids = match_report["matched_event_ids"]
            team_discovery_report = {
                "raw_team_events": len(team_events),
                "pending_db_total": match_report["pending_db_total"],
                "pending_apertura_total": match_report["pending_apertura_total"],
                "pending_clausura_total": match_report["pending_clausura_total"],
                "matched_total": match_report["matched_total"],
                "matched_apertura": match_report["matched_apertura"],
                "matched_clausura": match_report["matched_clausura"],
                "unmatched_discovered_events": match_report["unmatched_discovered_events"],
                "circuit_breaker_triggered": client.circuit_breaker_triggered,
            }

            if matched_ids:
                if dry_run:
                    existing_set = set(discovered_ids)
                    new_preview = [eid for eid in matched_ids if eid not in existing_set]
                    newly_discovered_count = len(new_preview)
                    discovered_ids = discovered_ids + new_preview
                else:
                    discovered_ids, newly_discovered_count = merge_discovered_events(
                        events_file, matched_ids
                    )

        elif should_discover and not dry_run:
            if client is None:
                client = FlashscoreClient()
            logger.info(
                f"Auto-discovery triggered (auto_discover={auto_discover}, "
                f"pending={len(pending_before_discovery)}). Discovering matches from {tournament_url}..."
            )
            discovered_from_web = client.discover_tournament_matches(tournament_url=tournament_url)
            if discovered_from_web:
                discovered_ids, newly_discovered_count = merge_discovered_events(
                    events_file, discovered_from_web
                )

        pending_ids = filter_pending_events(discovered_ids, synced_ids, limit=limit)

        summary: Dict[str, Any] = {
            "total_discovered": len(discovered_ids),
            "newly_discovered": newly_discovered_count,
            "already_synced": len(synced_ids & set(discovered_ids)),
            "pending_count": len([eid for eid in discovered_ids if eid not in synced_ids]),
            "queued_count": len(pending_ids),
            "processed_count": 0,
            "success_count": 0,
            "failed_count": 0,
            "total_rows_inserted": 0,
            "matches_linked_count": 0,
            "circuit_breaker_triggered": bool(client.circuit_breaker_triggered) if client else False,
            "dry_run": dry_run,
            "discover_teams": discover_teams,
            "team_discovery": team_discovery_report,
            "results": [],
        }

        if dry_run:
            logger.info(
                f"[DRY RUN] {len(pending_ids)} matches queued (out of {summary['pending_count']} pending)."
            )
            return summary

        if not pending_ids:
            logger.info("No pending matches to synchronize. Everything up to date.")
            return summary

        if client is None:
            client = FlashscoreClient()

        logger.info(
            f"Starting batch synchronization of {len(pending_ids)} matches "
            f"(Pacing: {delay_range[0]}-{delay_range[1]}s jitter, Cooldown: {cooldown_every} matches)..."
        )

        batch_kwargs: Dict[str, Any] = {
            "db_conn": conn,
            "event_ids": pending_ids,
            "delay_range": delay_range,
            "cooldown_every": cooldown_every,
            "cooldown_range": cooldown_range,
        }
        if event_metadata:
            batch_kwargs["event_metadata"] = event_metadata

        batch_results = client.sync_batch_matches(**batch_kwargs)

        summary["results"] = batch_results
        summary["processed_count"] = len(batch_results)
        summary["success_count"] = sum(1 for r in batch_results if r.get("success"))
        summary["failed_count"] = sum(1 for r in batch_results if not r.get("success"))
        summary["total_rows_inserted"] = sum(r.get("rows_inserted", 0) for r in batch_results)
        summary["matches_linked_count"] = sum(1 for r in batch_results if r.get("match_id"))
        summary["circuit_breaker_triggered"] = client.circuit_breaker_triggered

        return summary

    finally:
        conn.close()


def print_summary_report(summary: Dict[str, Any]) -> None:
    """Prints a clean human-readable summary block to stdout."""
    print("\n" + "=" * 62)
    mode_tag = " [DRY RUN]" if summary.get("dry_run") else ""
    print(f" Flashscore Discovered Matches Sync Summary{mode_tag}")
    print("=" * 62)
    print(f" Total discovered events in file : {summary['total_discovered']}")
    if summary.get("newly_discovered", 0) > 0:
        print(f" Newly discovered events         : {summary['newly_discovered']}")
    print(f" Already synced (skipped)        : {summary['already_synced']}")
    print(f" Remaining pending events        : {summary['pending_count']}")
    print(f" Events queued in current run    : {summary['queued_count']}")

    if summary.get("team_discovery"):
        td = summary["team_discovery"]
        print("-" * 62)
        print(f" Club discovery raw Liga 1 events: {td['raw_team_events']}")
        print(
            f" Pending DB Apertura matched     : {td['matched_apertura']} / {td['pending_apertura_total']}"
        )
        print(
            f" Pending DB Clausura matched     : {td['matched_clausura']} / {td['pending_clausura_total']}"
        )
        print(f" Total pending DB matched        : {td['matched_total']} / {td['pending_db_total']}")
        print("-" * 62)

    if not summary.get("dry_run"):
        print(f" Events processed                : {summary['processed_count']}")
        print(f" Succeeded                       : {summary['success_count']}")
        print(f" Failed / Aborted                : {summary['failed_count']}")
        print(f" Metric rows added (SQLite)      : {summary['total_rows_inserted']}")
        print(f" Matches linked to match_id      : {summary['matches_linked_count']}")
        cb_status = "⚠️ YES (HALTED EARLY)" if summary["circuit_breaker_triggered"] else "NO (Clean)"
        print(f" Circuit breaker triggered       : {cb_status}")
    print("=" * 62 + "\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Synchronize discovered Flashscore match statistics into SQLite."
    )
    parser.add_argument(
        "--db",
        type=str,
        default="liga1.db",
        help="Path to SQLite database file (default: liga1.db)",
    )
    parser.add_argument(
        "--events-file",
        type=str,
        default=None,
        help="Path to discovered matches JSON file (default: scripts/discovered_matches.json)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of matches to process in this run (e.g. 9 for a single round)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect queued matches and counts without making network requests",
    )
    parser.add_argument(
        "--auto-discover",
        action="store_true",
        help="Automatically discover new matches from Flashscore tournament results before syncing",
    )
    parser.add_argument(
        "--discover-teams",
        action="store_true",
        help="Discover Liga 1 2026 matches by scanning all 18 club results pages on Flashscore",
    )
    parser.add_argument(
        "--tournament-url",
        type=str,
        default="https://www.flashscore.pe/futbol/peru/liga-1/resultados/",
        help="Flashscore tournament results page or feed URL for discovery",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    events_file = args.events_file if args.events_file is not None else DEFAULT_EVENTS_FILE
    events_file_explicitly_set = (args.events_file is not None)

    try:
        summary = run_sync(
            db_path=args.db,
            events_file=events_file,
            limit=args.limit,
            dry_run=args.dry_run,
            auto_discover=args.auto_discover,
            discover_teams=args.discover_teams,
            tournament_url=args.tournament_url,
            events_file_explicitly_set=events_file_explicitly_set,
        )
        print_summary_report(summary)
    except Exception as e:
        logger.error(f"Synchronization failed: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()

