"""
Script idempotente de saneamiento offline para Sub-fase S1A (AUDITORIA_BD.md).

Acciones cubiertas (100% offline, cero llamadas de red):
- DB-02: Convierte a NULL las 6 columnas corruptas en 0.0 (xg, xgot, xgot_faced,
  goals_conceded, goals_prevented, saves) en flashscore_match_team_stats (period='ALL')
  para los 4 partidos verificados con goles registrados en matches.
- DB-05: Identifica jugadores duplicados por nombre normalizado dentro del mismo team_id
  con fecha de nacimiento compatible (exacta, +-1 dia o NULL), comprueba 0 referencias
  en todas las tablas de datos hijas y (role_group IS NULL AND classified_minutes = 0)
  en player_role_groups, y elimina los IDs fantasma conservando 1 registro canonico.
- DB-07: Elimina de player_shots_xg y player_shots los tiros asociados a partidos con
  status != 'played'.
- DB-01: Diagnostico estrictamente de solo lectura sobre los player_id huerfanos
  cruzando nombres locales reales en incidentes de sustitucion y tarjetas.
"""

from __future__ import annotations

import argparse
from datetime import date
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple
import unicodedata

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scraper.db import get_connection  # noqa: E402

DEFAULT_CORRUPT_FLASHSCORE_MATCH_IDS: Tuple[int, ...] = (
    16280843,
    16280845,
    16281145,
    16281147,
)

ORPHAN_SOURCE_TABLES: Tuple[Tuple[str, str], ...] = (
    ("player_match_stats", "player_id"),
    ("player_passes", "player_id"),
    ("player_ball_carries", "player_id"),
    ("player_defensive_actions", "player_id"),
    ("player_dribbles", "player_id"),
    ("player_shots", "player_id"),
    ("player_match_xt", "player_id"),
    ("player_tournament_xt", "player_id"),
    ("player_season_xt", "player_id"),
    ("player_season_stats", "player_id"),
    ("player_tournament_stats", "player_id"),
    ("match_substitution_incidents", "player_in_id"),
    ("match_substitution_incidents", "player_out_id"),
    ("match_card_incidents", "player_id"),
)


def normalize_player_name(name: Optional[str]) -> str:
    """Normaliza nombre a minusculas sin tildes ni espacios redundantes."""
    if not name:
        return ""
    decomposed = unicodedata.normalize("NFKD", name)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_accents.lower().strip().split())


def are_dobs_compatible(dob_a: Optional[str], dob_b: Optional[str]) -> Tuple[bool, str]:
    """
    Determina si dos fechas de nacimiento pueden pertenecer a la misma persona:
    - Exactamente iguales
    - Una o ambas NULL
    - Diferencia <= 1 dia (desfase de zona horaria en Sofascore)
    """
    if dob_a is None or dob_b is None:
        return True, "one_null"
    if dob_a[:10] == dob_b[:10]:
        return True, "exact"
    try:
        dt_a = date.fromisoformat(dob_a[:10])
        dt_b = date.fromisoformat(dob_b[:10])
        diff_days = abs((dt_a - dt_b).days)
        return (diff_days <= 1), f"diff_{diff_days}d"
    except ValueError:
        return False, "invalid_date"


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _discover_player_data_ref_columns(conn: sqlite3.Connection) -> List[Tuple[str, str]]:
    """
    Descubre dinamicamente todas las columnas de referencia a player_id en tablas
    de datos reales (excluyendo 'players' y el cache materializado 'player_role_groups').
    """
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]
    refs: set[Tuple[str, str]] = set()
    for tbl in tables:
        if tbl in ("players", "player_role_groups"):
            continue
        for fk in conn.execute(f"PRAGMA foreign_key_list({tbl})").fetchall():
            if fk["table"] == "players":
                refs.add((tbl, fk["from"]))
        for col_row in conn.execute(f"PRAGMA table_info({tbl})").fetchall():
            col_name = col_row["name"]
            lower_col = col_name.lower()
            if "player" in lower_col and lower_col.endswith("_id") and lower_col != "tm_player_id":
                refs.add((tbl, col_name))
    return sorted(refs)


def clean_corrupt_flashscore_stats(
    conn: sqlite3.Connection,
    target_match_ids: Sequence[int] = DEFAULT_CORRUPT_FLASHSCORE_MATCH_IDS,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    [DB-02] Convierte a NULL las 6 columnas corruptas en 0.0 para filas ALL de los
    partidos objetivo tras verificar marcador con goles en matches y ceros en Flashscore.
    """
    if not target_match_ids or not _table_exists(conn, "flashscore_match_team_stats"):
        return {"rows_matched": 0, "rows_updated": 0, "affected_matches": []}

    placeholders = ", ".join("?" for _ in target_match_ids)
    candidates = conn.execute(
        f"""
        SELECT f.id, f.match_id, f.team_id, m.home_score, m.away_score,
               f.xg, f.xgot, f.xgot_faced, f.goals_conceded, f.goals_prevented, f.saves
        FROM flashscore_match_team_stats f
        JOIN matches m ON m.match_id = f.match_id
        WHERE f.period = 'ALL'
          AND f.match_id IN ({placeholders})
          AND m.home_score IS NOT NULL
          AND m.away_score IS NOT NULL
          AND (m.home_score + m.away_score) > 0
          AND f.xg = 0.0
          AND f.xgot = 0.0
          AND f.xgot_faced = 0.0
          AND f.goals_conceded = 0
          AND f.saves = 0
        ORDER BY f.match_id, f.team_id
        """,
        tuple(target_match_ids),
    ).fetchall()

    row_ids = [int(r["id"]) for r in candidates]
    affected_matches = sorted({int(r["match_id"]) for r in candidates})

    updated = 0
    if row_ids and not dry_run:
        in_tx = conn.in_transaction
        if not in_tx:
            conn.execute("BEGIN")
        try:
            for row_id in row_ids:
                cur = conn.execute(
                    """
                    UPDATE flashscore_match_team_stats
                    SET xg = NULL,
                        xgot = NULL,
                        xgot_faced = NULL,
                        goals_conceded = NULL,
                        goals_prevented = NULL,
                        saves = NULL
                    WHERE id = ?
                    """,
                    (row_id,),
                )
                updated += cur.rowcount
            if not in_tx:
                conn.execute("COMMIT")
        except Exception:
            if not in_tx:
                conn.execute("ROLLBACK")
            raise

    return {
        "rows_matched": len(row_ids),
        "rows_updated": updated,
        "affected_matches": affected_matches,
    }


def clean_ghost_duplicate_players(
    conn: sqlite3.Connection,
    dry_run: bool = False,
    include_zero_ref_pairs: bool = True,
) -> Dict[str, Any]:
    """
    [DB-05] Elimina jugadores fantasma duplicados (mismo nombre normalizado + mismo team_id +
    DOB compatible + 0 referencias comprobadas en todas las tablas de datos hijas).
    Limpia tambien su fila espejo en player_role_groups si (role_group IS NULL AND classified_minutes = 0).
    """
    if not _table_exists(conn, "players"):
        return {
            "removed": [],
            "removed_count": 0,
            "role_groups_removed": 0,
            "skipped_incompatible_dob": [],
            "skipped_with_refs": [],
        }

    player_cols = {r["name"] for r in conn.execute("PRAGMA table_info(players)").fetchall()}
    has_height = "height" in player_cols
    has_position = "position" in player_cols
    has_role_groups = _table_exists(conn, "player_role_groups")

    select_cols = [
        "player_id",
        "name",
        "team_id",
        "date_of_birth",
        "position" if has_position else "NULL AS position",
        "height" if has_height else "NULL AS height",
    ]
    rows = conn.execute(f"SELECT {', '.join(select_cols)} FROM players WHERE team_id IS NOT NULL").fetchall()

    groups: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    for r in rows:
        norm = normalize_player_name(r["name"])
        if not norm:
            continue
        key = (norm, int(r["team_id"]))
        groups.setdefault(key, []).append(
            {
                "player_id": int(r["player_id"]),
                "name": r["name"],
                "team_id": int(r["team_id"]),
                "date_of_birth": r["date_of_birth"],
                "position": r["position"],
                "height": r["height"],
            }
        )

    data_ref_cols = _discover_player_data_ref_columns(conn)

    def _count_data_refs(player_id: int) -> int:
        total = 0
        for tbl, col in data_ref_cols:
            total += int(
                conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE {col} = ?", (player_id,)).fetchone()[0]
            )
        return total

    def _canonical_sort_key(member: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
        return (
            -member["data_refs"],
            0 if member["date_of_birth"] is not None else 1,
            0 if member["position"] is not None else 1,
            0 if member["height"] is not None else 1,
            member["player_id"],
        )

    to_remove: List[Dict[str, Any]] = []
    skipped_incompatible_dob: List[Dict[str, Any]] = []
    skipped_with_refs: List[Dict[str, Any]] = []

    for (norm_name, team_id), members in sorted(groups.items(), key=lambda item: (item[0][1], item[0][0])):
        if len(members) < 2:
            continue

        for m in members:
            m["data_refs"] = _count_data_refs(m["player_id"])

        members.sort(key=_canonical_sort_key)
        keeper = members[0]

        for candidate in members[1:]:
            if candidate["data_refs"] > 0:
                skipped_with_refs.append(
                    {
                        "player_id": candidate["player_id"],
                        "name": candidate["name"],
                        "team_id": team_id,
                        "data_refs": candidate["data_refs"],
                        "keeper_id": keeper["player_id"],
                    }
                )
                continue

            if not include_zero_ref_pairs and keeper["data_refs"] == 0:
                continue

            compatible, dob_reason = are_dobs_compatible(
                keeper["date_of_birth"], candidate["date_of_birth"]
            )
            if not compatible:
                skipped_incompatible_dob.append(
                    {
                        "normalized_name": norm_name,
                        "team_id": team_id,
                        "keeper_id": keeper["player_id"],
                        "keeper_dob": keeper["date_of_birth"],
                        "candidate_id": candidate["player_id"],
                        "candidate_dob": candidate["date_of_birth"],
                        "reason": dob_reason,
                    }
                )
                continue

            if has_role_groups:
                prg = conn.execute(
                    "SELECT role_group, classified_minutes FROM player_role_groups WHERE player_id = ?",
                    (candidate["player_id"],),
                ).fetchone()
                if prg is not None and (
                    prg["role_group"] is not None or int(prg["classified_minutes"] or 0) != 0
                ):
                    skipped_with_refs.append(
                        {
                            "player_id": candidate["player_id"],
                            "name": candidate["name"],
                            "team_id": team_id,
                            "data_refs": 0,
                            "keeper_id": keeper["player_id"],
                            "reason": "non_empty_player_role_groups",
                        }
                    )
                    continue

            to_remove.append(
                {
                    "ghost_player_id": candidate["player_id"],
                    "ghost_name": candidate["name"],
                    "ghost_dob": candidate["date_of_birth"],
                    "team_id": team_id,
                    "keeper_player_id": keeper["player_id"],
                    "keeper_name": keeper["name"],
                    "keeper_dob": keeper["date_of_birth"],
                    "keeper_data_refs": keeper["data_refs"],
                    "dob_match": dob_reason,
                }
            )

    removed_count = 0
    role_groups_removed = 0
    if to_remove and not dry_run:
        in_tx = conn.in_transaction
        if not in_tx:
            conn.execute("BEGIN")
        try:
            for item in to_remove:
                ghost_id = item["ghost_player_id"]
                if has_role_groups:
                    cur_prg = conn.execute(
                        """
                        DELETE FROM player_role_groups
                        WHERE player_id = ?
                          AND role_group IS NULL
                          AND COALESCE(classified_minutes, 0) = 0
                        """,
                        (ghost_id,),
                    )
                    role_groups_removed += cur_prg.rowcount
                cur_p = conn.execute("DELETE FROM players WHERE player_id = ?", (ghost_id,))
                removed_count += cur_p.rowcount
            if not in_tx:
                conn.execute("COMMIT")
        except Exception:
            if not in_tx:
                conn.execute("ROLLBACK")
            raise

    return {
        "removed": to_remove,
        "removed_count": len(to_remove) if dry_run else removed_count,
        "role_groups_removed": role_groups_removed,
        "skipped_incompatible_dob": skipped_incompatible_dob,
        "skipped_with_refs": skipped_with_refs,
        "checked_ref_columns_count": len(data_ref_cols),
    }


def clean_non_played_match_shots(
    conn: sqlite3.Connection,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    [DB-07] Elimina de player_shots_xg y player_shots los tiros asociados a partidos
    con status != 'played'.
    """
    if not _table_exists(conn, "player_shots") or not _table_exists(conn, "matches"):
        return {"shots_matched": 0, "shots_deleted": 0, "shots_xg_deleted": 0, "by_match": {}}

    rows = conn.execute(
        """
        SELECT ps.shot_id, ps.match_id, m.status
        FROM player_shots ps
        JOIN matches m ON m.match_id = ps.match_id
        WHERE m.status != 'played'
        ORDER BY ps.match_id, ps.shot_id
        """
    ).fetchall()

    shot_ids = [int(r["shot_id"]) for r in rows]
    by_match: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        mid = int(r["match_id"])
        entry = by_match.setdefault(mid, {"status": r["status"], "shots": 0})
        entry["shots"] += 1

    shots_xg_deleted = 0
    shots_deleted = 0
    has_shots_xg = _table_exists(conn, "player_shots_xg")

    if shot_ids and not dry_run:
        placeholders = ", ".join("?" for _ in shot_ids)
        in_tx = conn.in_transaction
        if not in_tx:
            conn.execute("BEGIN")
        try:
            if has_shots_xg:
                cur_xg = conn.execute(
                    f"DELETE FROM player_shots_xg WHERE shot_id IN ({placeholders})",
                    tuple(shot_ids),
                )
                shots_xg_deleted = cur_xg.rowcount
            cur_s = conn.execute(
                f"DELETE FROM player_shots WHERE shot_id IN ({placeholders})",
                tuple(shot_ids),
            )
            shots_deleted = cur_s.rowcount
            if not in_tx:
                conn.execute("COMMIT")
        except Exception:
            if not in_tx:
                conn.execute("ROLLBACK")
            raise

    return {
        "shots_matched": len(shot_ids),
        "shots_deleted": shots_deleted,
        "shots_xg_deleted": shots_xg_deleted,
        "by_match": by_match,
    }


def diagnose_orphan_players_offline(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """
    [DB-01] Diagnostico estrictamente offline (sin escrituras ni red) de todos los
    player_id ausentes en players, buscando nombres reales en tablas locales de incidentes.
    """
    if not _table_exists(conn, "players"):
        return []

    orphan_tables_map: Dict[int, List[str]] = {}
    for tbl, col in ORPHAN_SOURCE_TABLES:
        if not _table_exists(conn, tbl):
            continue
        rows = conn.execute(
            f"""
            SELECT DISTINCT {col} AS pid
            FROM {tbl}
            WHERE {col} IS NOT NULL
              AND {col} NOT IN (SELECT player_id FROM players)
            """
        ).fetchall()
        for r in rows:
            pid = int(r["pid"])
            orphan_tables_map.setdefault(pid, []).append(f"{tbl}.{col}")

    has_pms = _table_exists(conn, "player_match_stats")
    has_passes = _table_exists(conn, "player_passes")
    has_subs = _table_exists(conn, "match_substitution_incidents")
    has_cards = _table_exists(conn, "match_card_incidents")

    results: List[Dict[str, Any]] = []
    for pid in sorted(orphan_tables_map):
        pms_matches = 0
        minutes_played = 0
        team_ids: List[int] = []
        if has_pms:
            pms_row = conn.execute(
                """
                SELECT COUNT(*) AS matches,
                       COALESCE(SUM(minutes_played), 0) AS mins
                FROM player_match_stats
                WHERE player_id = ?
                """,
                (pid,),
            ).fetchone()
            pms_matches = int(pms_row["matches"] or 0)
            minutes_played = int(pms_row["mins"] or 0)
            team_ids = [
                int(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT team_id FROM player_match_stats WHERE player_id = ? AND team_id IS NOT NULL ORDER BY team_id",
                    (pid,),
                ).fetchall()
            ]

        passes_count = 0
        if has_passes:
            passes_count = int(
                conn.execute("SELECT COUNT(*) FROM player_passes WHERE player_id = ?", (pid,)).fetchone()[0]
            )

        local_names: set[str] = set()
        if has_subs:
            for r in conn.execute(
                "SELECT DISTINCT player_in_name FROM match_substitution_incidents WHERE player_in_id = ? AND player_in_name IS NOT NULL",
                (pid,),
            ).fetchall():
                local_names.add(str(r[0]))
            for r in conn.execute(
                "SELECT DISTINCT player_out_name FROM match_substitution_incidents WHERE player_out_id = ? AND player_out_name IS NOT NULL",
                (pid,),
            ).fetchall():
                local_names.add(str(r[0]))
            if not team_ids:
                team_ids = [
                    int(r[0])
                    for r in conn.execute(
                        "SELECT DISTINCT team_id FROM match_substitution_incidents WHERE (player_in_id = ? OR player_out_id = ?) AND team_id IS NOT NULL ORDER BY team_id",
                        (pid, pid),
                    ).fetchall()
                ]
        if has_cards:
            for r in conn.execute(
                "SELECT DISTINCT player_name FROM match_card_incidents WHERE player_id = ? AND player_name IS NOT NULL",
                (pid,),
            ).fetchall():
                local_names.add(str(r[0]))

        results.append(
            {
                "player_id": pid,
                "pms_matches": pms_matches,
                "minutes_played": minutes_played,
                "passes": passes_count,
                "team_ids": team_ids,
                "local_names": sorted(local_names),
                "sources": sorted(orphan_tables_map[pid]),
            }
        )

    return results


def run_cleanup_s1a(
    db_path: str,
    dry_run: bool = False,
    include_zero_ref_pairs: bool = True,
) -> Dict[str, Any]:
    """Ejecuta las rutinas de saneamiento S1A y diagnostico offline DB-01."""
    conn = get_connection(db_path)
    try:
        db02 = clean_corrupt_flashscore_stats(conn, dry_run=dry_run)
        db05 = clean_ghost_duplicate_players(
            conn, dry_run=dry_run, include_zero_ref_pairs=include_zero_ref_pairs
        )
        db07 = clean_non_played_match_shots(conn, dry_run=dry_run)
        db01 = diagnose_orphan_players_offline(conn)
        return {
            "dry_run": dry_run,
            "db02_flashscore": db02,
            "db05_ghost_players": db05,
            "db07_non_played_shots": db07,
            "db01_orphan_diagnosis": db01,
        }
    finally:
        conn.close()


def _print_summary(report: Dict[str, Any]) -> None:
    mode = "DRY-RUN" if report["dry_run"] else "APPLIED"
    print(f"=== S1A Offline Database Cleanup ({mode}) ===")

    db02 = report["db02_flashscore"]
    print(
        f"[DB-02] Flashscore corrupt ALL rows: matched={db02['rows_matched']}, "
        f"updated={db02['rows_updated']}, matches={db02['affected_matches']}"
    )

    db05 = report["db05_ghost_players"]
    print(
        f"[DB-05] Ghost duplicate players: count={db05['removed_count']}, "
        f"role_groups_deleted={db05['role_groups_removed']}, "
        f"skipped_incompatible_dob={len(db05['skipped_incompatible_dob'])}, "
        f"checked_ref_columns={db05['checked_ref_columns_count']}"
    )
    for item in db05["removed"]:
        print(
            f"  - REMOVED ghost_id={item['ghost_player_id']} ({item['ghost_name']!r}, dob={item['ghost_dob']}) "
            f"team_id={item['team_id']} -> kept keeper_id={item['keeper_player_id']} "
            f"({item['keeper_name']!r}, dob={item['keeper_dob']}, refs={item['keeper_data_refs']}, match={item['dob_match']})"
        )
    for skipped in db05["skipped_incompatible_dob"]:
        print(
            f"  * KEPT (incompatible DOB) team_id={skipped['team_id']} name={skipped['normalized_name']!r}: "
            f"{skipped['keeper_id']} ({skipped['keeper_dob']}) vs {skipped['candidate_id']} ({skipped['candidate_dob']}, {skipped['reason']})"
        )

    db07 = report["db07_non_played_shots"]
    print(
        f"[DB-07] Non-played match shots: matched={db07['shots_matched']}, "
        f"shots_xg_deleted={db07['shots_xg_deleted']}, shots_deleted={db07['shots_deleted']}, "
        f"by_match={db07['by_match']}"
    )

    db01 = report["db01_orphan_diagnosis"]
    pms_orphans = [r for r in db01 if r["pms_matches"] > 0]
    total_mins = sum(r["minutes_played"] for r in db01)
    with_names = [r for r in db01 if r["local_names"]]
    print(
        f"[DB-01] Offline orphan diagnosis (read-only): total_ids={len(db01)} "
        f"(in_pms={len(pms_orphans)}, total_minutes={total_mins}, with_local_name={len(with_names)})"
    )
    for o in db01:
        print(
            f"  - player_id={o['player_id']} teams={o['team_ids']} pms={o['pms_matches']} "
            f"mins={o['minutes_played']} passes={o['passes']} local_names={o['local_names']}"
        )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="S1A offline idempotent cleanup for liga1.db")
    parser.add_argument(
        "--db-path",
        default=os.getenv("DB_PATH", str(PROJECT_ROOT / "liga1.db")),
        help="Path to SQLite database (default: liga1.db)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect and print what would be changed without writing to DB.",
    )
    parser.add_argument(
        "--only-with-active-sibling",
        action="store_true",
        help="Only remove ghost players that have an active sibling (data_refs > 0).",
    )
    args = parser.parse_args(argv)
    report = run_cleanup_s1a(
        db_path=args.db_path,
        dry_run=args.dry_run,
        include_zero_ref_pairs=not args.only_with_active_sibling,
    )
    _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
