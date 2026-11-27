"""Idempotent, resumable backfill of Sofascore match lineups into player_match_stats.

Fetches ``/api/v1/event/{match_id}/lineups`` via ``SofaScoreAPIClient`` and persists
every raw JSON response on disk under ``data/raw/lineups/{match_id}.json``.

Key guarantees:
- Cache-first: if ``data/raw/lineups/{match_id}.json`` already exists, reads from
  disk with 0 HTTP requests and without even launching Chrome.
- Rate limiting: random jitter pause (1.5-3.0 s) between live HTTP requests.
- Fail-fast: halts immediately on HTTP 429, HTTP 403, or Cloudflare/API challenge
  responses without corrupting SQLite so the job can be resumed cleanly.
- Strict NULL semantics: if Sofascore omits a statistic in ``player.statistics``,
  writes ``NULL`` (never defaults to ``0``).
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from .. import config
from ..db import get_connection, run_migrations
from ..http_client import SofaScoreAPIClient, is_challenge_response

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = PROJECT_ROOT / "data" / "raw" / "lineups"
MIGRATIONS_DIR = PROJECT_ROOT / "migrations"

MIN_JITTER_SECONDS = 1.5
MAX_JITTER_SECONDS = 3.0


class BackfillHaltedError(RuntimeError):
    """Raised immediately on HTTP 403/429 or Cloudflare/API challenge."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class BackfillSummary:
    matches_requested: int = 0
    matches_processed: int = 0
    http_requests: int = 0
    cache_hits: int = 0
    matches_skipped_404: int = 0
    rows_updated: int = 0
    rows_unmatched: int = 0
    stopped_reason: Optional[str] = None


# Direct mapping: player_match_stats column -> ordered tuple of candidate Sofascore
# ``statistics`` camelCase keys (first present non-NaN value wins; absent => NULL).
INTEGER_STAT_KEY_MAP: dict[str, tuple[str, ...]] = {
    # Goalkeeper new columns (12)
    "high_claims": ("goodHighClaim", "highClaims"),
    "runs_out": ("totalKeeperSweeper", "runsOut"),
    "successful_runs_out": ("accurateKeeperSweeper", "successfulRunsOut"),
    "punches": ("punches",),
    "saved_shots_inside_box": ("savedShotsFromInsideTheBox",),
    "saved_shots_outside_box": ("savedShotsFromOutsideTheBox",),
    "goals_conceded_inside_box": ("goalsConcededInsideTheBox",),
    "goals_conceded_outside_box": ("goalsConcededOutsideTheBox",),
    "error_lead_to_shot": ("errorLeadToAShot", "errorLeadToShot"),
    "error_lead_to_goal": ("errorLeadToAGoal", "errorLeadToGoal"),
    "accurate_long_balls": ("accurateLongBalls",),
    "total_long_balls": ("totalLongBalls",),
    # Outfield new columns (17)
    "total_passes": ("totalPass", "totalPasses"),
    "accurate_crosses": ("accurateCross", "accurateCrosses"),
    "total_crosses": ("totalCross", "totalCrosses"),
    "aerial_duels_lost": ("aerialLost", "aerialDuelsLost"),
    "ground_duels_lost": ("groundDuelsLost",),
    "total_duels_won": ("duelWon", "totalDuelsWon"),
    "total_duels_lost": ("duelLost", "totalDuelsLost"),
    "big_chances_missed": ("bigChanceMissed", "bigChancesMissed"),
    "dribbled_past": ("challengeLost", "dribbledPast"),
    "dispossessed": ("dispossessed",),
    "possession_lost": ("possessionLostCtrl", "possessionLost"),
    "blocked_shots": ("blockedScoringAttempt", "blockedShots"),
    "hit_woodwork": ("hitWoodwork",),
    "offsides": ("totalOffside", "offsides"),
    "pass_to_assist": ("passToAssist",),
    "total_dribbles": ("totalContest", "totalDribbles"),
    "accurate_final_third_passes": ("accurateFinalThirdPasses",),
    # Previously unpopulated existing columns in player_match_stats
    "accurate_passes": ("accuratePass", "accuratePasses"),
    "big_chances_created": ("bigChanceCreated", "bigChancesCreated"),
    "ground_duels_won": ("groundDuelsWon",),
    "aerial_duels_won": ("aerialWon", "aerialDuelsWon"),
    "successful_dribbles": ("wonContest", "successfulDribbles"),
    "clearances": ("totalClearance", "clearances"),
    "saves": ("saves",),
    "goals_conceded": ("goalsConceded",),
    # Existing disciplinary columns refreshed from authoritative lineups JSON
    # (pre-existing tackles/interceptions/key_passes/shots are NOT overwritten
    # to preserve existing match-sheet snapshots and test contracts)
    "fouls": ("fouls",),
    "was_fouled": ("wasFouled",),
}

# Keep FLOAT_STAT_KEY_MAP empty for now: ``expected_goals`` is already populated
# by the local xG pipeline (4,366 rows) and must NOT be overwritten by lineups.
FLOAT_STAT_KEY_MAP: dict[str, tuple[str, ...]] = {}

ALL_MAPPED_COLUMNS: tuple[str, ...] = (
    tuple(INTEGER_STAT_KEY_MAP.keys()) + tuple(FLOAT_STAT_KEY_MAP.keys())
)


def _clean_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def _clean_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (ValueError, TypeError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _extract_first(stats: dict[str, Any], candidates: tuple[str, ...], parser) -> Any:
    for key in candidates:
        if key in stats:
            parsed = parser(stats.get(key))
            if parsed is not None:
                return parsed
    return None


def parse_player_statistics(stats: dict[str, Any]) -> dict[str, Any]:
    """Map raw Sofascore ``statistics`` dict to ``player_match_stats`` columns.

    Missing keys are explicitly returned as ``None`` (SQL ``NULL``), never ``0``.
    """
    mapped: dict[str, Any] = {}
    for col, keys in INTEGER_STAT_KEY_MAP.items():
        mapped[col] = _extract_first(stats, keys, _clean_int)
    for col, keys in FLOAT_STAT_KEY_MAP.items():
        mapped[col] = _extract_first(stats, keys, _clean_float)
    return mapped


def extract_lineups_players(payload: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """Extract ``(player_id, statistics_dict)`` pairs from home & away lineup lists."""
    results: list[tuple[int, dict[str, Any]]] = []
    if not isinstance(payload, dict):
        return results

    for side in ("home", "away"):
        side_data = payload.get(side)
        if not isinstance(side_data, dict):
            continue
        players = side_data.get("players")
        if not isinstance(players, list):
            continue
        for entry in players:
            if not isinstance(entry, dict):
                continue
            player_obj = entry.get("player")
            if not isinstance(player_obj, dict):
                continue
            player_id = _clean_int(player_obj.get("id"))
            if player_id is None:
                continue
            stats = entry.get("statistics")
            if not isinstance(stats, dict):
                stats = {}
            results.append((player_id, stats))
    return results


def fetch_lineups_fail_fast(client: SofaScoreAPIClient, match_id: int) -> Optional[dict[str, Any]]:
    """Fetch ``/api/v1/event/{match_id}/lineups`` via warmed-up browser session.

    Halts immediately (raises ``BackfillHaltedError``) on HTTP 403, HTTP 429, or
    any Cloudflare/API challenge response without retrying.
    """
    endpoint = f"/api/v1/event/{match_id}/lineups"
    driver = client._ensure_warmed_up_driver()
    script = f"""
        return fetch('{endpoint}')
            .then(async r => {{
                let body = null;
                try {{ body = await r.json(); }} catch (e) {{}}
                return {{ status: r.status, ok: r.ok, data: body }};
            }})
            .catch(e => ({{ status: 0, ok: false, error: e.toString() }}));
    """
    res = driver.execute_script(script)
    if not isinstance(res, dict):
        raise BackfillHaltedError(f"Unexpected browser fetch response for match {match_id}: {res}")

    status = res.get("status")
    data = res.get("data")

    if status in (403, 429):
        raise BackfillHaltedError(
            f"HTTP {status} received for match {match_id} ({endpoint}). Halting immediately.",
            status_code=status,
        )

    if is_challenge_response(data):
        raise BackfillHaltedError(
            f"Cloudflare/API challenge detected for match {match_id} ({endpoint}): {data}",
            status_code=status if isinstance(status, int) else None,
        )

    if status == 404 or (
        isinstance(data, dict)
        and isinstance(data.get("error"), dict)
        and data["error"].get("code") == 404
    ):
        logger.warning("404 Not Found for match %s (%s); skipping.", match_id, endpoint)
        return None

    if not res.get("ok") or not isinstance(data, dict):
        err_msg = res.get("error") or f"HTTP {status}"
        raise BackfillHaltedError(
            f"Non-OK response for match {match_id} ({endpoint}): {err_msg}",
            status_code=status if isinstance(status, int) else None,
        )

    return data


def _save_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _load_cached_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Cached lineup file is not a JSON object: {path}")
    return data


def update_match_player_stats(
    conn: sqlite3.Connection,
    match_id: int,
    payload: dict[str, Any],
) -> tuple[int, int]:
    """Update existing ``player_match_stats`` rows for ``match_id`` from lineup payload.

    Returns ``(rows_updated, rows_unmatched)``.
    """
    existing_ids = {
        row[0]
        for row in conn.execute(
            "SELECT player_id FROM player_match_stats WHERE match_id = ?",
            (match_id,),
        ).fetchall()
    }

    set_clause = ", ".join(f"{col} = ?" for col in ALL_MAPPED_COLUMNS)
    # Also refresh accurate_passes_pct only when both accurate_passes & total_passes are present
    sql = f"""
        UPDATE player_match_stats
        SET {set_clause},
            accurate_passes_pct = COALESCE(?, accurate_passes_pct)
        WHERE match_id = ? AND player_id = ?
    """

    rows_updated = 0
    rows_unmatched = 0
    params_batch: list[tuple[Any, ...]] = []

    for player_id, stats in extract_lineups_players(payload):
        if player_id not in existing_ids:
            rows_unmatched += 1
            continue

        mapped = parse_player_statistics(stats)
        acc_pass = mapped["accurate_passes"]
        tot_pass = mapped["total_passes"]
        acc_pass_pct: Optional[float] = None
        if acc_pass is not None and tot_pass is not None and tot_pass > 0:
            acc_pass_pct = (acc_pass / tot_pass) * 100.0

        row_params = tuple(mapped[col] for col in ALL_MAPPED_COLUMNS) + (
            acc_pass_pct,
            match_id,
            player_id,
        )
        params_batch.append(row_params)

    if params_batch:
        with conn:
            cursor = conn.executemany(sql, params_batch)
            rows_updated = cursor.rowcount if cursor.rowcount >= 0 else len(params_batch)

    return rows_updated, rows_unmatched


def resolve_target_match_ids(
    conn: sqlite3.Connection,
    match_ids: Optional[Iterable[int]] = None,
    limit: Optional[int] = None,
    season_id: int = config.SEASON_ID,
) -> list[int]:
    """Resolve ordered list of played match_ids to process."""
    if match_ids is not None:
        ordered = list(dict.fromkeys(int(mid) for mid in match_ids))
    else:
        rows = conn.execute(
            """
            SELECT match_id
            FROM matches
            WHERE season_id = ? AND status = 'played'
            ORDER BY match_date ASC, match_id ASC
            """,
            (season_id,),
        ).fetchall()
        ordered = [int(r[0]) for r in rows]

    if limit is not None:
        ordered = ordered[: max(0, int(limit))]
    return ordered


def run_backfill(
    conn: sqlite3.Connection,
    match_ids: Optional[Iterable[int]] = None,
    limit: Optional[int] = None,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    cache_only: bool = False,
    min_jitter: float = MIN_JITTER_SECONDS,
    max_jitter: float = MAX_JITTER_SECONDS,
    client: Optional[SofaScoreAPIClient] = None,
) -> BackfillSummary:
    """Execute cache-first, rate-limited, fail-fast lineups backfill."""
    targets = resolve_target_match_ids(conn, match_ids=match_ids, limit=limit)
    summary = BackfillSummary(matches_requested=len(targets))

    owns_client = False
    active_client = client
    live_calls_made = 0

    try:
        for match_id in targets:
            cache_file = cache_dir / f"{match_id}.json"

            if cache_file.exists():
                payload = _load_cached_json(cache_file)
                summary.cache_hits += 1
                logger.info("[CACHE HIT] match_id=%s (%s)", match_id, cache_file)
            else:
                if cache_only:
                    logger.info("[CACHE MISS / SKIP] match_id=%s (--cache-only)", match_id)
                    continue

                if live_calls_made > 0:
                    pause = random.uniform(min_jitter, max_jitter)
                    logger.info("Rate-limit jitter pause: %.2fs before match_id=%s", pause, match_id)
                    time.sleep(pause)

                if active_client is None:
                    active_client = SofaScoreAPIClient()
                    owns_client = True

                summary.http_requests += 1
                live_calls_made += 1
                logger.info("[HTTP FETCH] match_id=%s", match_id)
                payload = fetch_lineups_fail_fast(active_client, match_id)

                if payload is None:
                    summary.matches_skipped_404 += 1
                    continue

                _save_json_atomic(cache_file, payload)
                logger.info("[CACHED] Saved raw JSON -> %s", cache_file)

            updated, unmatched = update_match_player_stats(conn, match_id, payload)
            summary.matches_processed += 1
            summary.rows_updated += updated
            summary.rows_unmatched += unmatched
            logger.info(
                "[DB UPDATED] match_id=%s rows_updated=%s rows_unmatched=%s",
                match_id,
                updated,
                unmatched,
            )

    except BackfillHaltedError as exc:
        summary.stopped_reason = str(exc)
        logger.error("Backfill halted safely: %s", exc)
    finally:
        if owns_client and active_client is not None:
            active_client.close()

    return summary


def _parse_match_ids_arg(raw_values: Optional[list[str]]) -> Optional[list[int]]:
    if not raw_values:
        return None
    parsed: list[int] = []
    for item in raw_values:
        for token in item.split(","):
            token = token.strip()
            if token:
                parsed.append(int(token))
    return parsed


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Idempotent, resumable Sofascore match lineups backfill into player_match_stats."
    )
    parser.add_argument(
        "--match-ids",
        nargs="+",
        default=None,
        help="Specific match_id(s), space- or comma-separated (e.g. --match-ids 15362090,15536575).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of matches to process.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="Directory for raw lineups JSON cache (default: data/raw/lineups).",
    )
    parser.add_argument(
        "--cache-only",
        action="store_true",
        help="Only process matches already cached on disk (0 HTTP requests).",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=config.DB_PATH,
        help="Path to SQLite database (default: liga1.db).",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = build_arg_parser().parse_args(argv)
    target_ids = _parse_match_ids_arg(args.match_ids)

    conn = get_connection(args.db_path)
    try:
        run_migrations(conn, str(MIGRATIONS_DIR))
        summary = run_backfill(
            conn=conn,
            match_ids=target_ids,
            limit=args.limit,
            cache_dir=args.cache_dir,
            cache_only=args.cache_only,
        )
    finally:
        conn.close()

    print(
        json.dumps(
            {
                "matches_requested": summary.matches_requested,
                "matches_processed": summary.matches_processed,
                "http_requests": summary.http_requests,
                "cache_hits": summary.cache_hits,
                "matches_skipped_404": summary.matches_skipped_404,
                "rows_updated": summary.rows_updated,
                "rows_unmatched": summary.rows_unmatched,
                "stopped_reason": summary.stopped_reason,
            },
            indent=2,
        )
    )
    return 1 if summary.stopped_reason else 0


if __name__ == "__main__":
    raise SystemExit(main())
