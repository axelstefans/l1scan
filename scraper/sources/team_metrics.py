import logging
import sqlite3
from typing import Dict, List, Optional, Tuple
from scraper import config

logger = logging.getLogger(__name__)

# FIFA standard pitch & penalty box constants (aligned with api/repositories/team_repo.py)
PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
PENALTY_BOX_LENGTH_M = 16.5
PENALTY_BOX_HALF_WIDTH_M = 20.16  # 40.32m total width

XT_PRESERVED_COLUMNS: Tuple[str, ...] = (
    "xt_pass_pos",
    "xt_carry_pos",
    "xt_total_pos",
    "xt_total_net",
    "xt_against_pos",
    "xt_against_net",
)

def build_team_metrics_aggregation_sql(match_filter: str) -> str:
    """
    Constructs the complete 34-metric team analytics aggregation SQL
    for a given match filter clause (e.g. 'm.season_id = ?' or 'm.match_id = ?').
    """
    return f"""
    WITH match_sides AS (
        SELECT 
            m.match_id,
            m.season_id,
            CASE WHEN strftime('%m', m.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END as tournament,
            m.match_date,
            m.round,
            m.home_team_id as team_id,
            m.away_team_id as opponent_team_id,
            1 as is_home,
            m.home_score as goals_for,
            m.away_score as goals_against,
            CASE WHEN m.home_score > m.away_score THEN 'W' WHEN m.home_score = m.away_score THEN 'D' ELSE 'L' END as result,
            CASE WHEN m.home_score > m.away_score THEN 3 WHEN m.home_score = m.away_score THEN 1 ELSE 0 END as points
        FROM matches m
        WHERE {match_filter} AND m.status = 'played'
        UNION ALL
        SELECT 
            m.match_id,
            m.season_id,
            CASE WHEN strftime('%m', m.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END as tournament,
            m.match_date,
            m.round,
            m.away_team_id as team_id,
            m.home_team_id as opponent_team_id,
            0 as is_home,
            m.away_score as goals_for,
            m.home_score as goals_against,
            CASE WHEN m.away_score > m.home_score THEN 'W' WHEN m.away_score = m.home_score THEN 'D' ELSE 'L' END as result,
            CASE WHEN m.away_score > m.home_score THEN 3 WHEN m.away_score = m.home_score THEN 1 ELSE 0 END as points
        FROM matches m
        WHERE {match_filter} AND m.status = 'played'
    ),
    shots_agg AS (
        SELECT 
            ps.match_id,
            ps.is_home,
            count(*) as shots,
            sum(case when ps.shot_type IN ('goal', 'save') then 1 else 0 end) as shots_on_target,
            sum(case
                when ps.coord_x is not null and ps.coord_y is not null
                 and (ps.coord_x * 1.05) <= 16.5
                 and abs((ps.coord_y * 0.68) - 34.0) <= 20.16
                then 1 else 0
            end) as shots_inside_box,
            sum(case
                when ps.coord_x is not null and ps.coord_y is not null
                 and not ((ps.coord_x * 1.05) <= 16.5 and abs((ps.coord_y * 0.68) - 34.0) <= 20.16)
                then 1 else 0
            end) as shots_outside_box,
            round(sum(case
                when coalesce((ps.is_home = 1 and pms.team_id = m.away_team_id)
                           or (ps.is_home = 0 and pms.team_id = m.home_team_id), 0) = 0
                then coalesce(psx.calculated_xg, 0.0)
                else 0.0
            end), 4) as xg,
            round(sum(case
                when coalesce((ps.is_home = 1 and pms.team_id = m.away_team_id)
                           or (ps.is_home = 0 and pms.team_id = m.home_team_id), 0) = 0
                 and lower(coalesce(ps.situation, '')) != 'penalty'
                then coalesce(psx.calculated_xg, 0.0)
                else 0.0
            end), 4) as npxg,
            sum(coalesce(ps.distance_m, 0.0)) as shot_dist_sum,
            sum(case when ps.distance_m is not null then 1 else 0 end) as shot_dist_count
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        LEFT JOIN player_match_stats pms ON ps.match_id = pms.match_id AND ps.player_id = pms.player_id
        WHERE {match_filter} AND m.status = 'played'
        GROUP BY ps.match_id, ps.is_home
    ),
    passes_agg AS (
        SELECT 
            pp.match_id,
            pms.team_id,
            count(*) as passes_total,
            sum(case when pp.is_successful = 1 then 1 else 0 end) as passes_completed,
            sum(case when pp.x_end > pp.x_start then 1 else 0 end) as forward_passes,
            sum(case when pp.is_successful = 1 AND ((100.0 - pp.x_end)*(100.0 - pp.x_end) + (50.0 - pp.y_end)*(50.0 - pp.y_end)) <= 0.5625 * ((100.0 - pp.x_start)*(100.0 - pp.x_start) + (50.0 - pp.y_start)*(50.0 - pp.y_start)) then 1 else 0 end) as prog_passes,
            sum(case when pp.is_successful = 1 AND pp.x_end >= 66.7 then 1 else 0 end) as final_third_passes,
            sum(case
                when pp.is_successful = 1
                 and pp.x_start is not null and pp.y_start is not null
                 and pp.x_end is not null and pp.y_end is not null
                 and (pp.x_start < 83.5 or pp.y_start < 21.1 or pp.y_start > 78.9)
                 and pp.x_end >= 83.5
                 and pp.y_end BETWEEN 21.1 AND 78.9
                then 1 else 0
            end) as passes_into_box,
            sum(case when pp.is_successful = 1 AND (pp.y_start < 21.1 OR pp.y_start > 78.9) AND pp.x_start >= 60.0 AND pp.x_end >= 83.5 AND pp.y_end BETWEEN 21.1 AND 78.9 then 1 else 0 end) as crosses_completed,
            sum(case when pp.x_start <= 60.0 then 1 else 0 end) as passes_own_half
        FROM player_passes pp
        JOIN player_match_stats pms ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
        GROUP BY pp.match_id, pms.team_id
    ),
    carries_agg AS (
        SELECT 
            pbc.match_id,
            pms.team_id,
            sum(case when (pbc.x_end - pbc.x_start) >= 10.0 then 1 else 0 end) as prog_carries
        FROM player_ball_carries pbc
        JOIN player_match_stats pms ON pbc.match_id = pms.match_id AND pbc.player_id = pms.player_id
        GROUP BY pbc.match_id, pms.team_id
    ),
    dribbles_agg AS (
        SELECT 
            pd.match_id,
            pms.team_id,
            sum(case when pd.is_successful = 1 then 1 else 0 end) as succ_dribbles
        FROM player_dribbles pd
        JOIN player_match_stats pms ON pd.match_id = pms.match_id AND pd.player_id = pms.player_id
        GROUP BY pd.match_id, pms.team_id
    ),
    def_agg AS (
        SELECT 
            pda.match_id,
            pms.team_id,
            sum(case when pda.x >= 40.0 then 1 else 0 end) as def_actions_high,
            sum(case when pda.action_type = 'ball-recovery' AND pda.x >= 60.0 then 1 else 0 end) as high_recoveries,
            sum(case when pda.action_type = 'tackle' then 1 else 0 end) as tackles,
            sum(case when pda.action_type = 'interception' then 1 else 0 end) as interceptions,
            sum(case when pda.action_type = 'clearance' then 1 else 0 end) as clearances,
            sum(case when pda.action_type IN ('tackle', 'interception', 'clearance') then 1 else 0 end) as defensive_actions
        FROM player_defensive_actions pda
        JOIN player_match_stats pms ON pda.match_id = pms.match_id AND pda.player_id = pms.player_id
        GROUP BY pda.match_id, pms.team_id
    )
    INSERT INTO team_match_metrics (
        match_id, season_id, tournament, match_date, round, team_id, opponent_team_id,
        is_home, goals_for, goals_against, result, points,
        shots_for, shots_against, shots_on_target_for, shots_on_target_against,
        shots_inside_box_for, shots_inside_box_against, shots_outside_box_for, shots_outside_box_against,
        xg_for, xg_against, npxg_for, npxg_against, shot_dist_sum_for, shot_dist_count_for,
        passes_total, passes_completed, opp_passes_total, opp_passes_completed,
        forward_passes, progressive_passes, final_third_passes_for, final_third_passes_against,
        passes_into_box, crosses_completed, progressive_carries, successful_dribbles,
        opp_passes_own_half, defensive_actions_high, high_recoveries, tackles, interceptions, clearances, defensive_actions
    )
    SELECT 
        ms.match_id, ms.season_id, ms.tournament, ms.match_date, ms.round, ms.team_id, ms.opponent_team_id,
        ms.is_home, ms.goals_for, ms.goals_against, ms.result, ms.points,
        coalesce(s_for.shots, 0), coalesce(s_against.shots, 0),
        coalesce(s_for.shots_on_target, 0), coalesce(s_against.shots_on_target, 0),
        coalesce(s_for.shots_inside_box, 0), coalesce(s_against.shots_inside_box, 0),
        coalesce(s_for.shots_outside_box, 0), coalesce(s_against.shots_outside_box, 0),
        coalesce(s_for.xg, 0.0), coalesce(s_against.xg, 0.0),
        coalesce(s_for.npxg, 0.0), coalesce(s_against.npxg, 0.0),
        coalesce(s_for.shot_dist_sum, 0.0), coalesce(s_for.shot_dist_count, 0),
        coalesce(p_for.passes_total, 0), coalesce(p_for.passes_completed, 0),
        coalesce(p_against.passes_total, 0), coalesce(p_against.passes_completed, 0),
        coalesce(p_for.forward_passes, 0), coalesce(p_for.prog_passes, 0),
        coalesce(p_for.final_third_passes, 0), coalesce(p_against.final_third_passes, 0),
        coalesce(p_for.passes_into_box, 0), coalesce(p_for.crosses_completed, 0),
        coalesce(c_for.prog_carries, 0), coalesce(dr_for.succ_dribbles, 0),
        coalesce(p_against.passes_own_half, 0), coalesce(d_for.def_actions_high, 0),
        coalesce(d_for.high_recoveries, 0), coalesce(d_for.tackles, 0),
        coalesce(d_for.interceptions, 0), coalesce(d_for.clearances, 0),
        coalesce(d_for.defensive_actions, 0)
    FROM match_sides ms
    LEFT JOIN shots_agg s_for ON ms.match_id = s_for.match_id AND ms.is_home = s_for.is_home
    LEFT JOIN shots_agg s_against ON ms.match_id = s_against.match_id AND ms.is_home != s_against.is_home
    LEFT JOIN passes_agg p_for ON ms.match_id = p_for.match_id AND ms.team_id = p_for.team_id
    LEFT JOIN passes_agg p_against ON ms.match_id = p_against.match_id AND ms.opponent_team_id = p_against.team_id
    LEFT JOIN carries_agg c_for ON ms.match_id = c_for.match_id AND ms.team_id = c_for.team_id
    LEFT JOIN dribbles_agg dr_for ON ms.match_id = dr_for.match_id AND ms.team_id = dr_for.team_id
    LEFT JOIN def_agg d_for ON ms.match_id = d_for.match_id AND ms.team_id = d_for.team_id;
    """

def _existing_xt_columns(conn: sqlite3.Connection) -> List[str]:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(team_match_metrics)").fetchall()}
    return [col for col in XT_PRESERVED_COLUMNS if col in existing]


def _recompute_team_metrics_scope(
    conn: sqlite3.Connection,
    tmm_filter: str,
    match_filter: str,
    scope_param: int,
) -> int:
    """
    Atomically recomputes team_match_metrics rows matching the given scope while
    preserving all existing xt_* column values (including NULLs).
    """
    xt_cols = _existing_xt_columns(conn)
    query = build_team_metrics_aggregation_sql(match_filter)

    with conn:
        cursor = conn.cursor()
        xt_snapshot: Dict[Tuple[int, int], Tuple[Optional[float], ...]] = {}
        if xt_cols:
            cols_sql = ", ".join(xt_cols)
            snap_rows = cursor.execute(
                f"SELECT match_id, team_id, {cols_sql} FROM team_match_metrics WHERE {tmm_filter}",
                (scope_param,),
            ).fetchall()
            for r in snap_rows:
                xt_snapshot[(int(r[0]), int(r[1]))] = tuple(r[2:])

        cursor.execute(f"DELETE FROM team_match_metrics WHERE {tmm_filter}", (scope_param,))
        cursor.execute(query, (scope_param, scope_param, scope_param))

        if xt_cols and xt_snapshot:
            set_sql = ", ".join(f"{col} = ?" for col in xt_cols)
            restore_params = [
                (*vals, match_id, team_id)
                for (match_id, team_id), vals in xt_snapshot.items()
            ]
            cursor.executemany(
                f"UPDATE team_match_metrics SET {set_sql} WHERE match_id = ? AND team_id = ?",
                restore_params,
            )

        count = cursor.execute(
            f"SELECT COUNT(*) FROM team_match_metrics WHERE {tmm_filter}",
            (scope_param,),
        ).fetchone()[0]

    return int(count)


def recompute_all_team_metrics(conn: sqlite3.Connection, season_id: int = config.SEASON_ID) -> int:
    """
    Recomputes all team_match_metrics rows for the specified season while preserving
    existing xt_* columns. Returns total rows present.
    """
    logger.info(f"Recalculating team_match_metrics for entire season {season_id}...")
    count = _recompute_team_metrics_scope(conn, "season_id = ?", "m.season_id = ?", season_id)
    logger.info(f"Successfully recomputed team_match_metrics: {count} rows present for season {season_id}.")
    return count


def recompute_match_team_metrics(conn: sqlite3.Connection, match_id: int) -> int:
    """
    Incrementally recalculates team_match_metrics for a single fixture (2 rows: home and away)
    while preserving existing xt_* columns. Returns total rows present for this match.
    """
    logger.info(f"Incrementally calculating team_match_metrics for match {match_id}...")
    count = _recompute_team_metrics_scope(conn, "match_id = ?", "m.match_id = ?", match_id)
    logger.info(f"Match {match_id} team_match_metrics updated ({count} rows).")
    return count
