"""Batch aggregation of tournament-level stats and xT (Apertura / Clausura).

Populates strictly additive tournament tables without touching any annual table:
  - ``player_tournament_xt``
  - ``player_tournament_stats``
  - ``player_tournament_percentiles`` (delegated to ``tournament_percentiles.py``)
  - ``player_tournament_role_percentiles`` (delegated to ``tournament_percentiles.py``)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from api.core.roles import (
    refresh_player_role_groups,
    refresh_player_tournament_role_groups,
)
from .. import config
from .gk_metrics import MIN_CLEAN_SHEET_MINUTES, _existing_tables, _resolve_on_pitch_interval
from .match_lineups_backfill import (
    DEFAULT_CACHE_DIR,
    INTEGER_STAT_KEY_MAP,
    _clean_int,
    extract_lineups_players,
)
from .tournament_percentiles import compute_and_store_tournament_percentiles
from .xt_model import MODEL_VERSION, compute_p90

logger = logging.getLogger(__name__)

TOURNAMENTS: Tuple[str, ...] = ("Apertura", "Clausura")
FINAL_THIRD_X_THRESHOLD: float = 200.0 / 3.0

# FIFA standard pitch & penalty box constants (aligned with scraper/sources/team_metrics.py)
PITCH_LENGTH_M: float = 105.0
PITCH_WIDTH_M: float = 68.0
PENALTY_BOX_LENGTH_M: float = 16.5
PENALTY_BOX_HALF_WIDTH_M: float = 20.16  # 40.32m total width


def is_shot_inside_fifa_box(coord_x: Optional[float], coord_y: Optional[float]) -> bool:
    """Return True if raw Sofascore shot coordinates fall inside the FIFA 16.5 x 40.32m penalty box."""
    if coord_x is None or coord_y is None:
        return False
    x_m = float(coord_x) * (PITCH_LENGTH_M / 100.0)
    y_m = float(coord_y) * (PITCH_WIDTH_M / 100.0)
    return x_m <= PENALTY_BOX_LENGTH_M and abs(y_m - (PITCH_WIDTH_M / 2.0)) <= PENALTY_BOX_HALF_WIDTH_M

GK_ONLY_LINEUP_COLS: Tuple[str, ...] = (
    "saves", "saved_shots_inside_box", "high_claims",
    "runs_out", "successful_runs_out", "punches",
)

UNIVERSAL_LINEUP_COLS: Tuple[str, ...] = (
    "total_passes", "accurate_passes", "accurate_long_balls", "total_long_balls",
    "accurate_crosses", "total_crosses", "aerial_duels_won", "aerial_duels_lost",
    "total_duels_won", "total_duels_lost", "big_chances_created", "big_chances_missed",
    "dribbled_past", "dispossessed", "possession_lost", "blocked_shots",
    "hit_woodwork", "offsides", "successful_dribbles", "total_dribbles",
    "clearances", "error_lead_to_shot", "error_lead_to_goal",
    "fouls", "was_fouled",
)

# Pre-existing match_stats columns that are ONLY backfilled when currently NULL
# (preserving original scraped match snapshots such as match_sheet_03 tests)
COALESCE_PREEXISTING_LINEUP_MAP: Dict[str, Tuple[str, ...]] = {
    "tackles": ("totalTackle", "tackles"),
    "interceptions": ("interceptionWon", "interceptions"),
    "key_passes": ("keyPass", "keyPasses"),
    "total_shots": ("totalShots",),
    "shots_on_target": ("onTargetScoringAttempt", "shotsOnTarget"),
}

ALL_COUNTABLE_LINEUP_COLS: Tuple[str, ...] = UNIVERSAL_LINEUP_COLS + GK_ONLY_LINEUP_COLS

PTS_COLUMNS: Tuple[str, ...] = (
    "player_id", "season_id", "tournament", "team_id",
    "appearances", "started", "minutes_played",
    "goals", "assists", "yellow_cards", "red_cards", "rating",
    "total_shots", "shots_on_target", "blocked_shots",
    "big_chances_missed", "hit_woodwork", "expected_goals",
    "goal_conversion_percentage", "offsides",
    "accurate_passes", "accurate_passes_percentage", "key_passes",
    "accurate_long_balls", "accurate_long_balls_percentage",
    "accurate_crosses", "accurate_crosses_percentage", "total_crosses",
    "accurate_final_third_passes", "big_chances_created", "pass_to_assist",
    "successful_dribbles", "successful_dribbles_percentage",
    "ground_duels_won", "ground_duels_won_percentage",
    "aerial_duels_won", "aerial_duels_won_percentage",
    "total_duels_won", "total_duels_won_percentage",
    "tackles", "interceptions", "clearances", "dribbled_past",
    "error_lead_to_goal", "error_lead_to_shot",
    "fouls", "was_fouled", "dispossessed", "possession_lost",
    "saves", "clean_sheets",
    "saved_shots_inside_box", "saved_shots_outside_box",
    "goals_conceded_inside_box", "goals_conceded_outside_box",
    "high_claims", "successful_runs_out", "punches", "runs_out",
    "calculated_at",
)


def verify_lineups_cache_gate(
    conn: sqlite3.Connection,
    season_id: int,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Dict[int, dict[str, Any]]:
    """Verify 100% of played matches have a valid raw lineups JSON on disk."""
    match_ids = [
        int(r[0])
        for r in conn.execute(
            "SELECT match_id FROM matches WHERE season_id = ? AND status = 'played' ORDER BY match_id ASC",
            (season_id,),
        ).fetchall()
    ]
    if not match_ids:
        raise RuntimeError(f"No played matches found for season_id={season_id}.")

    missing: List[int] = []
    invalid: List[Tuple[int, str]] = []
    payloads: Dict[int, dict[str, Any]] = {}

    for mid in match_ids:
        path = cache_dir / f"{mid}.json"
        if not path.exists():
            missing.append(mid)
            continue
        try:
            with path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or ("home" not in data and "away" not in data):
                invalid.append((mid, "missing home/away keys"))
                continue
            payloads[mid] = data
        except Exception as exc:
            invalid.append((mid, str(exc)))

    if missing or invalid:
        raise RuntimeError(
            f"Lineups cache gate FAILED for season_id={season_id}: "
            f"valid={len(payloads)}/{len(match_ids)}, missing={len(missing)}, invalid={len(invalid)}."
        )

    logger.info("Lineups cache gate PASSED: %d/%d valid JSON files.", len(payloads), len(match_ids))
    return payloads


def _match_has_stats_block(payload: dict[str, Any]) -> bool:
    for _, stats_dict in extract_lineups_players(payload):
        if "totalPass" in stats_dict and stats_dict.get("totalPass") is not None:
            return True
    return False


def _extract_int_key(raw_stats: dict[str, Any], col: str) -> Optional[int]:
    for key in INTEGER_STAT_KEY_MAP[col]:
        if key in raw_stats:
            val = _clean_int(raw_stats.get(key))
            if val is not None:
                return val
    return None


def apply_lineups_null_zero_rule(
    conn: sqlite3.Connection,
    season_id: int,
    payloads: Dict[int, dict[str, Any]],
) -> Dict[str, int]:
    """Apply explicit NULL-vs-0 rule onto ``player_match_stats`` from cached lineups."""
    gk_ids: Set[int] = {
        int(r[0])
        for r in conn.execute(
            "SELECT player_id FROM players WHERE position_group = 'Goalkeeper'"
        ).fetchall()
    }

    update_cols = list(ALL_COUNTABLE_LINEUP_COLS) + ["ground_duels_won", "ground_duels_lost"]
    coalesce_cols = list(COALESCE_PREEXISTING_LINEUP_MAP.keys())
    set_clause = ", ".join(
        [f"{c} = ?" for c in update_cols]
        + [f"{c} = COALESCE({c}, ?)" for c in coalesce_cols]
    )
    sql = (
        f"UPDATE player_match_stats SET {set_clause}, "
        "accurate_passes_pct = COALESCE(?, accurate_passes_pct) "
        "WHERE match_id = ? AND player_id = ?"
    )

    audit = {
        "matches_total": len(payloads),
        "matches_with_stats_block": 0,
        "matches_without_stats_block": 0,
        "active_rows_with_stats_block": 0,
        "active_rows_kept_null_no_block": 0,
        "zero_filled_cells": 0,
        "zero_filled_rows": 0,
        "rows_updated": 0,
    }
    batch: List[Tuple[Any, ...]] = []

    for match_id, payload in payloads.items():
        has_block = _match_has_stats_block(payload)
        audit["matches_with_stats_block" if has_block else "matches_without_stats_block"] += 1

        pms_mins = {
            int(r[0]): int(r[1])
            for r in conn.execute(
                "SELECT player_id, COALESCE(minutes_played, 0) FROM player_match_stats WHERE match_id = ?",
                (match_id,),
            ).fetchall()
        }
        if not has_block:
            audit["active_rows_kept_null_no_block"] += sum(1 for m in pms_mins.values() if m > 0)
            continue

        lineup_map = {pid: st for pid, st in extract_lineups_players(payload)}
        for pid, mins in pms_mins.items():
            if mins <= 0:
                continue
            audit["active_rows_with_stats_block"] += 1
            raw_stats = lineup_map.get(pid, {})
            is_gk = pid in gk_ids
            row_vals: Dict[str, Optional[int]] = {}
            row_zero_fills = 0

            for col in ALL_COUNTABLE_LINEUP_COLS:
                val = _extract_int_key(raw_stats, col)
                if col in GK_ONLY_LINEUP_COLS and not is_gk:
                    row_vals[col] = val
                    continue
                if val is None:
                    val = 0
                    row_zero_fills += 1
                row_vals[col] = val

            if row_zero_fills > 0:
                audit["zero_filled_cells"] += row_zero_fills
                audit["zero_filled_rows"] += 1

            tdw, adw = row_vals["total_duels_won"], row_vals["aerial_duels_won"]
            tdl, adl = row_vals["total_duels_lost"], row_vals["aerial_duels_lost"]
            row_vals["ground_duels_won"] = max(0, tdw - adw) if (tdw is not None and adw is not None) else None
            row_vals["ground_duels_lost"] = max(0, tdl - adl) if (tdl is not None and adl is not None) else None

            ap, tp = row_vals["accurate_passes"], row_vals["total_passes"]
            ap_pct = (ap / tp) * 100.0 if (ap is not None and tp is not None and tp > 0) else None

            coalesce_vals = []
            for c_col, cand_keys in COALESCE_PREEXISTING_LINEUP_MAP.items():
                c_val = None
                for k in cand_keys:
                    if k in raw_stats:
                        c_val = _clean_int(raw_stats.get(k))
                        if c_val is not None:
                            break
                coalesce_vals.append(0 if c_val is None else c_val)

            batch.append(
                tuple(row_vals[c] for c in update_cols)
                + tuple(coalesce_vals)
                + (ap_pct, match_id, pid)
            )

    if batch:
        with conn:
            conn.executemany(sql, batch)
        audit["rows_updated"] = len(batch)

    logger.info("NULL-vs-0 rule applied: %s", audit)
    return audit


def _get_tournament_match_ids(conn: sqlite3.Connection, season_id: int, tournament: str) -> List[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT tmm.match_id
        FROM team_match_metrics tmm
        JOIN matches m ON m.match_id = tmm.match_id
        WHERE tmm.season_id = ? AND tmm.tournament = ?
          AND m.season_id = ? AND m.status = 'played'
        ORDER BY tmm.match_id ASC
        """,
        (season_id, tournament, season_id),
    ).fetchall()
    return [int(r[0]) for r in rows]


def aggregate_player_tournament_xt(
    conn: sqlite3.Connection,
    season_id: int,
    tournament: str,
    match_ids: List[int],
    calculated_at: str,
    model_version: str = MODEL_VERSION,
) -> int:
    """Idempotently aggregate ``player_match_xt`` into ``player_tournament_xt``."""
    conn.execute(
        "DELETE FROM player_tournament_xt WHERE season_id = ? AND tournament = ?",
        (season_id, tournament),
    )
    if not match_ids:
        return 0

    ph = ",".join("?" for _ in match_ids)
    rows = conn.execute(
        f"""
        SELECT
            pmx.player_id, pmx.season_id,
            (
                SELECT pmx2.team_id FROM player_match_xt pmx2
                WHERE pmx2.player_id = pmx.player_id AND pmx2.season_id = pmx.season_id
                  AND pmx2.match_id IN ({ph})
                ORDER BY pmx2.match_id DESC LIMIT 1
            ) AS resolved_team_id,
            SUM(pmx.minutes_played) AS minutes_played,
            SUM(pmx.xt_pass_pos) AS xt_pass_pos,
            SUM(pmx.xt_pass_net) AS xt_pass_net,
            SUM(pmx.xt_pass_loss_origin) AS xt_pass_loss_origin,
            SUM(pmx.xt_carry_pos) AS xt_carry_pos,
            SUM(pmx.xt_carry_net) AS xt_carry_net,
            SUM(pmx.xt_total_pos) AS xt_total_pos,
            SUM(pmx.xt_total_net) AS xt_total_net,
            SUM(pmx.prog_xt_passes) AS prog_xt_passes,
            SUM(pmx.prog_xt_carries) AS prog_xt_carries
        FROM player_match_xt pmx
        WHERE pmx.season_id = ? AND pmx.match_id IN ({ph})
        GROUP BY pmx.player_id, pmx.season_id
        ORDER BY pmx.player_id ASC
        """,
        tuple(match_ids) + (season_id,) + tuple(match_ids),
    ).fetchall()

    records = []
    for r in rows:
        mins = int(r["minutes_played"] or 0)
        xp, xn, xl = float(r["xt_pass_pos"] or 0.0), float(r["xt_pass_net"] or 0.0), float(r["xt_pass_loss_origin"] or 0.0)
        cp, cn = float(r["xt_carry_pos"] or 0.0), float(r["xt_carry_net"] or 0.0)
        tp, tn = float(r["xt_total_pos"] or 0.0), float(r["xt_total_net"] or 0.0)
        records.append(
            (
                int(r["player_id"]), int(r["season_id"]), tournament, r["resolved_team_id"], mins,
                xp, xn, xl, cp, cn, tp, tn,
                compute_p90(tp, mins), compute_p90(xp, mins), compute_p90(cp, mins), compute_p90(tn, mins),
                int(r["prog_xt_passes"] or 0), int(r["prog_xt_carries"] or 0),
                model_version, calculated_at,
            )
        )

    conn.executemany(
        """
        INSERT INTO player_tournament_xt (
            player_id, season_id, tournament, team_id, minutes_played,
            xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
            xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
            xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
            prog_xt_passes, prog_xt_carries, model_version, calculated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        records,
    )
    return len(records)


def _compute_gk_tournament_conceded_and_cs(
    conn: sqlite3.Connection,
    match_ids: List[int],
) -> Dict[int, Tuple[int, int, int]]:
    """Compute ``(clean_sheets, gc_inside_box, gc_outside_box)`` per GK in ``match_ids``."""
    if not match_ids:
        return {}
    tables = _existing_tables(conn)
    has_goal_incidents = "match_goal_incidents" in tables
    ph = ",".join("?" for _ in match_ids)

    gk_matches = conn.execute(
        f"""
        SELECT pms.player_id, pms.match_id, pms.team_id,
               COALESCE(pms.minutes_played, 0) AS minutes_played,
               COALESCE(pms.was_substitute, 0) AS was_substitute,
               m.home_team_id, m.away_team_id, m.home_score, m.away_score
        FROM player_match_stats pms
        JOIN players p ON p.player_id = pms.player_id
        JOIN matches m ON m.match_id = pms.match_id
        WHERE p.position_group = 'Goalkeeper'
          AND COALESCE(pms.minutes_played, 0) > 0
          AND pms.match_id IN ({ph})
        """,
        tuple(match_ids),
    ).fetchall()

    goal_shots_map: Dict[Tuple[int, int], List[Tuple[Optional[float], Optional[float]]]] = {}
    for gs in conn.execute(
        f"SELECT match_id, is_home, coord_x, coord_y FROM player_shots "
        f"WHERE match_id IN ({ph}) AND shot_type = 'goal' ORDER BY match_id ASC, shot_id ASC",
        tuple(match_ids),
    ).fetchall():
        goal_shots_map.setdefault((int(gs["match_id"]), int(gs["is_home"])), []).append(
            (gs["coord_x"], gs["coord_y"])
        )

    results: Dict[int, List[int]] = {}
    for mr in gk_matches:
        pid, mid = int(mr["player_id"]), int(mr["match_id"])
        mins, was_sub = int(mr["minutes_played"]), int(mr["was_substitute"])
        h_score, a_score = mr["home_score"], mr["away_score"]
        acc = results.setdefault(pid, [0, 0, 0])
        if h_score is None or a_score is None:
            continue

        is_home = mr["team_id"] == mr["home_team_id"]
        opp_team_id = mr["away_team_id"] if is_home else mr["home_team_id"]
        opp_is_home = 0 if is_home else 1
        opp_score = int(a_score if is_home else h_score)

        if opp_score == 0:
            if mins >= MIN_CLEAN_SHEET_MINUTES:
                acc[0] += 1
            continue

        shots = goal_shots_map.get((mid, opp_is_home), [])
        if mins >= 90:
            for cx, cy in shots:
                if is_shot_inside_fifa_box(cx, cy):
                    acc[1] += 1
                else:
                    acc[2] += 1
            if opp_score > len(shots):
                acc[1] += opp_score - len(shots)
            continue

        if not has_goal_incidents:
            continue
        opp_goals = conn.execute(
            "SELECT minute FROM match_goal_incidents WHERE match_id = ? AND team_id = ? AND minute IS NOT NULL ORDER BY minute ASC, id ASC",
            (mid, opp_team_id),
        ).fetchall()
        if not opp_goals:
            continue

        on_start, on_end = _resolve_on_pitch_interval(conn, mid, pid, mins, was_sub, tables)
        on_pitch_idx = [i for i, g in enumerate(opp_goals) if on_start <= int(g[0]) <= on_end]
        if not on_pitch_idx:
            if mins >= MIN_CLEAN_SHEET_MINUTES:
                acc[0] += 1
            continue

        for idx in on_pitch_idx:
            if idx < len(shots):
                cx, cy = shots[idx]
                if is_shot_inside_fifa_box(cx, cy):
                    acc[1] += 1
                else:
                    acc[2] += 1
            else:
                acc[1] += 1

    return {pid: (v[0], v[1], v[2]) for pid, v in results.items()}


def _safe_pct(num: Optional[int], den: Optional[int]) -> Optional[float]:
    if num is None or den is None or den <= 0:
        return None
    return round((float(num) / float(den)) * 100.0, 2)


def aggregate_player_tournament_stats(
    conn: sqlite3.Connection,
    season_id: int,
    tournament: str,
    match_ids: List[int],
    calculated_at: str,
) -> int:
    """Idempotently aggregate match-level data into ``player_tournament_stats``."""
    conn.execute(
        "DELETE FROM player_tournament_stats WHERE season_id = ? AND tournament = ?",
        (season_id, tournament),
    )
    if not match_ids:
        return 0

    ph = ",".join("?" for _ in match_ids)
    pms_rows = conn.execute(
        f"""
        SELECT
            pms.player_id, p.position_group,
            (
                SELECT pms2.team_id FROM player_match_stats pms2
                JOIN matches m2 ON m2.match_id = pms2.match_id
                WHERE pms2.player_id = pms.player_id AND pms2.match_id IN ({ph})
                  AND COALESCE(pms2.minutes_played, 0) > 0
                ORDER BY m2.match_date DESC, pms2.match_id DESC LIMIT 1
            ) AS latest_team_id,
            COUNT(*) AS appearances,
            SUM(CASE WHEN COALESCE(pms.was_substitute, 0) = 0 THEN 1 ELSE 0 END) AS started,
            SUM(COALESCE(pms.minutes_played, 0)) AS minutes_played,
            AVG(pms.sofascore_rating) AS rating,
            SUM(COALESCE(pms.goals, 0)) AS goals,
            SUM(COALESCE(pms.assists, 0)) AS assists,
            SUM(pms.total_shots) AS total_shots,
            SUM(pms.shots_on_target) AS shots_on_target,
            SUM(pms.key_passes) AS key_passes,
            SUM(pms.tackles) AS tackles,
            SUM(pms.interceptions) AS interceptions,
            SUM(pms.fouls) AS fouls,
            SUM(pms.was_fouled) AS was_fouled,
            SUM(pms.blocked_shots) AS blocked_shots,
            SUM(pms.big_chances_missed) AS big_chances_missed,
            SUM(pms.hit_woodwork) AS hit_woodwork,
            SUM(pms.offsides) AS offsides,
            SUM(pms.accurate_passes) AS accurate_passes,
            SUM(pms.total_passes) AS total_passes,
            SUM(pms.accurate_long_balls) AS accurate_long_balls,
            SUM(pms.total_long_balls) AS total_long_balls,
            SUM(pms.accurate_crosses) AS accurate_crosses,
            SUM(pms.total_crosses) AS total_crosses,
            SUM(pms.big_chances_created) AS big_chances_created,
            SUM(pms.successful_dribbles) AS successful_dribbles,
            SUM(pms.total_dribbles) AS total_dribbles,
            SUM(pms.ground_duels_won) AS ground_duels_won,
            SUM(pms.ground_duels_lost) AS ground_duels_lost,
            SUM(pms.aerial_duels_won) AS aerial_duels_won,
            SUM(pms.aerial_duels_lost) AS aerial_duels_lost,
            SUM(pms.total_duels_won) AS total_duels_won,
            SUM(pms.total_duels_lost) AS total_duels_lost,
            SUM(pms.clearances) AS clearances,
            SUM(pms.dribbled_past) AS dribbled_past,
            SUM(pms.error_lead_to_goal) AS error_lead_to_goal,
            SUM(pms.error_lead_to_shot) AS error_lead_to_shot,
            SUM(pms.dispossessed) AS dispossessed,
            SUM(pms.possession_lost) AS possession_lost,
            SUM(pms.saves) AS saves,
            SUM(pms.saved_shots_inside_box) AS saved_shots_inside_box,
            SUM(pms.high_claims) AS high_claims,
            SUM(pms.successful_runs_out) AS successful_runs_out,
            SUM(pms.punches) AS punches,
            SUM(pms.runs_out) AS runs_out
        FROM player_match_stats pms
        JOIN players p ON p.player_id = pms.player_id
        WHERE pms.match_id IN ({ph}) AND COALESCE(pms.minutes_played, 0) > 0
        GROUP BY pms.player_id, p.position_group
        ORDER BY pms.player_id ASC
        """,
        tuple(match_ids) + tuple(match_ids),
    ).fetchall()

    cards_map = {
        int(cr["player_id"]): (int(cr["yellows"] or 0), int(cr["reds"] or 0))
        for cr in conn.execute(
            f"SELECT player_id, "
            f"SUM(CASE WHEN card_type = 'yellow' THEN 1 ELSE 0 END) AS yellows, "
            f"SUM(CASE WHEN card_type IN ('red', 'yellowRed') THEN 1 ELSE 0 END) AS reds "
            f"FROM match_card_incidents WHERE match_id IN ({ph}) AND COALESCE(rescinded, 0) = 0 "
            f"GROUP BY player_id",
            tuple(match_ids),
        ).fetchall()
    }
    xg_map = {
        int(xr["player_id"]): float(xr["xg_sum"] or 0.0)
        for xr in conn.execute(
            f"""
            SELECT
                ps.player_id,
                SUM(
                    CASE
                        WHEN COALESCE(
                            (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                            OR (ps.is_home = 0 AND pms.team_id = m.home_team_id),
                            0
                        ) = 0
                        THEN psx.calculated_xg
                        ELSE 0.0
                    END
                ) AS xg_sum
            FROM player_shots ps
            JOIN matches m ON m.match_id = ps.match_id
            JOIN player_shots_xg psx ON psx.shot_id = ps.shot_id
            LEFT JOIN player_match_stats pms
                   ON pms.match_id = ps.match_id AND pms.player_id = ps.player_id
            WHERE ps.match_id IN ({ph})
              AND m.status = 'played'
              AND psx.calculated_xg IS NOT NULL
            GROUP BY ps.player_id
            """,
            tuple(match_ids),
        ).fetchall()
    }
    f3_map = {
        int(fr["player_id"]): int(fr["f3_cnt"] or 0)
        for fr in conn.execute(
            f"SELECT player_id, COUNT(*) AS f3_cnt FROM player_passes "
            f"WHERE match_id IN ({ph}) AND is_successful = 1 AND x_end >= ? GROUP BY player_id",
            tuple(match_ids) + (FINAL_THIRD_X_THRESHOLD,),
        ).fetchall()
    }
    gk_derived_map = _compute_gk_tournament_conceded_and_cs(conn, match_ids)

    records: List[Tuple[Any, ...]] = []
    for r in pms_rows:
        pid = int(r["player_id"])
        is_gk = r["position_group"] == "Goalkeeper"
        yellows, reds = cards_map.get(pid, (0, 0))
        goals, total_shots = int(r["goals"]), r["total_shots"]
        acc_p, tot_p = r["accurate_passes"], r["total_passes"]
        acc_lb, tot_lb = r["accurate_long_balls"], r["total_long_balls"]
        acc_cr, tot_cr = r["accurate_crosses"], r["total_crosses"]
        succ_dr, tot_dr = r["successful_dribbles"], r["total_dribbles"]
        gdw, gdl = r["ground_duels_won"], r["ground_duels_lost"]
        adw, adl = r["aerial_duels_won"], r["aerial_duels_lost"]
        tdw, tdl = r["total_duels_won"], r["total_duels_lost"]

        gd_tot = (gdw + gdl) if (gdw is not None and gdl is not None) else None
        ad_tot = (adw + adl) if (adw is not None and adl is not None) else None
        td_tot = (tdw + tdl) if (tdw is not None and tdl is not None) else None

        if is_gk:
            cs, gc_in, gc_out = gk_derived_map.get(pid, (0, 0, 0))
            saves_v, sib_v = r["saves"], r["saved_shots_inside_box"]
            hc_v, sro_v, punches_v, ro_v = r["high_claims"], r["successful_runs_out"], r["punches"], r["runs_out"]
        else:
            cs = gc_in = gc_out = saves_v = sib_v = hc_v = sro_v = punches_v = ro_v = None

        records.append(
            (
                pid, season_id, tournament, r["latest_team_id"],
                int(r["appearances"]), int(r["started"]), int(r["minutes_played"]),
                goals, int(r["assists"]), yellows, reds,
                round(float(r["rating"]), 4) if r["rating"] is not None else None,
                total_shots, r["shots_on_target"], r["blocked_shots"],
                r["big_chances_missed"], r["hit_woodwork"], round(xg_map.get(pid, 0.0), 4),
                _safe_pct(goals, total_shots), r["offsides"],
                acc_p, _safe_pct(acc_p, tot_p), r["key_passes"],
                acc_lb, _safe_pct(acc_lb, tot_lb),
                acc_cr, _safe_pct(acc_cr, tot_cr), tot_cr,
                f3_map.get(pid, 0), r["big_chances_created"], None,
                succ_dr, _safe_pct(succ_dr, tot_dr),
                gdw, _safe_pct(gdw, gd_tot),
                adw, _safe_pct(adw, ad_tot),
                tdw, _safe_pct(tdw, td_tot),
                r["tackles"], r["interceptions"], r["clearances"], r["dribbled_past"],
                r["error_lead_to_goal"], r["error_lead_to_shot"],
                r["fouls"], r["was_fouled"], r["dispossessed"], r["possession_lost"],
                saves_v, cs, sib_v, None, gc_in, gc_out,
                hc_v, sro_v, punches_v, ro_v, calculated_at,
            )
        )

    conn.executemany(
        f"INSERT INTO player_tournament_stats ({', '.join(PTS_COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in PTS_COLUMNS)})",
        records,
    )
    return len(records)


def compute_all_tournament_tables(
    conn: sqlite3.Connection,
    season_id: int = config.SEASON_ID,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    require_lineups_cache: bool = True,
) -> Dict[str, Any]:
    """Run gate check, NULL-vs-0 normalization, and full Apertura/Clausura aggregation."""
    if not isinstance(conn, sqlite3.Connection):
        return {"season_id": None, "skipped": True, "tournaments": {}}

    conn.row_factory = sqlite3.Row
    calculated_at = datetime.now(timezone.utc).isoformat()

    null_zero_audit: Dict[str, Any]
    if require_lineups_cache:
        payloads = verify_lineups_cache_gate(conn, season_id=season_id, cache_dir=cache_dir)
        total_season_matches = len(payloads)
        null_zero_audit = apply_lineups_null_zero_rule(conn, season_id=season_id, payloads=payloads)
    else:
        try:
            payloads = verify_lineups_cache_gate(conn, season_id=season_id, cache_dir=cache_dir)
            total_season_matches = len(payloads)
            null_zero_audit = apply_lineups_null_zero_rule(conn, season_id=season_id, payloads=payloads)
        except RuntimeError as exc:
            logger.warning(
                "Lineups cache gate incomplete (%s); refreshing tournament aggregates without NULL-vs-0 backfill.",
                exc,
            )
            row = conn.execute(
                "SELECT COUNT(*) FROM matches WHERE season_id = ? AND status = 'played'",
                (season_id,),
            ).fetchone()
            total_season_matches = int(row[0] or 0) if row else 0
            null_zero_audit = {"skipped": True, "reason": str(exc)}
            if total_season_matches == 0:
                return {
                    "season_id": season_id,
                    "total_season_matches": 0,
                    "null_zero_audit": null_zero_audit,
                    "tournaments": {},
                }

    tournament_reports: Dict[str, Any] = {}
    for tournament in TOURNAMENTS:
        match_ids = _get_tournament_match_ids(conn, season_id, tournament)
        if not match_ids:
            if require_lineups_cache:
                raise RuntimeError(f"Tournament '{tournament}' has 0 played matches for season_id={season_id}.")
            logger.info(
                "Tournament '%s' has 0 played matches for season_id=%d; skipping.",
                tournament,
                season_id,
            )
            tournament_reports[tournament] = {"matches": 0, "skipped": True}
            continue

        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with conn:
                xt_rows = aggregate_player_tournament_xt(
                    conn, season_id, tournament, match_ids, calculated_at
                )
        finally:
            conn.execute("PRAGMA foreign_keys = ON")

        with conn:
            stats_rows = aggregate_player_tournament_stats(
                conn, season_id, tournament, match_ids, calculated_at
            )
            pct_report = compute_and_store_tournament_percentiles(
                conn,
                season_id=season_id,
                tournament=tournament,
                tourney_matches=len(match_ids),
                total_season_matches=total_season_matches,
            )

        tournament_reports[tournament] = {
            "matches": len(match_ids),
            "xt_rows": xt_rows,
            "stats_rows": stats_rows,
            "percentiles": pct_report,
        }

    roles_refreshed: Dict[str, Any] = {}
    objects = {
        str(r[0])
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
    }
    if {"player_role_groups", "player_role_groups_v"}.issubset(objects):
        roles_refreshed["annual"] = refresh_player_role_groups(conn)
    if {"player_tournament_role_groups", "player_tournament_role_groups_v"}.issubset(objects):
        roles_refreshed["tournament"] = refresh_player_tournament_role_groups(conn, season_id=season_id)

    return {
        "season_id": season_id,
        "total_season_matches": total_season_matches,
        "null_zero_audit": null_zero_audit,
        "tournaments": tournament_reports,
        "roles_refreshed": roles_refreshed,
    }


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        description="Aggregate Apertura/Clausura stats, xT, and percentiles into player_tournament_*."
    )
    parser.add_argument("--season-id", type=int, default=config.SEASON_ID)
    parser.add_argument("--db-path", type=str, default=config.DB_PATH)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    args = parser.parse_args(argv)

    from ..db import get_connection, run_migrations

    migrations_dir = Path(__file__).resolve().parents[2] / "migrations"
    conn = get_connection(args.db_path)
    try:
        run_migrations(conn, str(migrations_dir))
        report = compute_all_tournament_tables(conn, season_id=args.season_id, cache_dir=args.cache_dir)
    finally:
        conn.close()

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
