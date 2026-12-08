"""
Service layer for Flashscore match analytics and statistics queries.
"""

from typing import Any, Dict, Optional, List
import sqlite3
import logging

from scraper.flashscore_parser import ALL_STAT_COLUMNS
from api.repositories.team_repo import (
    ACTIVE_SEASON_ID,
    _build_context_clause,
    _build_flashscore_valid_row_clause,
    _build_tournament_expr,
    _table_has_columns,
)

logger = logging.getLogger(__name__)


def get_match_flashscore_stats(
    db_conn: sqlite3.Connection,
    match_id: int
) -> Optional[Dict[str, Any]]:
    """
    Queries matches joined with teams and flashscore_match_team_stats
    to structure match-level statistics segregated by period ('1T', '2T', 'ALL')
    and team ('home', 'away').

    Args:
        db_conn: SQLite database connection.
        match_id: Internal match identifier.

    Returns:
        Structured dictionary if found, None if no statistics exist for this match.
    """
    cursor = db_conn.cursor()

    # 1. Fetch match metadata & teams
    match_row = cursor.execute(
        """
        SELECT
            m.match_id,
            m.home_team_id,
            m.away_team_id,
            th.name AS home_name,
            th.short_name AS home_short_name,
            th.flashscore_id AS home_fs,
            ta.name AS away_name,
            ta.short_name AS away_short_name,
            ta.flashscore_id AS away_fs
        FROM matches m
        LEFT JOIN teams th ON m.home_team_id = th.team_id
        LEFT JOIN teams ta ON m.away_team_id = ta.team_id
        WHERE m.match_id = ?
        """,
        (match_id,)
    ).fetchone()

    # 2. Query flashscore_match_team_stats by match_id (excluding corrupt all-zeros / zero-coverage rows)
    valid_row_clause = _build_flashscore_valid_row_clause(db_conn, alias="t", match_alias="m")
    stats_rows = cursor.execute(
        f"""
        SELECT t.*
        FROM flashscore_match_team_stats t
        LEFT JOIN matches m ON t.match_id = m.match_id
        WHERE t.match_id = ?
          {valid_row_clause}
        """,
        (match_id,)
    ).fetchall()

    # Fallback: if no rows by match_id, check if match exists with a flashscore_event_id or flashscore_id column
    if not stats_rows and match_row:
        keys = match_row.keys() if hasattr(match_row, "keys") else []
        for col_name in ("flashscore_event_id", "flashscore_id"):
            if col_name in keys and match_row[col_name]:
                stats_rows = cursor.execute(
                    f"""
                    SELECT t.*
                    FROM flashscore_match_team_stats t
                    LEFT JOIN matches m ON t.match_id = m.match_id
                    WHERE t.flashscore_event_id = ?
                      {valid_row_clause}
                    """,
                    (match_row[col_name],)
                ).fetchall()
                if stats_rows:
                    break

    if not stats_rows:
        return None

    # Derive event_id from rows
    flashscore_event_id = stats_rows[0]["flashscore_event_id"] if stats_rows else None

    # Determine home and away identifiers
    if match_row:
        home_team_id = match_row["home_team_id"]
        away_team_id = match_row["away_team_id"]
        home_team = {
            "team_id": home_team_id,
            "name": match_row["home_name"],
            "flashscore_id": match_row["home_fs"],
        }
        away_team = {
            "team_id": away_team_id,
            "name": match_row["away_name"],
            "flashscore_id": match_row["away_fs"],
        }
    else:
        # Fallback if match row is missing from matches table: extract from rows and teams
        unique_tids = []
        for r in stats_rows:
            tid = r["team_id"]
            if tid and tid not in unique_tids:
                unique_tids.append(tid)

        home_team_id = unique_tids[0] if len(unique_tids) > 0 else None
        away_team_id = unique_tids[1] if len(unique_tids) > 1 else None

        def _lookup_team(t_id):
            if not t_id:
                return {"team_id": None, "name": None, "flashscore_id": None}
            t_row = cursor.execute("SELECT name, flashscore_id FROM teams WHERE team_id = ?", (t_id,)).fetchone()
            if t_row:
                return {"team_id": t_id, "name": t_row["name"], "flashscore_id": t_row["flashscore_id"]}
            return {"team_id": t_id, "name": None, "flashscore_id": None}

        home_team = _lookup_team(home_team_id)
        away_team = _lookup_team(away_team_id)

    # 3. Structure periods mapping
    periods: Dict[str, Dict[str, Optional[Dict[str, Any]]]] = {
        "1T": {"home": None, "away": None},
        "2T": {"home": None, "away": None},
        "ALL": {"home": None, "away": None},
    }

    for row in stats_rows:
        period_key = row["period"]
        if period_key not in periods:
            continue

        # Extract all 44 metrics
        metrics: Dict[str, Any] = {}
        for col in ALL_STAT_COLUMNS:
            metrics[col] = row[col]

        # Classify as home or away
        is_home = False
        if home_team["team_id"] is not None and row["team_id"] == home_team["team_id"]:
            is_home = True
        elif home_team["flashscore_id"] is not None and row["flashscore_team_id"] == home_team["flashscore_id"]:
            is_home = True

        if is_home:
            periods[period_key]["home"] = metrics
        else:
            periods[period_key]["away"] = metrics

    return {
        "match_id": match_id,
        "flashscore_event_id": flashscore_event_id,
        "home_team": home_team,
        "away_team": away_team,
        "periods": periods,
    }


def get_team_flashscore_summary(
    db_conn: sqlite3.Connection,
    team_id: int,
    tournament: Optional[str] = "all",
    venue: str = "all",
    context_filter: str = "all",
) -> Optional[Dict[str, Any]]:
    """
    Aggregates Flashscore statistics for a team across all synced matches,
    breaking down 1T vs 2T performance, territory metrics, and goalkeeper shot-stopping efficiency.
    Supports additive tournament, venue, and context_filter parameters with strict NULL preservation
    and paired xGOT/goals_conceded calculation for goals_prevented.
    """
    cursor = db_conn.cursor()

    # 1. Validate team existence in teams table
    team_row = cursor.execute(
        "SELECT team_id, name FROM teams WHERE team_id = ?",
        (team_id,)
    ).fetchone()

    if not team_row:
        return None

    team_name = team_row["name"]

    # Tournament filter clause (prefer team_match_metrics.tournament, fallback to match_date month)
    norm_tourn = tournament.strip().lower() if tournament else "all"
    tourn_clause = ""
    tourn_params: List[Any] = []
    if norm_tourn in ("apertura", "clausura"):
        target_tourn = "Apertura" if norm_tourn == "apertura" else "Clausura"
        tourn_expr = _build_tournament_expr(db_conn, match_alias="m")
        tourn_clause = f"AND {tourn_expr} = ?"
        tourn_params = [target_tourn]

    # Venue filter clause
    norm_venue = venue.strip().lower() if venue else "all"
    if norm_venue not in ("all", "home", "away"):
        norm_venue = "all"
    venue_clause = ""
    venue_params: List[Any] = []
    if norm_venue == "home":
        venue_clause = "AND m.home_team_id = ?"
        venue_params = [team_id]
    elif norm_venue == "away":
        venue_clause = "AND m.away_team_id = ?"
        venue_params = [team_id]

    # Context filter clause
    norm_cf = (context_filter or "all").strip().lower()
    if norm_cf not in ("all", "vs_elite", "vs_rest", "altitude", "sea_level"):
        norm_cf = "all"
    ctx_clause, ctx_params = _build_context_clause(norm_cf, team_id=team_id, table_alias="m")

    # Data-driven exclusion of corrupt all-zeros / zero-coverage Flashscore rows
    valid_row_clause = _build_flashscore_valid_row_clause(db_conn, alias="t", match_alias="m")

    # Own goals conceded per match/team (discount own goals from ALL goals_prevented, matching build_gk_xgot_cte)
    has_own_goal_incidents = _table_has_columns(
        db_conn, "match_goal_incidents", ("match_id", "team_id", "incident_type")
    )
    if has_own_goal_incidents:
        og_cte = """
    WITH own_goals_against AS (
        SELECT
            mgi.match_id,
            CASE
                WHEN mgi.team_id = m.home_team_id THEN m.away_team_id
                ELSE m.home_team_id
            END AS team_id,
            COUNT(*) AS og_against
        FROM match_goal_incidents mgi
        JOIN matches m ON m.match_id = mgi.match_id
        WHERE LOWER(COALESCE(mgi.incident_type, '')) = 'owngoal'
          AND m.status = 'played'
        GROUP BY
            mgi.match_id,
            CASE
                WHEN mgi.team_id = m.home_team_id THEN m.away_team_id
                ELSE m.home_team_id
            END
    )
        """
        og_join = """
    LEFT JOIN own_goals_against oga
        ON oga.match_id = t.match_id
       AND oga.team_id = t.team_id
        """
        effective_gc_expr = (
            "CASE WHEN t.period = 'ALL' "
            "THEN MAX(0, t.goals_conceded - COALESCE(oga.og_against, 0)) "
            "ELSE t.goals_conceded END"
        )
    else:
        og_cte = ""
        og_join = ""
        effective_gc_expr = "t.goals_conceded"

    # 2. Query aggregated metrics grouped by period, joining opponent's metrics
    agg_query = f"""
    {og_cte}
    SELECT
        t.period,
        COUNT(DISTINCT t.flashscore_event_id) AS match_count,
        AVG(t.xg) AS avg_xg,
        AVG(opp.xg) AS avg_xg_conceded,
        AVG(t.shots_total) AS avg_shots_total,
        AVG(t.shots_on_target) AS avg_shots_on_target,
        AVG(t.corner_kicks) AS avg_corner_kicks,
        AVG(t.xgot) AS avg_xgot,
        AVG(t.possession) AS avg_possession,
        AVG(t.passes_completed) AS avg_passes_completed,
        AVG(t.passes_final_third_completed) AS avg_passes_final_third_completed,
        AVG(t.touches_in_box) AS avg_touches_in_box,
        AVG(t.crosses_total) AS avg_crosses_total,
        AVG(t.crosses_completed) AS avg_crosses_completed,
        SUM(
            CASE WHEN t.crosses_total IS NOT NULL AND t.crosses_completed IS NOT NULL
            THEN t.crosses_total ELSE NULL END
        ) AS sum_crosses_total,
        SUM(
            CASE WHEN t.crosses_total IS NOT NULL AND t.crosses_completed IS NOT NULL
            THEN t.crosses_completed ELSE NULL END
        ) AS sum_crosses_completed,
        COUNT(t.headed_goals) AS headed_goals_nn,
        SUM(t.headed_goals) AS total_headed_goals,
        COUNT(t.big_chances) AS big_chances_nn,
        SUM(t.big_chances) AS total_big_chances,
        COUNT(t.big_chances_scored) AS big_chances_scored_nn,
        SUM(t.big_chances_scored) AS total_big_chances_scored,
        COUNT(t.big_chances_missed) AS big_chances_missed_nn,
        SUM(t.big_chances_missed) AS total_big_chances_missed,
        SUM(
            CASE WHEN COALESCE(t.xgot_faced, opp.xgot) IS NOT NULL AND t.goals_conceded IS NOT NULL
            THEN 1 ELSE 0 END
        ) AS gk_valid_matches,
        SUM(
            CASE WHEN COALESCE(t.xgot_faced, opp.xgot) IS NOT NULL AND t.goals_conceded IS NOT NULL
            THEN COALESCE(t.xgot_faced, opp.xgot) ELSE NULL END
        ) AS total_xgot_faced,
        SUM(
            CASE WHEN COALESCE(t.xgot_faced, opp.xgot) IS NOT NULL AND t.goals_conceded IS NOT NULL
            THEN t.goals_conceded ELSE NULL END
        ) AS total_goals_conceded,
        SUM(
            CASE WHEN COALESCE(t.xgot_faced, opp.xgot) IS NOT NULL AND t.goals_conceded IS NOT NULL
            THEN {effective_gc_expr} ELSE NULL END
        ) AS total_effective_goals_conceded
    FROM flashscore_match_team_stats t
    JOIN matches m ON t.match_id = m.match_id
    LEFT JOIN flashscore_match_team_stats opp
        ON t.flashscore_event_id = opp.flashscore_event_id
       AND t.period = opp.period
       AND t.flashscore_team_id != opp.flashscore_team_id
    {og_join}
    WHERE t.team_id = ?
      AND m.status = 'played'
      AND m.season_id = ?
      {valid_row_clause}
      {tourn_clause}
      {venue_clause}
      {ctx_clause}
    GROUP BY t.period
    """
    agg_params = [team_id, ACTIVE_SEASON_ID] + tourn_params + venue_params + ctx_params
    agg_rows = cursor.execute(agg_query, tuple(agg_params)).fetchall()
    rows_by_period = {r["period"]: r for r in agg_rows}

    # Matches analyzed: distinct matches with 'ALL' period (or max of periods)
    matches_analyzed = (
        rows_by_period["ALL"]["match_count"]
        if "ALL" in rows_by_period
        else (max((r["match_count"] for r in agg_rows), default=0))
    )

    empty_period = {
        "avg_xg": None,
        "avg_xg_conceded": None,
        "avg_shots_total": None,
        "avg_shots_on_target": None,
        "avg_corner_kicks": None,
        "avg_xgot": None,
        "avg_possession": None,
        "avg_passes_completed": None,
        "avg_passes_final_third_completed": None,
        "avg_touches_in_box": None,
        "xgot_faced": None,
        "goals_conceded": None,
        "goals_prevented": None,
        "avg_crosses_total": None,
        "avg_crosses_completed": None,
        "cross_accuracy_pct": None,
        "total_headed_goals": None,
        "total_big_chances": None,
        "total_big_chances_scored": None,
        "total_big_chances_missed": None,
        "big_chances_conversion_pct": None,
    }

    if matches_analyzed == 0:
        return {
            "team_id": team_id,
            "team_name": team_name,
            "tournament": tournament or "all",
            "venue": norm_venue,
            "context_filter": norm_cf,
            "matches_analyzed": 0,
            "periods": {
                "1T": dict(empty_period),
                "2T": dict(empty_period),
                "ALL": dict(empty_period),
            },
            "goalkeeper_efficiency": {
                "xgot_faced": None,
                "goals_conceded": None,
                "goals_prevented": None,
                "prevented_per_match": None,
                "gk_matches_analyzed": 0,
            },
        }

    def _opt_round(val: Any, ndigits: int) -> Optional[float]:
        return round(float(val), ndigits) if val is not None else None

    def _opt_int(val: Any, nn: Any) -> Optional[int]:
        if val is None or not nn:
            return None
        return int(val)

    def _format_period(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if not r:
            return None
        gk_valid = int(r["gk_valid_matches"] or 0)
        if gk_valid > 0 and r["total_xgot_faced"] is not None and r["total_goals_conceded"] is not None:
            total_xgot: Optional[float] = round(float(r["total_xgot_faced"]), 4)
            total_gc: Optional[int] = int(r["total_goals_conceded"])
            total_eff_gc = float(
                r["total_effective_goals_conceded"]
                if r["total_effective_goals_conceded"] is not None
                else total_gc
            )
            goals_prev: Optional[float] = round(total_xgot - total_eff_gc, 4)
        else:
            total_xgot = None
            total_gc = None
            goals_prev = None

        crosses_tot = _opt_round(r["avg_crosses_total"], 1)
        crosses_comp = _opt_round(r["avg_crosses_completed"], 1)
        sum_crosses_tot = r["sum_crosses_total"]
        sum_crosses_comp = r["sum_crosses_completed"]
        cross_acc = (
            round((float(sum_crosses_comp) * 100.0) / float(sum_crosses_tot), 1)
            if (sum_crosses_tot is not None and sum_crosses_comp is not None and float(sum_crosses_tot) > 0)
            else None
        )
        headed_g = _opt_int(r["total_headed_goals"], r["headed_goals_nn"])
        big_ch = _opt_int(r["total_big_chances"], r["big_chances_nn"])
        big_ch_sc = _opt_int(r["total_big_chances_scored"], r["big_chances_scored_nn"])
        big_ch_ms = _opt_int(r["total_big_chances_missed"], r["big_chances_missed_nn"])
        big_ch_conv = (
            round((big_ch_sc * 100.0) / big_ch, 1)
            if (big_ch is not None and big_ch_sc is not None and big_ch > 0)
            else None
        )
        return {
            "avg_xg": _opt_round(r["avg_xg"], 4),
            "avg_xg_conceded": _opt_round(r["avg_xg_conceded"], 4),
            "avg_shots_total": _opt_round(r["avg_shots_total"], 2),
            "avg_shots_on_target": _opt_round(r["avg_shots_on_target"], 2),
            "avg_corner_kicks": _opt_round(r["avg_corner_kicks"], 2),
            "avg_xgot": _opt_round(r["avg_xgot"], 4),
            "avg_possession": _opt_round(r["avg_possession"], 1),
            "avg_passes_completed": _opt_round(r["avg_passes_completed"], 1),
            "avg_passes_final_third_completed": _opt_round(r["avg_passes_final_third_completed"], 1),
            "avg_touches_in_box": _opt_round(r["avg_touches_in_box"], 1),
            "xgot_faced": total_xgot,
            "goals_conceded": total_gc,
            "goals_prevented": goals_prev,
            "avg_crosses_total": crosses_tot,
            "avg_crosses_completed": crosses_comp,
            "cross_accuracy_pct": cross_acc,
            "total_headed_goals": headed_g,
            "total_big_chances": big_ch,
            "total_big_chances_scored": big_ch_sc,
            "total_big_chances_missed": big_ch_ms,
            "big_chances_conversion_pct": big_ch_conv,
        }

    periods = {
        "1T": _format_period(rows_by_period.get("1T")),
        "2T": _format_period(rows_by_period.get("2T")),
        "ALL": _format_period(rows_by_period.get("ALL")),
    }

    all_row = rows_by_period.get("ALL")
    all_p = periods["ALL"] or {}
    gk_valid_all = int(all_row["gk_valid_matches"] or 0) if all_row else 0
    xgot_faced = all_p.get("xgot_faced")
    goals_conceded = all_p.get("goals_conceded")
    goals_prevented = all_p.get("goals_prevented")
    prevented_per_match = (
        round(goals_prevented / gk_valid_all, 4)
        if (goals_prevented is not None and gk_valid_all > 0)
        else None
    )

    goalkeeper_efficiency = {
        "xgot_faced": xgot_faced,
        "goals_conceded": goals_conceded,
        "goals_prevented": goals_prevented,
        "prevented_per_match": prevented_per_match,
        "gk_matches_analyzed": gk_valid_all,
    }

    return {
        "team_id": team_id,
        "team_name": team_name,
        "tournament": tournament or "all",
        "venue": norm_venue,
        "context_filter": norm_cf,
        "matches_analyzed": matches_analyzed,
        "periods": periods,
        "goalkeeper_efficiency": goalkeeper_efficiency,
    }
