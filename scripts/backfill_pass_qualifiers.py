"""Resumable CLI backfill for Sofascore pass qualifiers in `player_passes`.

Populates the 4 additive columns introduced by migration 032:
  - event_action_type ('pass', 'cross', ... from eventActionType)
  - is_key_pass       (0/1 from keypass)
  - is_assist         (0/1 from isAssist)
  - is_long_ball      (0/1 from isLongBall)

Design guarantees:
- Exact-match pairs (`unmatched_api == 0 and unmatched_db == 0`) remain strictly
  UPDATE-only (`UPDATE player_passes SET ... WHERE id = ?`), preserving original
  row IDs and any existing/derived columns.
- Partial-match pairs caused by post-match Sofascore/Opta revisions
  (`unmatched_api > 0 or unmatched_db > 0`) with valid non-empty `api_passes`
  are atomically re-synchronized inside a `SAVEPOINT` (`DELETE` + `INSERT OR IGNORE`
  using the exact same coordinate/outcome/qualifier extraction as `spatial.py`),
  ensuring zero residual `NULL` qualifier rows and preventing infinite resume loops.
- Mandatory empty-payload safety guard: `None`, error, `[]`, or payloads without
  valid coordinates never execute `DELETE` and leave existing DB rows intact.
- Resumable by default: skips pairs where `is_key_pass`, `is_assist` and
  `is_long_ball` are all non-NULL (immune to payloads omitting `eventActionType`).
- Deterministic 3-pass 1-to-1 FIFO matching handling exact rounded coordinates,
  NULL end coordinates (`x_end`/`y_end`), repeated coordinates and float drift.
- Offline read-only `--dry-run`: never opens write connections or Chrome.
"""

from __future__ import annotations

import argparse
import codecs
import logging
import os
import random
import sqlite3
import sys
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout = codecs.getwriter("utf-8")(sys.stdout.buffer, "replace")
    except Exception:
        pass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from scraper import config
from scraper.db import get_connection
from scraper.http_client import is_challenge_response
from scraper.sources.spatial import extract_pass_qualifiers, extract_passes_from_payload

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("backfill_pass_qualifiers")

QUALIFIER_COLUMNS = ("event_action_type", "is_key_pass", "is_assist", "is_long_ball")
VALID_SCOPES = ("assists-kp", "chances", "all")
COORD_TOLERANCE = 0.01
AVG_SECONDS_PER_PAIR = 7.2


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill reanudable de qualifiers de pases (migración 032) en player_passes."
    )
    parser.add_argument(
        "--season-id",
        type=int,
        default=config.SEASON_ID,
        help=f"Temporada objetivo en matches.season_id (default: {config.SEASON_ID}).",
    )
    parser.add_argument(
        "--scope",
        choices=VALID_SCOPES,
        default="chances",
        help="Alcance de pares (match_id, player_id): assists-kp, chances (default), all.",
    )
    parser.add_argument(
        "--match-id",
        type=int,
        default=None,
        help="Filtrar únicamente a un match_id específico.",
    )
    parser.add_argument(
        "--player-id",
        type=int,
        default=None,
        help="Filtrar únicamente a un player_id específico.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Procesar como máximo N pares pendientes en esta ejecución.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Auditoría offline de solo lectura: no abre Chrome, no hace HTTP ni escribe en BD.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reprocesar también pares ya completos (ignora el filtro de reanudación).",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=config.DB_PATH,
        help=f"Ruta al archivo SQLite (default: {config.DB_PATH}).",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=4.5,
        help="Pausa mínima en segundos entre pares (default: 4.5).",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=7.0,
        help="Pausa máxima en segundos entre pares (default: 7.0).",
    )
    return parser.parse_args(argv)


def has_qualifier_columns(conn: sqlite3.Connection) -> bool:
    """Checks whether all 4 migration-032 qualifier columns exist on player_passes."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(player_passes)").fetchall()}
    return set(QUALIFIER_COLUMNS).issubset(cols)


def _scope_where_clause(scope: str) -> str:
    if scope == "assists-kp":
        return "(COALESCE(pms.assists, 0) > 0 OR COALESCE(pms.key_passes, 0) > 0)"
    if scope == "chances":
        return "(COALESCE(pms.assists, 0) > 0 OR COALESCE(pms.key_passes, 0) > 0 OR COALESCE(pms.total_crosses, 0) > 0)"
    if scope == "all":
        return "1 = 1"
    raise ValueError(f"Unsupported scope: {scope!r}. Expected one of {VALID_SCOPES}.")


def select_pending_pairs(
    conn: sqlite3.Connection,
    season_id: int = config.SEASON_ID,
    scope: str = "chances",
    match_id: Optional[int] = None,
    player_id: Optional[int] = None,
    limit: Optional[int] = None,
    force: bool = False,
) -> List[Dict[str, Any]]:
    """
    Returns distinct (match_id, player_id) pairs in `player_passes` matching scope/filters,
    ordered deterministically by high-value priority:
      assists > 0 DESC, key_passes > 0 DESC, match_id ASC, player_id ASC.

    Resumable by default (`force=False`): skips pairs where every pass row already has
    `is_key_pass`, `is_assist` and `is_long_ball` populated (immune to NULL `event_action_type`).
    """
    schema_ready = has_qualifier_columns(conn)
    scope_sql = _scope_where_clause(scope)

    if schema_ready:
        pending_expr = (
            "SUM(CASE WHEN pp.is_key_pass IS NULL OR pp.is_assist IS NULL "
            "OR pp.is_long_ball IS NULL THEN 1 ELSE 0 END)"
        )
    else:
        pending_expr = "COUNT(*)"

    where_clauses = ["m.season_id = ?", scope_sql]
    params: List[Any] = [season_id]

    if match_id is not None:
        where_clauses.append("pp.match_id = ?")
        params.append(match_id)
    if player_id is not None:
        where_clauses.append("pp.player_id = ?")
        params.append(player_id)

    having_sql = "" if (force or not schema_ready) else f"HAVING {pending_expr} > 0"
    limit_sql = ""
    if limit is not None:
        limit_sql = "LIMIT ?"
        params.append(limit)

    query = f"""
        SELECT
            pp.match_id,
            pp.player_id,
            COUNT(*) AS total_passes_rows,
            {pending_expr} AS pending_rows,
            COALESCE(pms.assists, 0) AS assists,
            COALESCE(pms.key_passes, 0) AS key_passes,
            COALESCE(pms.total_crosses, 0) AS total_crosses
        FROM player_passes pp
        JOIN matches m ON m.match_id = pp.match_id
        LEFT JOIN player_match_stats pms
          ON pms.match_id = pp.match_id AND pms.player_id = pp.player_id
        WHERE {' AND '.join(where_clauses)}
        GROUP BY pp.match_id, pp.player_id
        {having_sql}
        ORDER BY
            CASE WHEN COALESCE(pms.assists, 0) > 0 THEN 1 ELSE 0 END DESC,
            CASE WHEN COALESCE(pms.key_passes, 0) > 0 THEN 1 ELSE 0 END DESC,
            pp.match_id ASC,
            pp.player_id ASC
        {limit_sql}
    """
    rows = conn.execute(query, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def get_scope_summary(
    conn: sqlite3.Connection,
    season_id: int = config.SEASON_ID,
    scope: str = "chances",
    match_id: Optional[int] = None,
    player_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Returns aggregate counts (total, completed, pending pairs and rows) for the requested scope."""
    schema_ready = has_qualifier_columns(conn)
    all_pairs = select_pending_pairs(
        conn,
        season_id=season_id,
        scope=scope,
        match_id=match_id,
        player_id=player_id,
        limit=None,
        force=True,
    )
    total_pairs = len(all_pairs)
    total_rows = sum(int(p["total_passes_rows"]) for p in all_pairs)
    pending_pairs = sum(1 for p in all_pairs if int(p["pending_rows"]) > 0)
    pending_rows = sum(int(p["pending_rows"]) for p in all_pairs)
    return {
        "schema_ready": schema_ready,
        "season_id": season_id,
        "scope": scope,
        "total_pairs": total_pairs,
        "completed_pairs": total_pairs - pending_pairs,
        "pending_pairs": pending_pairs,
        "total_rows": total_rows,
        "pending_rows": pending_rows,
    }


def _round_coord(val: Any) -> Optional[float]:
    if val is None:
        return None
    return round(float(val), 2)


def _coords_close(a: Optional[float], b: Optional[float], tol: float = COORD_TOLERANCE) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) < tol


def _parse_outcome_bool(raw_outcome: Any) -> bool:
    return raw_outcome in (True, "Successful", "successful", 1)


def _parse_coord(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _empty_pair_result(db_rows: int) -> Dict[str, Any]:
    return {
        "db_rows": db_rows,
        "api_events": 0,
        "matched": 0,
        "updated": 0,
        "unchanged": 0,
        "unmatched_api": 0,
        "unmatched_db": db_rows,
        "resynced": False,
        "rows_resynced": 0,
    }


def _resync_player_passes_atomic(
    conn: sqlite3.Connection,
    match_id: int,
    player_id: int,
    parsed_events: List[Dict[str, Any]],
) -> int:
    """Atomically replaces all `player_passes` rows for (match_id, player_id) inside a SAVEPOINT."""
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    rows_inserted = 0
    conn.execute("SAVEPOINT sp_resync_player_passes")
    try:
        conn.execute(
            "DELETE FROM player_passes WHERE match_id = ? AND player_id = ?",
            (match_id, player_id),
        )
        for ev in parsed_events:
            ev_action, is_kp, is_ast, is_lb = ev["qualifiers"]
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO player_passes
                (match_id, player_id, x_start, y_start, x_end, y_end, is_successful, created_at,
                 event_action_type, is_key_pass, is_assist, is_long_ball)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    match_id, player_id,
                    ev["x_start"], ev["y_start"], ev["x_end"], ev["y_end"],
                    ev["is_successful"], now, ev_action, is_kp, is_ast, is_lb,
                ),
            )
            if cur.rowcount and cur.rowcount > 0:
                rows_inserted += cur.rowcount
        conn.execute("RELEASE SAVEPOINT sp_resync_player_passes")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_resync_player_passes")
        conn.execute("RELEASE SAVEPOINT sp_resync_player_passes")
        raise
    return rows_inserted


def match_and_update_player_passes(
    conn: sqlite3.Connection,
    match_id: int,
    player_id: int,
    api_passes: Optional[List[Dict[str, Any]]],
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Deterministically pairs Sofascore `passes[]` events 1-to-1 against existing DB rows
    in `player_passes` (`ORDER BY id ASC`).

    - Exact match (`unmatched_api == 0 and unmatched_db == 0`): updates ONLY the 4
      qualifier columns in-place (`WHERE id = ?`), preserving original IDs and derived columns.
    - Partial match (`unmatched_api > 0 or unmatched_db > 0`) with valid non-empty
      `parsed_events`: atomically replaces `(match_id, player_id)` rows inside a
      `SAVEPOINT` (`DELETE` + `INSERT OR IGNORE`) using `spatial.py` semantics.
    - Safety guard: if `api_passes` is `None`/empty or yields 0 valid parsed events,
      never executes `DELETE` and leaves existing DB rows untouched.
    """
    db_rows = conn.execute(
        """
        SELECT id, x_start, y_start, x_end, y_end, is_successful,
               event_action_type, is_key_pass, is_assist, is_long_ball
        FROM player_passes
        WHERE match_id = ? AND player_id = ?
        ORDER BY id ASC
        """,
        (match_id, player_id),
    ).fetchall()

    candidates: List[Dict[str, Any]] = [
        {
            "id": int(r["id"]),
            "x_start": float(r["x_start"]) if r["x_start"] is not None else None,
            "y_start": float(r["y_start"]) if r["y_start"] is not None else None,
            "x_end": float(r["x_end"]) if r["x_end"] is not None else None,
            "y_end": float(r["y_end"]) if r["y_end"] is not None else None,
            "is_successful": bool(r["is_successful"]),
            "existing_qualifiers": (r["event_action_type"], r["is_key_pass"], r["is_assist"], r["is_long_ball"]),
            "consumed": False,
        }
        for r in db_rows
    ]

    if not api_passes:
        logger.warning(
            "Skipping match_id=%s player_id=%s: empty api_passes; existing %s DB rows preserved.",
            match_id, player_id, len(candidates),
        )
        return _empty_pair_result(len(candidates))

    parsed_events: List[Dict[str, Any]] = []
    for idx, p in enumerate(api_passes):
        if not isinstance(p, dict):
            continue
        raw_start = p.get("playerCoordinates")
        raw_end = p.get("passEndCoordinates")
        start_c = raw_start if isinstance(raw_start, dict) else {}
        end_c = raw_end if isinstance(raw_end, dict) else {}
        x_s, y_s = _parse_coord(start_c.get("x")), _parse_coord(start_c.get("y"))
        x_e, y_e = _parse_coord(end_c.get("x")), _parse_coord(end_c.get("y"))
        if x_s is None or y_s is None:
            continue
        parsed_events.append({
            "idx": idx,
            "x_start": x_s,
            "y_start": y_s,
            "x_end": x_e,
            "y_end": y_e,
            "is_successful": _parse_outcome_bool(p.get("outcome")),
            "qualifiers": extract_pass_qualifiers(p),
            "matched_row": None,
        })

    if not parsed_events:
        logger.warning(
            "Skipping match_id=%s player_id=%s: 0 valid parsed events from %s raw items; existing %s DB rows preserved.",
            match_id, player_id, len(api_passes), len(candidates),
        )
        return _empty_pair_result(len(candidates))

    exact_buckets: Dict[Tuple[Any, ...], Deque[Dict[str, Any]]] = defaultdict(deque)
    for cand in candidates:
        key = (
            _round_coord(cand["x_start"]), _round_coord(cand["y_start"]),
            _round_coord(cand["x_end"]), _round_coord(cand["y_end"]),
            cand["is_successful"],
        )
        exact_buckets[key].append(cand)

    # Pass 1: exact rounded coordinates + is_successful (FIFO deterministic)
    for ev in parsed_events:
        key = (
            _round_coord(ev["x_start"]), _round_coord(ev["y_start"]),
            _round_coord(ev["x_end"]), _round_coord(ev["y_end"]),
            ev["is_successful"],
        )
        bucket = exact_buckets.get(key)
        while bucket:
            cand = bucket.popleft()
            if not cand["consumed"]:
                cand["consumed"] = True
                ev["matched_row"] = cand
                break

    # Pass 2: tolerance < 0.01 + is_successful
    for ev in parsed_events:
        if ev["matched_row"] is not None:
            continue
        for cand in candidates:
            if cand["consumed"] or cand["is_successful"] != ev["is_successful"]:
                continue
            if (
                _coords_close(cand["x_start"], ev["x_start"])
                and _coords_close(cand["y_start"], ev["y_start"])
                and _coords_close(cand["x_end"], ev["x_end"])
                and _coords_close(cand["y_end"], ev["y_end"])
            ):
                cand["consumed"] = True
                ev["matched_row"] = cand
                break

    # Pass 3: coordinate-only tolerance < 0.01
    for ev in parsed_events:
        if ev["matched_row"] is not None:
            continue
        for cand in candidates:
            if cand["consumed"]:
                continue
            if (
                _coords_close(cand["x_start"], ev["x_start"])
                and _coords_close(cand["y_start"], ev["y_start"])
                and _coords_close(cand["x_end"], ev["x_end"])
                and _coords_close(cand["y_end"], ev["y_end"])
            ):
                cand["consumed"] = True
                ev["matched_row"] = cand
                break

    matched = sum(1 for ev in parsed_events if ev["matched_row"] is not None)
    unmatched_api = len(parsed_events) - matched
    unmatched_db = len(candidates) - matched
    updated = 0
    unchanged = 0
    resynced = False
    rows_resynced = 0

    if unmatched_api == 0 and unmatched_db == 0:
        for ev in parsed_events:
            cand = ev["matched_row"]
            qualifiers = ev["qualifiers"]
            if cand["existing_qualifiers"] == qualifiers:
                unchanged += 1
                continue
            if not dry_run:
                conn.execute(
                    """
                    UPDATE player_passes
                    SET event_action_type = ?, is_key_pass = ?, is_assist = ?, is_long_ball = ?
                    WHERE id = ?
                    """,
                    (*qualifiers, cand["id"]),
                )
            updated += 1
    elif dry_run:
        logger.info(
            "Dry-run partial match for match_id=%s player_id=%s (would resync): db_rows=%s api=%s matched=%s (unmatched_api=%s, unmatched_db=%s)",
            match_id, player_id, len(candidates), len(parsed_events), matched, unmatched_api, unmatched_db,
        )
    else:
        rows_resynced = _resync_player_passes_atomic(conn, match_id, player_id, parsed_events)
        resynced = True
        logger.info(
            "Resynced match_id=%s player_id=%s (post-match revision): db_rows=%s -> inserted=%s (api=%s, prior_matched=%s, unmatched_api=%s, unmatched_db=%s)",
            match_id, player_id, len(candidates), rows_resynced, len(parsed_events), matched, unmatched_api, unmatched_db,
        )

    return {
        "db_rows": len(candidates),
        "api_events": len(parsed_events),
        "matched": matched,
        "updated": updated,
        "unchanged": unchanged,
        "unmatched_api": unmatched_api,
        "unmatched_db": unmatched_db,
        "resynced": resynced,
        "rows_resynced": rows_resynced,
    }


def _open_readonly_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def run_dry_run(conn: sqlite3.Connection, args: argparse.Namespace) -> Dict[str, Any]:
    """Offline read-only audit of scope counts and prioritized pending pairs."""
    summary = get_scope_summary(
        conn,
        season_id=args.season_id,
        scope=args.scope,
        match_id=args.match_id,
        player_id=args.player_id,
    )
    pending = select_pending_pairs(
        conn,
        season_id=args.season_id,
        scope=args.scope,
        match_id=args.match_id,
        player_id=args.player_id,
        limit=args.limit,
        force=args.force,
    )
    target_count = len(pending)
    est_hours = (target_count * AVG_SECONDS_PER_PAIR) / 3600.0

    print("=" * 84)
    print("BACKFILL PASS QUALIFIERS - MODO DRY-RUN (OFFLINE / SOLO LECTURA)")
    print("=" * 84)
    print(f"Base de datos:       {args.db_path}")
    print(f"Temporada objetivo:  {args.season_id}")
    print(f"Scope (--scope):     {args.scope}")
    print(f"Forzado (--force):   {'SI' if args.force else 'NO (Reanudable)'}")
    if args.match_id is not None:
        print(f"Filtro match_id:     {args.match_id}")
    if args.player_id is not None:
        print(f"Filtro player_id:    {args.player_id}")
    if args.limit is not None:
        print(f"Limite (--limit):    {args.limit}")
    if not summary["schema_ready"]:
        print(
            "[AVISO] Migracion 032 aun no aplicada en esta BD: "
            "todos los pares del scope se reportan como pendientes."
        )
    print("-" * 84)
    print(f"Pares totales en scope:      {summary['total_pairs']} ({summary['total_rows']} filas)")
    print(f"Pares ya completos:          {summary['completed_pairs']}")
    print(f"Pares pendientes en scope:   {summary['pending_pairs']} ({summary['pending_rows']} filas)")
    print(f"Pares a procesar esta tanda: {target_count} (~{est_hours:.2f} h estimadas)")
    if pending:
        print("-" * 84)
        print("Primeros pares priorizados (assists > key_passes > match_id > player_id):")
        for item in pending[:10]:
            print(
                f"  match_id={item['match_id']} player_id={item['player_id']} "
                f"rows={item['total_passes_rows']} pending={item['pending_rows']} "
                f"(A={item['assists']}, KP={item['key_passes']}, Cr={item['total_crosses']})"
            )
    print("=" * 84)
    return {"summary": summary, "selected_pairs": pending}


def run_backfill(
    conn: sqlite3.Connection,
    args: argparse.Namespace,
    client_factory: Optional[Callable[[], Any]] = None,
) -> Dict[str, int]:
    """Executes resumable backfill for pending (match_id, player_id) pairs."""
    if not has_qualifier_columns(conn):
        raise RuntimeError(
            "La migracion 032 (columnas event_action_type, is_key_pass, is_assist, is_long_ball "
            "en player_passes) aun no fue aplicada. Ejecuta primero la migracion antes de correr el backfill."
        )

    summary = get_scope_summary(
        conn,
        season_id=args.season_id,
        scope=args.scope,
        match_id=args.match_id,
        player_id=args.player_id,
    )
    pending = select_pending_pairs(
        conn,
        season_id=args.season_id,
        scope=args.scope,
        match_id=args.match_id,
        player_id=args.player_id,
        limit=args.limit,
        force=args.force,
    )

    logger.info(
        "Scope=%s season=%s | total=%s | completos=%s | pendientes=%s | tanda=%s",
        args.scope,
        args.season_id,
        summary["total_pairs"],
        summary["completed_pairs"],
        summary["pending_pairs"],
        len(pending),
    )

    totals = {
        "pairs_processed": 0,
        "pairs_resynced": 0,
        "pairs_errors": 0,
        "pairs_empty_or_404": 0,
        "rows_matched": 0,
        "rows_updated": 0,
        "rows_resynced": 0,
        "unmatched_api": 0,
        "unmatched_db": 0,
    }
    if not pending:
        logger.info("No hay pares pendientes para procesar. Finalizando sin iniciar cliente HTTP.")
        return totals

    if client_factory is None:
        from scraper.http_client import SofaScoreAPIClient

        client = SofaScoreAPIClient()
    else:
        client = client_factory()

    try:
        for idx, pair in enumerate(pending, start=1):
            m_id = int(pair["match_id"])
            p_id = int(pair["player_id"])
            try:
                data = client.get_player_rating_breakdown(m_id, p_id)
                if data is None:
                    totals["pairs_empty_or_404"] += 1
                    logger.warning("[%s/%s] 404/None para match=%s player=%s.", idx, len(pending), m_id, p_id)
                else:
                    if is_challenge_response(data):
                        raise RuntimeError(f"Cloudflare challenge payload for match={m_id} player={p_id}")
                    api_passes = extract_passes_from_payload(data)
                    if not api_passes:
                        totals["pairs_empty_or_404"] += 1
                        logger.warning("[%s/%s] passes[] vacio para match=%s player=%s.", idx, len(pending), m_id, p_id)
                    else:
                        stats = match_and_update_player_passes(conn, m_id, p_id, api_passes, dry_run=False)
                        if stats["api_events"] == 0:
                            totals["pairs_empty_or_404"] += 1
                            logger.warning(
                                "[%s/%s] Sin coordenadas validas en passes[] para match=%s player=%s; filas existentes preservadas.",
                                idx,
                                len(pending),
                                m_id,
                                p_id,
                            )
                        else:
                            conn.commit()
                            totals["pairs_processed"] += 1
                            totals["rows_matched"] += stats["matched"]
                            totals["rows_updated"] += stats["updated"]
                            if stats["resynced"]:
                                totals["pairs_resynced"] += 1
                                totals["rows_resynced"] += stats["rows_resynced"]
                                logger.info(
                                    "[%s/%s] match=%s player=%s -> RESYNCED db=%s -> rows_resynced=%s (api=%s, prior_matched=%s)",
                                    idx,
                                    len(pending),
                                    m_id,
                                    p_id,
                                    stats["db_rows"],
                                    stats["rows_resynced"],
                                    stats["api_events"],
                                    stats["matched"],
                                )
                            else:
                                totals["unmatched_api"] += stats["unmatched_api"]
                                totals["unmatched_db"] += stats["unmatched_db"]
                                logger.info(
                                    "[%s/%s] match=%s player=%s -> matched=%s/%s updated=%s",
                                    idx,
                                    len(pending),
                                    m_id,
                                    p_id,
                                    stats["matched"],
                                    stats["db_rows"],
                                    stats["updated"],
                                )
            except SystemExit:
                raise
            except Exception as exc:
                totals["pairs_errors"] += 1
                logger.error("[%s/%s] Error en match=%s player=%s: %s", idx, len(pending), m_id, p_id, exc)

            if idx < len(pending):
                if args.delay_max > 0:
                    time.sleep(random.uniform(args.delay_min, args.delay_max))
                if idx % 7 == 0 and args.delay_max > 0:
                    cooldown = random.uniform(10.0, 15.0)
                    logger.info("Cool-down tras %s pares: pausando %.1fs...", idx, cooldown)
                    time.sleep(cooldown)
    except KeyboardInterrupt:
        logger.warning("Interrupcion manual (Ctrl+C). Progreso previo confirmado en BD.")
    finally:
        try:
            client.close()
        except Exception:
            pass

    logger.info("Backfill finalizado: %s", totals)
    return totals


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        conn = _open_readonly_connection(args.db_path)
        try:
            run_dry_run(conn, args)
        finally:
            conn.close()
        return 0

    conn = get_connection(args.db_path)
    try:
        run_backfill(conn, args)
    except RuntimeError as exc:
        logger.error(str(exc))
        return 2
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
