"""
SQL extraction, batch aggregation, and persistence for Markovian Expected Threat (v1.1-xt).
Note: Verified via PRAGMA table_info(player_match_xt) and PRAGMA table_info(player_season_xt)
that xt_received_pos and xt_received_net were omitted in migration 025; insertions omit them.
"""

from datetime import datetime, timezone
import logging
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple
import numpy as np

from scraper.sources.xt_model import (
    GRID_COLS,
    GRID_ROWS,
    MODEL_VERSION,
    NUM_CELLS,
    OPEN_PLAY_SHOT_SITUATIONS,
    SHRINKAGE_M,
    align_shot_coords,
    cell_to_flat_idx,
    compute_p90,
    compute_shot_values_eb,
    coord_to_cell,
    flat_idx_to_cell,
    is_corner_g1,
    solve_xt_linear,
    solve_xt_system,
    solve_xt_value_iteration,
)

logger = logging.getLogger(__name__)


def _resolve_target_season_id(conn: sqlite3.Connection, season_id: Optional[int]) -> Optional[int]:
    if not isinstance(conn, sqlite3.Connection):
        return None
    if season_id is not None:
        return int(season_id)
    row = conn.execute(
        """
        SELECT MAX(m.season_id) AS max_season
        FROM matches m
        WHERE m.status = 'played'
          AND EXISTS (SELECT 1 FROM player_passes pp WHERE pp.match_id = m.match_id)
        """
    ).fetchone()
    if row and row["max_season"] is not None:
        return int(row["max_season"])
    fallback = conn.execute("SELECT MAX(season_id) AS max_season FROM matches").fetchone()
    if fallback and fallback["max_season"] is not None:
        return int(fallback["max_season"])
    return None


def aggregate_player_season_xt(
    conn: sqlite3.Connection,
    season_id: int,
    model_version: str = MODEL_VERSION,
    calculated_at: Optional[str] = None,
) -> int:
    """
    Aggregates player_match_xt into player_season_xt grouped strictly by (player_id, season_id),
    resolving team_id deterministically via COALESCE(players.team_id, latest match team_id).
    """
    if calculated_at is None:
        calculated_at = datetime.now(timezone.utc).isoformat()

    conn.execute("DELETE FROM player_season_xt WHERE season_id = ?", (season_id,))

    rows = conn.execute(
        """
        SELECT
            pmx.player_id,
            pmx.season_id,
            COALESCE(
                (SELECT p.team_id FROM players p WHERE p.player_id = pmx.player_id),
                (
                    SELECT pmx2.team_id
                    FROM player_match_xt pmx2
                    WHERE pmx2.player_id = pmx.player_id
                      AND pmx2.season_id = pmx.season_id
                    ORDER BY pmx2.match_id DESC
                    LIMIT 1
                )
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
        WHERE pmx.season_id = ?
        GROUP BY pmx.player_id, pmx.season_id
        ORDER BY pmx.player_id ASC
        """,
        (season_id,),
    ).fetchall()

    season_records = []
    for r in rows:
        mins = int(r["minutes_played"] or 0)
        xt_pass_pos = float(r["xt_pass_pos"] or 0.0)
        xt_pass_net = float(r["xt_pass_net"] or 0.0)
        xt_loss = float(r["xt_pass_loss_origin"] or 0.0)
        xt_carry_pos = float(r["xt_carry_pos"] or 0.0)
        xt_carry_net = float(r["xt_carry_net"] or 0.0)
        xt_total_pos = float(r["xt_total_pos"] or 0.0)
        xt_total_net = float(r["xt_total_net"] or 0.0)

        season_records.append(
            (
                int(r["player_id"]),
                int(r["season_id"]),
                r["resolved_team_id"],
                mins,
                xt_pass_pos,
                xt_pass_net,
                xt_loss,
                xt_carry_pos,
                xt_carry_net,
                xt_total_pos,
                xt_total_net,
                compute_p90(xt_total_pos, mins),
                compute_p90(xt_pass_pos, mins),
                compute_p90(xt_carry_pos, mins),
                compute_p90(xt_total_net, mins),
                int(r["prog_xt_passes"] or 0),
                int(r["prog_xt_carries"] or 0),
                model_version,
                calculated_at,
            )
        )

    conn.executemany(
        """
        INSERT INTO player_season_xt (
            player_id, season_id, team_id, minutes_played,
            xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
            xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
            xt_total_pos_p90, xt_pass_pos_p90, xt_carry_pos_p90, xt_total_net_p90,
            prog_xt_passes, prog_xt_carries, model_version, calculated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        season_records,
    )
    return len(season_records)


def compute_and_store_xt(
    conn: sqlite3.Connection,
    season_id: Optional[int] = None,
    model_version: str = MODEL_VERSION,
) -> Dict[str, Any]:
    """
    Trains the 12x8 Markov xT surface for `season_id` and persists:
      1. xt_grid_cells (96 cells)
      2. player_match_xt
      3. player_season_xt
      4. team_match_metrics (xt_pass_pos, xt_carry_pos, xt_total_pos, xt_total_net, xt_against_pos, xt_against_net)
    """
    conn.row_factory = sqlite3.Row
    target_season = _resolve_target_season_id(conn, season_id)
    if target_season is None:
        logger.warning("No target season found for xT calculation.")
        return {"season_id": None, "cells": 0, "player_matches": 0, "player_seasons": 0}

    calculated_at = datetime.now(timezone.utc).isoformat()
    cursor = conn.cursor()

    # 0. Idempotent cleanup for target season (purge any prior model_version in xt_grid_cells
    #    and initialize non-spatial matches in team_match_metrics.xt_* to NULL)
    cursor.execute(
        "DELETE FROM xt_grid_cells WHERE season_id = ?",
        (target_season,),
    )
    cursor.execute("DELETE FROM player_match_xt WHERE season_id = ?", (target_season,))
    cursor.execute("DELETE FROM player_season_xt WHERE season_id = ?", (target_season,))
    cursor.execute(
        """
        UPDATE team_match_metrics
        SET xt_pass_pos = NULL,
            xt_carry_pos = NULL,
            xt_total_pos = NULL,
            xt_total_net = NULL,
            xt_against_pos = NULL,
            xt_against_net = NULL
        WHERE season_id = ?
        """,
        (target_season,),
    )

    # 1. Identify played matches in target_season that have spatial coverage in player_passes
    spatial_match_rows = cursor.execute(
        """
        SELECT DISTINCT m.match_id
        FROM matches m
        WHERE m.season_id = ?
          AND m.status = 'played'
          AND EXISTS (SELECT 1 FROM player_passes pp WHERE pp.match_id = m.match_id)
        ORDER BY m.match_id ASC
        """,
        (target_season,),
    ).fetchall()
    spatial_match_ids: List[int] = [int(r["match_id"]) for r in spatial_match_rows]
    spatial_match_set: Set[int] = set(spatial_match_ids)

    shots_count = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    move_succ_count = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    move_fail_count = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    move_transitions = np.zeros((NUM_CELLS, NUM_CELLS), dtype=float)
    hist_shot_counts = np.zeros((GRID_COLS, GRID_ROWS), dtype=int)
    hist_shot_xg_sums = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)

    # 2. Load historical open-play non-own-goal shots + season spatial shots
    shot_rows = cursor.execute(
        """
        SELECT
            ps.shot_id,
            ps.match_id,
            m.season_id AS match_season_id,
            ps.coord_x,
            ps.coord_y,
            psx.calculated_xg
        FROM player_shots ps
        JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_match_stats pms
               ON ps.match_id = pms.match_id
              AND ps.player_id = pms.player_id
        WHERE m.status = 'played'
          AND ps.situation IN ('assisted', 'regular', 'fast-break')
          AND ps.coord_x IS NOT NULL
          AND ps.coord_y IS NOT NULL
          AND psx.calculated_xg IS NOT NULL
          AND COALESCE(
              (ps.is_home = 1 AND pms.team_id = m.away_team_id)
              OR (ps.is_home = 0 AND pms.team_id = m.home_team_id),
              0
          ) = 0
        """
    ).fetchall()

    for sr in shot_rows:
        x_al, y_al = align_shot_coords(sr["coord_x"], sr["coord_y"])
        cell = coord_to_cell(x_al, y_al)
        if cell is None:
            continue
        c_idx, r_idx = cell
        xg_val = float(sr["calculated_xg"])
        hist_shot_counts[c_idx, r_idx] += 1
        hist_shot_xg_sums[c_idx, r_idx] += xg_val
        if int(sr["match_season_id"]) == target_season and int(sr["match_id"]) in spatial_match_set:
            shots_count[c_idx, r_idx] += 1

    # 3. Load movement events (passes & deduplicated ball carries) for spatial matches
    pass_events: List[Tuple[int, int, int, int, Optional[int], Optional[int], bool]] = []
    carry_events: List[Tuple[int, int, int, int, int, int]] = []

    if spatial_match_ids:
        placeholders = ",".join("?" for _ in spatial_match_ids)
        raw_passes = cursor.execute(
            f"""
            SELECT match_id, player_id, x_start, y_start, x_end, y_end, is_successful
            FROM player_passes
            WHERE match_id IN ({placeholders})
              AND x_start IS NOT NULL
              AND y_start IS NOT NULL
            ORDER BY id ASC
            """,
            tuple(spatial_match_ids),
        ).fetchall()

        for pr in raw_passes:
            xs, ys = float(pr["x_start"]), float(pr["y_start"])
            if is_corner_g1(xs, ys):
                continue
            origin = coord_to_cell(xs, ys)
            if origin is None:
                continue
            c_start, r_start = origin
            is_succ = bool(pr["is_successful"])
            if is_succ and pr["x_end"] is not None and pr["y_end"] is not None:
                dest = coord_to_cell(float(pr["x_end"]), float(pr["y_end"]))
                if dest is None:
                    continue
                c_end, r_end = dest
                move_succ_count[c_start, r_start] += 1
                move_transitions[
                    cell_to_flat_idx(c_start, r_start),
                    cell_to_flat_idx(c_end, r_end),
                ] += 1.0
                pass_events.append(
                    (int(pr["match_id"]), int(pr["player_id"]), c_start, r_start, c_end, r_end, True)
                )
            elif not is_succ:
                move_fail_count[c_start, r_start] += 1
                pass_events.append(
                    (int(pr["match_id"]), int(pr["player_id"]), c_start, r_start, None, None, False)
                )

        raw_carries = cursor.execute(
            f"""
            SELECT DISTINCT match_id, player_id, x_start, y_start, x_end, y_end
            FROM player_ball_carries
            WHERE match_id IN ({placeholders})
              AND x_start IS NOT NULL
              AND y_start IS NOT NULL
              AND x_end IS NOT NULL
              AND y_end IS NOT NULL
            ORDER BY match_id ASC, player_id ASC
            """,
            tuple(spatial_match_ids),
        ).fetchall()

        for cr in raw_carries:
            xs, ys = float(cr["x_start"]), float(cr["y_start"])
            if is_corner_g1(xs, ys):
                continue
            origin = coord_to_cell(xs, ys)
            dest = coord_to_cell(float(cr["x_end"]), float(cr["y_end"]))
            if origin is None or dest is None:
                continue
            c_start, r_start = origin
            c_end, r_end = dest
            move_succ_count[c_start, r_start] += 1
            move_transitions[
                cell_to_flat_idx(c_start, r_start),
                cell_to_flat_idx(c_end, r_end),
            ] += 1.0
            carry_events.append(
                (int(cr["match_id"]), int(cr["player_id"]), c_start, r_start, c_end, r_end)
            )

    # 4. Build Q and r, solve (I - Q) xT = r, and store 96 cells in xt_grid_cells
    v_shot_grid = compute_shot_values_eb(hist_shot_counts, hist_shot_xg_sums, m=SHRINKAGE_M)
    total_actions_grid = shots_count + move_succ_count + move_fail_count

    Q = np.zeros((NUM_CELLS, NUM_CELLS), dtype=float)
    r_vec = np.zeros(NUM_CELLS, dtype=float)
    shot_prob_grid = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)

    for c in range(GRID_COLS):
        for r in range(GRID_ROWS):
            flat_z = cell_to_flat_idx(c, r)
            n_z = int(total_actions_grid[c, r])
            if n_z > 0:
                s_prob = float(shots_count[c, r]) / float(n_z)
                shot_prob_grid[c, r] = s_prob
                Q[flat_z, :] = move_transitions[flat_z, :] / float(n_z)
                r_vec[flat_z] = s_prob * float(v_shot_grid[c, r])

    xt_flat = solve_xt_system(Q, r_vec, tol=1e-8)
    xt_grid = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)
    cell_rows = []
    for c in range(GRID_COLS):
        x_min, x_max = (float(c) / GRID_COLS) * 100.0, (float(c + 1) / GRID_COLS) * 100.0
        for r in range(GRID_ROWS):
            y_min, y_max = (float(r) / GRID_ROWS) * 100.0, (float(r + 1) / GRID_ROWS) * 100.0
            xt_val = float(xt_flat[cell_to_flat_idx(c, r)])
            xt_grid[c, r] = xt_val
            cell_rows.append(
                (
                    target_season,
                    model_version,
                    c,
                    r,
                    x_min,
                    x_max,
                    y_min,
                    y_max,
                    int(shots_count[c, r]),
                    int(move_succ_count[c, r]),
                    int(move_fail_count[c, r]),
                    int(total_actions_grid[c, r]),
                    float(shot_prob_grid[c, r]),
                    float(v_shot_grid[c, r]),
                    xt_val,
                    calculated_at,
                )
            )

    cursor.executemany(
        """
        INSERT INTO xt_grid_cells (
            season_id, model_version, col_idx, row_idx,
            x_min, x_max, y_min, y_max,
            shots_count, move_succ_count, move_fail_count, total_actions,
            shot_prob, shot_value, xt_value, calculated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        cell_rows,
    )

    # 5. Aggregate player_match_xt across spatial matches for players with minutes_played > 0
    player_match_map: Dict[Tuple[int, int], Dict[str, Any]] = {}
    if spatial_match_ids:
        placeholders = ",".join("?" for _ in spatial_match_ids)
        pms_rows = cursor.execute(
            f"""
            SELECT
                pms.match_id,
                pms.player_id,
                MAX(pms.team_id) AS team_id,
                MAX(COALESCE(pms.minutes_played, 0)) AS minutes_played
            FROM player_match_stats pms
            WHERE pms.match_id IN ({placeholders})
              AND COALESCE(pms.minutes_played, 0) > 0
            GROUP BY pms.match_id, pms.player_id
            ORDER BY pms.match_id ASC, pms.player_id ASC
            """,
            tuple(spatial_match_ids),
        ).fetchall()

        for row in pms_rows:
            key = (int(row["match_id"]), int(row["player_id"]))
            player_match_map[key] = {
                "match_id": int(row["match_id"]),
                "player_id": int(row["player_id"]),
                "team_id": int(row["team_id"]),
                "season_id": target_season,
                "minutes_played": int(row["minutes_played"]),
                "xt_pass_pos": 0.0,
                "xt_pass_net": 0.0,
                "xt_pass_loss_origin": 0.0,
                "xt_carry_pos": 0.0,
                "xt_carry_net": 0.0,
                "prog_xt_passes": 0,
                "prog_xt_carries": 0,
            }

        for m_id, p_id, c_s, r_s, c_e, r_e, is_succ in pass_events:
            entry = player_match_map.get((m_id, p_id))
            if entry is None:
                continue
            xt_start = float(xt_grid[c_s, r_s])
            if is_succ and c_e is not None and r_e is not None:
                delta = float(xt_grid[c_e, r_e]) - xt_start
                entry["xt_pass_pos"] += max(0.0, delta)
                entry["xt_pass_net"] += delta
                if delta > 0.0:
                    entry["prog_xt_passes"] += 1
            else:
                entry["xt_pass_loss_origin"] += xt_start

        for m_id, p_id, c_s, r_s, c_e, r_e in carry_events:
            entry = player_match_map.get((m_id, p_id))
            if entry is None:
                continue
            delta = float(xt_grid[c_e, r_e]) - float(xt_grid[c_s, r_s])
            entry["xt_carry_pos"] += max(0.0, delta)
            entry["xt_carry_net"] += delta
            if delta > 0.0:
                entry["prog_xt_carries"] += 1

    pmx_records = []
    for key in sorted(player_match_map.keys()):
        item = player_match_map[key]
        pmx_records.append(
            (
                item["match_id"],
                item["player_id"],
                item["team_id"],
                item["season_id"],
                item["minutes_played"],
                item["xt_pass_pos"],
                item["xt_pass_net"],
                item["xt_pass_loss_origin"],
                item["xt_carry_pos"],
                item["xt_carry_net"],
                item["xt_pass_pos"] + item["xt_carry_pos"],
                item["xt_pass_net"] + item["xt_carry_net"],
                item["prog_xt_passes"],
                item["prog_xt_carries"],
                model_version,
                calculated_at,
            )
        )

    cursor.executemany(
        """
        INSERT INTO player_match_xt (
            match_id, player_id, team_id, season_id, minutes_played,
            xt_pass_pos, xt_pass_net, xt_pass_loss_origin,
            xt_carry_pos, xt_carry_net, xt_total_pos, xt_total_net,
            prog_xt_passes, prog_xt_carries, model_version, calculated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        pmx_records,
    )

    # 6. Aggregate player_season_xt
    season_count = aggregate_player_season_xt(
        conn, target_season, model_version=model_version, calculated_at=calculated_at
    )

    # 7. Update team_match_metrics for spatial matches in target_season
    if spatial_match_ids:
        placeholders = ",".join("?" for _ in spatial_match_ids)
        team_sums = cursor.execute(
            f"""
            SELECT
                match_id,
                team_id,
                COALESCE(SUM(xt_pass_pos), 0.0) AS xt_pass_pos,
                COALESCE(SUM(xt_carry_pos), 0.0) AS xt_carry_pos,
                COALESCE(SUM(xt_total_pos), 0.0) AS xt_total_pos,
                COALESCE(SUM(xt_total_net), 0.0) AS xt_total_net
            FROM player_match_xt
            WHERE match_id IN ({placeholders})
            GROUP BY match_id, team_id
            """,
            tuple(spatial_match_ids),
        ).fetchall()

        team_xt_lookup: Dict[Tuple[int, int], Tuple[float, float, float, float]] = {
            (int(tr["match_id"]), int(tr["team_id"])): (
                float(tr["xt_pass_pos"]),
                float(tr["xt_carry_pos"]),
                float(tr["xt_total_pos"]),
                float(tr["xt_total_net"]),
            )
            for tr in team_sums
        }

        tmm_rows = cursor.execute(
            f"""
            SELECT match_id, team_id, opponent_team_id
            FROM team_match_metrics
            WHERE season_id = ?
              AND match_id IN ({placeholders})
            """,
            tuple([target_season] + spatial_match_ids),
        ).fetchall()

        tmm_updates = []
        for tmm in tmm_rows:
            m_id, t_id, opp_id = int(tmm["match_id"]), int(tmm["team_id"]), int(tmm["opponent_team_id"])
            own_pass, own_carry, own_pos, own_net = team_xt_lookup.get(
                (m_id, t_id), (0.0, 0.0, 0.0, 0.0)
            )
            _, _, opp_pos, opp_net = team_xt_lookup.get(
                (m_id, opp_id), (0.0, 0.0, 0.0, 0.0)
            )
            tmm_updates.append(
                (own_pass, own_carry, own_pos, own_net, opp_pos, opp_net, m_id, t_id)
            )

        cursor.executemany(
            """
            UPDATE team_match_metrics
            SET xt_pass_pos = ?,
                xt_carry_pos = ?,
                xt_total_pos = ?,
                xt_total_net = ?,
                xt_against_pos = ?,
                xt_against_net = ?
            WHERE match_id = ? AND team_id = ?
            """,
            tmm_updates,
        )

    conn.commit()
    return {
        "season_id": target_season,
        "cells": len(cell_rows),
        "player_matches": len(pmx_records),
        "player_seasons": season_count,
    }


if __name__ == "__main__":
    import os
    from scraper.config import DB_PATH
    from scraper.db import get_connection, run_migrations
    from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    migrations_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "migrations")
    )
    db_conn = get_connection(DB_PATH)
    try:
        run_migrations(db_conn, migrations_dir)
        compute_and_store_xt(db_conn)
        compute_and_store_xt_percentiles(db_conn)
    finally:
        db_conn.close()

