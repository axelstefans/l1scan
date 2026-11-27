"""Read-only repository for the dedicated Goalkeeper Scouting Profile endpoint."""

import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.tournaments import (
    GOAL_MOUTH_ZONES,
    TOURNAMENT_MIN_MINUTES,
    build_empty_tournament_gk_profile,
    fetch_gk_xgot_stats,
    is_single_tournament,
)

MIN_QUALIFIED_GK_MINUTES = 450

# Pitch coordinate bounds (0-100 Opta/Sofascore scale, own goal at x = 0)
SIX_YARD_MAX_X, SIX_YARD_MIN_Y, SIX_YARD_MAX_Y = 5.5, 36.8, 63.2
EIGHTEEN_YARD_MAX_X, EIGHTEEN_YARD_MIN_Y, EIGHTEEN_YARD_MAX_Y = 16.5, 21.1, 78.9


class NotGoalkeeperError(ValueError):
    """Raised when the requested player exists but is not a goalkeeper."""


def _is_in_six_yard_box(x: float, y: float) -> bool:
    return x <= SIX_YARD_MAX_X and SIX_YARD_MIN_Y <= y <= SIX_YARD_MAX_Y


def _is_in_eighteen_yard_box(x: float, y: float) -> bool:
    return x <= EIGHTEEN_YARD_MAX_X and EIGHTEEN_YARD_MIN_Y <= y <= EIGHTEEN_YARD_MAX_Y


def _percentile_score(
    value: float,
    cohort_values: Sequence[float],
    inverted: bool = False,
) -> float:
    """Compute a 0..100 percentile rank against the qualified GK cohort."""
    n = len(cohort_values)
    if n == 0:
        return 50.0
    target = -value if inverted else value
    dist = [-v for v in cohort_values] if inverted else list(cohort_values)
    count_less = sum(1 for v in dist if v < target)
    count_eq = sum(1 for v in dist if v == target)
    if count_eq > 0:
        rank = (count_less + (count_eq + 1) / 2.0) / n * 100.0
    else:
        rank = (count_less / n) * 100.0
    return round(max(0.0, min(100.0, rank)), 1)


def _resolve_season_id(db: sqlite3.Connection, season_id: Optional[int]) -> Optional[int]:
    if season_id is not None:
        return season_id
    row = db.execute("SELECT MAX(season_id) AS max_season FROM matches").fetchone()
    return int(row["max_season"]) if row and row["max_season"] is not None else None


def _classify_goal_mouth_zone(
    location: Optional[str],
    gm_y: Optional[float],
    gm_z: Optional[float],
) -> Optional[str]:
    if location:
        norm = location.strip().lower()
        if norm in GOAL_MOUTH_ZONES:
            return norm
    if gm_y is not None and gm_z is not None:
        row = "high" if gm_z >= 19.8 else "low"
        if gm_y >= 51.8:
            col = "left"
        elif gm_y <= 48.1:
            col = "right"
        else:
            col = "centre"
        return f"{row}-{col}"
    return None


def _fetch_all_gks_season(
    db: sqlite3.Connection,
    season_id: int,
    tournament: str = "all",
) -> Dict[int, Dict[str, Any]]:
    """Load season or tournament aggregate stats + xT pass p90 for all goalkeepers."""
    if is_single_tournament(tournament):
        rows = db.execute(
            """
            SELECT p.player_id, p.name AS player_name,
                   COALESCE(pts.team_id, p.team_id) AS team_id, COALESCE(t.name, '') AS team_name,
                   pts.appearances, pts.started, pts.minutes_played, pts.saves, pts.clean_sheets,
                   pts.saved_shots_inside_box, pts.saved_shots_outside_box,
                   pts.goals_conceded_inside_box, pts.goals_conceded_outside_box,
                   pts.high_claims, pts.runs_out, pts.successful_runs_out, pts.punches,
                   pts.accurate_passes_percentage, pts.accurate_long_balls_percentage,
                   pts.error_lead_to_shot, pts.error_lead_to_goal, xt.xt_pass_pos_p90
            FROM player_tournament_stats pts
            JOIN players p ON p.player_id = pts.player_id
            LEFT JOIN teams t ON t.team_id = COALESCE(pts.team_id, p.team_id)
            LEFT JOIN player_tournament_xt xt
              ON xt.player_id = p.player_id AND xt.season_id = pts.season_id AND xt.tournament = pts.tournament
            WHERE p.position_group = 'Goalkeeper' AND pts.season_id = ? AND pts.tournament = ?
            """,
            (season_id, tournament),
        ).fetchall()
        return {int(r["player_id"]): dict(r) for r in rows}

    rows = db.execute(
        """
        SELECT p.player_id, p.name AS player_name,
               COALESCE(pss.team_id, p.team_id) AS team_id, COALESCE(t.name, '') AS team_name,
               COALESCE(pss.appearances, 0) AS appearances, COALESCE(pss.started, 0) AS started,
               COALESCE(pss.minutes_played, 0) AS minutes_played, COALESCE(pss.saves, 0) AS saves,
               COALESCE(pss.clean_sheets, 0) AS clean_sheets,
               COALESCE(pss.saved_shots_inside_box, 0) AS saved_shots_inside_box,
               COALESCE(pss.saved_shots_outside_box, 0) AS saved_shots_outside_box,
               COALESCE(pss.goals_conceded_inside_box, 0) AS goals_conceded_inside_box,
               COALESCE(pss.goals_conceded_outside_box, 0) AS goals_conceded_outside_box,
               COALESCE(pss.high_claims, 0) AS high_claims, COALESCE(pss.runs_out, 0) AS runs_out,
               COALESCE(pss.successful_runs_out, 0) AS successful_runs_out, COALESCE(pss.punches, 0) AS punches,
               COALESCE(pss.accurate_passes_percentage, 0.0) AS accurate_passes_percentage,
               COALESCE(pss.accurate_long_balls_percentage, 0.0) AS accurate_long_balls_percentage,
               COALESCE(pss.error_lead_to_shot, 0) AS error_lead_to_shot,
               COALESCE(pss.error_lead_to_goal, 0) AS error_lead_to_goal,
               COALESCE(xt.xt_pass_pos_p90, 0.0) AS xt_pass_pos_p90
        FROM player_season_stats pss
        JOIN players p ON p.player_id = pss.player_id
        LEFT JOIN teams t ON t.team_id = COALESCE(pss.team_id, p.team_id)
        LEFT JOIN player_season_xt xt ON xt.player_id = p.player_id AND xt.season_id = ?
        WHERE p.position_group = 'Goalkeeper'
        """,
        (season_id,),
    ).fetchall()
    return {int(r["player_id"]): dict(r) for r in rows}


def _fetch_shots_faced_by_gk(
    db: sqlite3.Connection,
    season_id: int,
    tournament: str = "all",
) -> Tuple[Dict[int, List[Dict[str, Any]]], Dict[int, float]]:
    """Deterministically attribute opponent shots (total pre-shot xG) and SOT to each primary GK."""
    single_t = is_single_tournament(tournament)
    t_clause = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    params: Tuple[Any, ...] = (season_id, season_id, tournament, season_id) if single_t else (season_id, season_id)
    rows = db.execute(
        f"""
        WITH primary_gk AS (
            SELECT
                pms.match_id,
                pms.team_id,
                pms.player_id AS gk_player_id,
                CASE WHEN pms.team_id = m.home_team_id THEN 1 ELSE 0 END AS gk_is_home,
                ROW_NUMBER() OVER (
                    PARTITION BY pms.match_id, pms.team_id
                    ORDER BY pms.minutes_played DESC, COALESCE(pms.was_substitute, 0) ASC, pms.player_id ASC
                ) AS rn
            FROM player_match_stats pms
            JOIN players p ON p.player_id = pms.player_id
            JOIN matches m ON m.match_id = pms.match_id
            WHERE p.position_group = 'Goalkeeper'
              AND pms.minutes_played > 0
              AND m.season_id = ?
              AND m.status = 'played'
              {t_clause}
        )
        SELECT
            pg.gk_player_id,
            ps.match_id,
            ps.coord_x,
            ps.coord_y,
            ps.goal_mouth_y,
            ps.goal_mouth_z,
            ps.goal_mouth_location,
            ps.shot_type,
            ps.situation,
            ps.body_part,
            COALESCE(psx.calculated_xg, 0.0) AS xg
        FROM primary_gk pg
        JOIN player_shots ps
          ON ps.match_id = pg.match_id
         AND ps.season_id = ?
         AND ps.is_home != pg.gk_is_home
        LEFT JOIN player_shots_xg psx ON psx.shot_id = ps.shot_id
        WHERE pg.rn = 1
        ORDER BY ps.match_id ASC, ps.shot_id ASC
        """,
        params,
    ).fetchall()

    sot_by_gk: Dict[int, List[Dict[str, Any]]] = {}
    total_xg_by_gk: Dict[int, float] = {}
    for r in rows:
        gk_id = int(r["gk_player_id"])
        total_xg_by_gk[gk_id] = total_xg_by_gk.get(gk_id, 0.0) + float(r["xg"] or 0.0)
        if str(r["shot_type"] or "").lower() in ("save", "goal"):
            sot_by_gk.setdefault(gk_id, []).append(dict(r))
    return sot_by_gk, total_xg_by_gk


def _fetch_defensive_actions_by_gk(
    db: sqlite3.Connection,
    season_id: int,
    tournament: str = "all",
) -> Tuple[Dict[int, int], Dict[int, List[Dict[str, Any]]]]:
    """Return outside-18yd counts for all GKs and raw events grouped by GK."""
    single_t = is_single_tournament(tournament)
    t_clause = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    params: Tuple[Any, ...] = (season_id, season_id, tournament) if single_t else (season_id,)
    rows = db.execute(
        f"""
        SELECT
            pda.player_id,
            pda.x,
            pda.y,
            pda.action_type
        FROM player_defensive_actions pda
        JOIN players p ON p.player_id = pda.player_id
        JOIN matches m ON m.match_id = pda.match_id
        WHERE p.position_group = 'Goalkeeper'
          AND m.season_id = ?
          AND pda.x IS NOT NULL
          AND pda.y IS NOT NULL
          {t_clause}
        """,
        params,
    ).fetchall()

    outside_counts: Dict[int, int] = {}
    events_by_gk: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        pid = int(r["player_id"])
        x = float(r["x"])
        y = float(r["y"])
        events_by_gk.setdefault(pid, []).append(
            {"x": x, "y": y, "action_type": r["action_type"]}
        )
        if not _is_in_eighteen_yard_box(x, y):
            outside_counts[pid] = outside_counts.get(pid, 0) + 1
    return outside_counts, events_by_gk


def _build_club_minutes(
    db: sqlite3.Connection,
    team_id: int,
    team_name: str,
    target_player_id: int,
    season_id: int,
    tournament: str = "all",
) -> Dict[str, Any]:
    single_t = is_single_tournament(tournament)
    t_clause = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if single_t
        else ""
    )
    params: Tuple[Any, ...] = (team_id, season_id, season_id, tournament) if single_t else (team_id, season_id)
    rows = db.execute(
        f"""
        SELECT
            pms.player_id,
            p.name AS player_name,
            SUM(pms.minutes_played) AS minutes_played,
            COUNT(*) AS appearances,
            SUM(CASE WHEN COALESCE(pms.was_substitute, 0) = 0 THEN 1 ELSE 0 END) AS starts
        FROM player_match_stats pms
        JOIN players p ON p.player_id = pms.player_id
        JOIN matches m ON m.match_id = pms.match_id
        WHERE pms.team_id = ?
          AND p.position_group = 'Goalkeeper'
          AND pms.minutes_played > 0
          AND m.season_id = ?
          AND m.status = 'played'
          {t_clause}
        GROUP BY pms.player_id, p.name
        ORDER BY minutes_played DESC, appearances DESC, pms.player_id ASC
        """,
        params,
    ).fetchall()

    total_mins = sum(int(r["minutes_played"] or 0) for r in rows)
    goalkeepers: List[Dict[str, Any]] = []
    for r in rows:
        mins = int(r["minutes_played"] or 0)
        share = round((mins / total_mins) * 100.0, 1) if total_mins > 0 else 0.0
        goalkeepers.append(
            {
                "player_id": int(r["player_id"]),
                "player_name": r["player_name"],
                "minutes_played": mins,
                "appearances": int(r["appearances"] or 0),
                "starts": int(r["starts"] or 0),
                "share_pct": share,
                "is_target": int(r["player_id"]) == target_player_id,
            }
        )

    return {
        "team_id": team_id,
        "team_name": team_name,
        "team_total_gk_minutes": total_mins,
        "goalkeepers": goalkeepers,
    }


def _build_shots_faced_section(
    raw_shots: List[Dict[str, Any]],
    total_xg_faced: float,
    xgot_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    zone_counts: Dict[str, Dict[str, int]] = {
        z: {"shots": 0, "saved": 0, "goals": 0} for z in GOAL_MOUTH_ZONES
    }
    shots_out: List[Dict[str, Any]] = []
    saved_total = 0
    goals_total = 0

    for s in raw_shots:
        is_goal = str(s["shot_type"]).lower() == "goal"
        xg_val = float(s["xg"] or 0.0)
        if is_goal:
            goals_total += 1
        else:
            saved_total += 1

        zone = _classify_goal_mouth_zone(
            s["goal_mouth_location"], s["goal_mouth_y"], s["goal_mouth_z"]
        )
        if zone in zone_counts:
            zone_counts[zone]["shots"] += 1
            if is_goal:
                zone_counts[zone]["goals"] += 1
            else:
                zone_counts[zone]["saved"] += 1

        shots_out.append(
            {
                "match_id": int(s["match_id"]),
                "coord_x": float(s["coord_x"]) if s["coord_x"] is not None else None,
                "coord_y": float(s["coord_y"]) if s["coord_y"] is not None else None,
                "goal_mouth_y": float(s["goal_mouth_y"]) if s["goal_mouth_y"] is not None else None,
                "goal_mouth_z": float(s["goal_mouth_z"]) if s["goal_mouth_z"] is not None else None,
                "goal_mouth_location": zone,
                "xg": round(xg_val, 3),
                "is_goal": is_goal,
                "situation": s["situation"],
                "body_part": s["body_part"],
            }
        )

    total_sot = saved_total + goals_total
    save_pct = round((saved_total / total_sot) * 100.0, 1) if total_sot > 0 else None
    xg_faced = round(total_xg_faced, 2)
    goals_vs_xg = round(xg_faced - goals_total, 2)

    zones_out = []
    for z in GOAL_MOUTH_ZONES:
        c = zone_counts[z]
        z_pct = round((c["saved"] / c["shots"]) * 100.0, 1) if c["shots"] > 0 else None
        zones_out.append(
            {
                "zone": z,
                "shots": c["shots"],
                "saved": c["saved"],
                "goals": c["goals"],
                "save_pct": z_pct,
            }
        )

    xgot_minutes = int(xgot_info.get("xgot_minutes") or 0) if xgot_info else 0
    xgot_raw = xgot_info.get("xgot_faced") if xgot_info else None
    gp_raw = xgot_info.get("goals_prevented") if xgot_info else None
    has_xgot = xgot_minutes > 0 and xgot_raw is not None and gp_raw is not None
    return {
        "summary": {
            "total_sot": total_sot,
            "saved": saved_total,
            "goals_conceded": goals_total,
            "save_pct": save_pct,
            "xg_faced": xg_faced,
            "goals_vs_xg": goals_vs_xg,
            "xgot_faced": round(float(xgot_raw), 2) if has_xgot else None,
            "goals_prevented": round(float(gp_raw), 2) if has_xgot else None,
            "xgot_faced_p90": round((float(xgot_raw) / xgot_minutes) * 90.0, 2) if has_xgot else None,
            "goals_prevented_p90": round((float(gp_raw) / xgot_minutes) * 90.0, 2) if has_xgot else None,
            "xgot_minutes": xgot_minutes,
        },
        "goal_mouth_zones": zones_out,
        "shots": shots_out,
    }


def _build_sweeper_section(
    raw_events: List[Dict[str, Any]],
    minutes_denom: float,
) -> Dict[str, Any]:
    total_raw = len(raw_events)
    filtered_events: List[Dict[str, Any]] = []
    in_box_control = 0
    outside_box_sweeper = 0
    clearances = 0
    tackles = 0
    recoveries_out_6yd = 0
    sum_x = 0.0

    for ev in raw_events:
        x = ev["x"]
        y = ev["y"]
        sum_x += x
        action_type = ev["action_type"]
        if _is_in_six_yard_box(x, y):
            continue
        is_outside_18 = not _is_in_eighteen_yard_box(x, y)
        if is_outside_18:
            outside_box_sweeper += 1
        else:
            in_box_control += 1

        if action_type == "clearance":
            clearances += 1
        elif action_type == "tackle":
            tackles += 1
        elif action_type == "ball-recovery":
            recoveries_out_6yd += 1

        filtered_events.append(
            {
                "x": round(x, 2),
                "y": round(y, 2),
                "action_type": action_type,
                "is_outside_box": is_outside_18,
            }
        )

    in_6yd = total_raw - len(filtered_events)
    avg_action_x = round(sum_x / total_raw, 2) if total_raw > 0 else 0.0
    avg_action_m = round(avg_action_x * 1.05, 1)
    sweeper_p90 = round((outside_box_sweeper / minutes_denom) * 90.0, 2)
    return {
        "summary": {
            "total_raw": total_raw,
            "total_filtered": len(filtered_events),
            "in_6yd": in_6yd,
            "in_box_control": in_box_control,
            "outside_box_sweeper": outside_box_sweeper,
            "avg_action_x": avg_action_x,
            "avg_action_m": avg_action_m,
            "sweeper_p90": sweeper_p90,
            "clearances": clearances,
            "tackles": tackles,
            "recoveries_out_6yd": recoveries_out_6yd,
        },
        "events": filtered_events,
    }


def _compute_gk_metrics(
    row: Dict[str, Any],
    outside_sweeper_count: int,
    shots_faced: List[Dict[str, Any]],
    total_xg_faced: float,
    xgot_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Optional[float]]:
    mins = max(float(row["minutes_played"] or 0), 90.0)
    apps = row["appearances"]
    saves = row["saves"]
    gc_in = row["goals_conceded_inside_box"]
    gc_out = row["goals_conceded_outside_box"]
    gc_total = (int(gc_in) + int(gc_out)) if (gc_in is not None and gc_out is not None) else None

    save_pct: Optional[float] = None
    if saves is not None and gc_total is not None:
        save_denom = int(saves) + gc_total
        save_pct = (int(saves) / save_denom) * 100.0 if save_denom > 0 else 0.0

    gc_p90 = (gc_total / mins) * 90.0 if gc_total is not None else None
    cs_pct = (
        (int(row["clean_sheets"]) / int(apps)) * 100.0
        if (row["clean_sheets"] is not None and apps is not None and int(apps) > 0)
        else (0.0 if row["clean_sheets"] is not None else None)
    )

    sot_goals = sum(1 for s in shots_faced if str(s["shot_type"]).lower() == "goal")
    goals_vs_xg_p90 = ((total_xg_faced - sot_goals) / mins) * 90.0

    xgot_mins = int(xgot_info.get("xgot_minutes") or 0) if xgot_info else 0
    xgot_faced_p90 = (
        (float(xgot_info["xgot_faced"]) / xgot_mins) * 90.0
        if (xgot_info and xgot_mins > 0 and xgot_info.get("xgot_faced") is not None)
        else None
    )
    goals_prevented_p90 = (
        (float(xgot_info["goals_prevented"]) / xgot_mins) * 90.0
        if (xgot_info and xgot_mins > 0 and xgot_info.get("goals_prevented") is not None)
        else None
    )

    return {
        "saves_p90": (int(saves) / mins) * 90.0 if saves is not None else None,
        "save_pct": save_pct,
        "goals_conceded_p90": gc_p90,
        "clean_sheets_pct": cs_pct,
        "high_claims_p90": (int(row["high_claims"]) / mins) * 90.0 if row["high_claims"] is not None else None,
        "punches_p90": (int(row["punches"]) / mins) * 90.0 if row["punches"] is not None else None,
        "runs_out_p90": (int(row["runs_out"]) / mins) * 90.0 if row["runs_out"] is not None else None,
        "long_balls_pct": float(row["accurate_long_balls_percentage"]) if row["accurate_long_balls_percentage"] is not None else None,
        "pass_accuracy_pct": float(row["accurate_passes_percentage"]) if row["accurate_passes_percentage"] is not None else None,
        "xt_pass_p90": float(row["xt_pass_pos_p90"]) if row["xt_pass_pos_p90"] is not None else None,
        "sweeper_actions_p90": (outside_sweeper_count / mins) * 90.0,
        "goals_vs_xg_p90": goals_vs_xg_p90,
        "xgot_faced_p90": xgot_faced_p90,
        "goals_prevented_p90": goals_prevented_p90,
    }


def _safe_pct_opt(
    val: Optional[float],
    cohort_values: Sequence[float],
    inverted: bool = False,
) -> Optional[float]:
    if val is None:
        return None
    return _percentile_score(val, cohort_values, inverted=inverted)


def _pillar_score(scores: Sequence[Optional[float]]) -> int:
    valid = [s for s in scores if s is not None]
    return int(round(sum(valid) / len(valid))) if valid else 0


def _opt_round(val: Optional[float], digits: int) -> Optional[float]:
    return round(val, digits) if val is not None else None


def _build_gk_cohort_list(
    sorted_ids: Sequence[int],
    all_gks: Dict[int, Dict[str, Any]],
    metrics_by_gk: Dict[int, Dict[str, Optional[float]]],
    target_player_id: int,
) -> List[Dict[str, Any]]:
    return [
        {
            "player_id": pid,
            "player_name": all_gks[pid]["player_name"],
            "team_name": all_gks[pid]["team_name"],
            "minutes_played": int(all_gks[pid]["minutes_played"] or 0),
            "is_target": pid == target_player_id,
            "saves_p90": _opt_round(metrics_by_gk[pid]["saves_p90"], 2),
            "save_pct": _opt_round(metrics_by_gk[pid]["save_pct"], 1),
            "goals_conceded_p90": _opt_round(metrics_by_gk[pid]["goals_conceded_p90"], 2),
            "clean_sheets_pct": _opt_round(metrics_by_gk[pid]["clean_sheets_pct"], 1),
            "high_claims_p90": _opt_round(metrics_by_gk[pid]["high_claims_p90"], 2),
            "punches_p90": _opt_round(metrics_by_gk[pid]["punches_p90"], 2),
            "runs_out_p90": _opt_round(metrics_by_gk[pid]["runs_out_p90"], 2),
            "long_balls_pct": _opt_round(metrics_by_gk[pid]["long_balls_pct"], 1),
            "pass_accuracy_pct": _opt_round(metrics_by_gk[pid]["pass_accuracy_pct"], 1),
            "xt_pass_p90": _opt_round(metrics_by_gk[pid]["xt_pass_p90"], 3),
            "sweeper_actions_p90": _opt_round(metrics_by_gk[pid]["sweeper_actions_p90"], 2),
            "goals_vs_xg_p90": _opt_round(metrics_by_gk[pid]["goals_vs_xg_p90"], 2),
            "xgot_faced_p90": _opt_round(metrics_by_gk[pid]["xgot_faced_p90"], 2),
            "goals_prevented_p90": _opt_round(metrics_by_gk[pid]["goals_prevented_p90"], 2),
        }
        for pid in sorted_ids
    ]


def get_goalkeeper_profile(
    db: sqlite3.Connection,
    player_id: int,
    season_id: Optional[int] = None,
    tournament: str = "all",
) -> Optional[Dict[str, Any]]:
    """Build the 7-section dedicated Goalkeeper Scouting Profile."""
    player = db.execute(
        """
        SELECT p.player_id, p.name, p.team_id, p.position_group, COALESCE(t.name, '') AS team_name
        FROM players p
        LEFT JOIN teams t ON t.team_id = p.team_id
        WHERE p.player_id = ?
        """,
        (player_id,),
    ).fetchone()
    if not player:
        return None
    if player["position_group"] != "Goalkeeper":
        raise NotGoalkeeperError("Player is not a goalkeeper")

    latest_season = _resolve_season_id(db, None)
    resolved_season = _resolve_season_id(db, season_id)
    if resolved_season is None:
        return None

    single_t = is_single_tournament(tournament)
    min_gk_minutes = TOURNAMENT_MIN_MINUTES.get(tournament, MIN_QUALIFIED_GK_MINUTES)

    all_gks = _fetch_all_gks_season(db, resolved_season, tournament=tournament)
    target_row = all_gks.get(player_id)

    shots_by_gk, total_xg_by_gk = _fetch_shots_faced_by_gk(db, resolved_season, tournament=tournament)
    outside_counts, def_events_by_gk = _fetch_defensive_actions_by_gk(db, resolved_season, tournament=tournament)
    xgot_by_gk = fetch_gk_xgot_stats(db, resolved_season, tournament=tournament)

    metrics_by_gk: Dict[int, Dict[str, Optional[float]]] = {
        pid: _compute_gk_metrics(
            row,
            outside_counts.get(pid, 0),
            shots_by_gk.get(pid, []),
            total_xg_by_gk.get(pid, 0.0),
            xgot_by_gk.get(pid),
        )
        for pid, row in all_gks.items()
    }

    qualified_ids = [
        pid for pid, row in all_gks.items() if int(row["minutes_played"] or 0) >= min_gk_minutes
    ]
    qualified_count = len(qualified_ids)

    if target_row is None:
        if not single_t:
            return None
        base_team_id = int(player["team_id"]) if player["team_id"] is not None else 0
        club_minutes = _build_club_minutes(
            db, base_team_id, player["team_name"], player_id, resolved_season, tournament=tournament
        )
        sorted_q = sorted(qualified_ids, key=lambda pid: (-int(all_gks[pid]["minutes_played"] or 0), pid))
        gk_cohort = _build_gk_cohort_list(sorted_q, all_gks, metrics_by_gk, -1)
        return build_empty_tournament_gk_profile(
            player_id=player_id,
            player_name=player["name"],
            team_id=player["team_id"],
            team_name=player["team_name"],
            season_id=resolved_season,
            qualified_count=qualified_count,
            club_minutes=club_minutes,
            gk_cohort=gk_cohort,
        )

    # If an older/non-active season was explicitly requested, ensure the GK actually played in it
    if season_id is not None and latest_season is not None and resolved_season != latest_season:
        has_match = db.execute(
            """
            SELECT 1
            FROM player_match_stats pms
            JOIN matches m ON m.match_id = pms.match_id
            WHERE pms.player_id = ? AND m.season_id = ? AND pms.minutes_played > 0
            LIMIT 1
            """,
            (player_id, resolved_season),
        ).fetchone()
        if not has_match:
            return None

    cohort_dists: Dict[str, List[float]] = {
        k: [metrics_by_gk[pid][k] for pid in qualified_ids if metrics_by_gk[pid][k] is not None]  # type: ignore[misc]
        for k in (
            "save_pct",
            "goals_conceded_p90",
            "clean_sheets_pct",
            "high_claims_p90",
            "punches_p90",
            "pass_accuracy_pct",
            "long_balls_pct",
            "xt_pass_p90",
            "runs_out_p90",
            "sweeper_actions_p90",
        )
    }

    tm = metrics_by_gk[player_id]

    p_save = _safe_pct_opt(tm["save_pct"], cohort_dists["save_pct"])
    p_gc = _safe_pct_opt(tm["goals_conceded_p90"], cohort_dists["goals_conceded_p90"], inverted=True)
    p_cs = _safe_pct_opt(tm["clean_sheets_pct"], cohort_dists["clean_sheets_pct"])

    p_hc = _safe_pct_opt(tm["high_claims_p90"], cohort_dists["high_claims_p90"])
    p_punches = _safe_pct_opt(tm["punches_p90"], cohort_dists["punches_p90"])

    p_pass = _safe_pct_opt(tm["pass_accuracy_pct"], cohort_dists["pass_accuracy_pct"])
    p_lb = _safe_pct_opt(tm["long_balls_pct"], cohort_dists["long_balls_pct"])
    p_xt = _safe_pct_opt(tm["xt_pass_p90"], cohort_dists["xt_pass_p90"])

    p_runs = _safe_pct_opt(tm["runs_out_p90"], cohort_dists["runs_out_p90"])
    p_sweep = _safe_pct_opt(tm["sweeper_actions_p90"], cohort_dists["sweeper_actions_p90"])

    pillars = {
        "shot_stopping": {
            "score": _pillar_score((p_save, p_gc, p_cs)),
            "save_pct": _opt_round(tm["save_pct"], 1),
            "goals_conceded_p90": _opt_round(tm["goals_conceded_p90"], 2),
            "clean_sheets_pct": _opt_round(tm["clean_sheets_pct"], 1),
        },
        "command_aerial": {
            "score": _pillar_score((p_hc, p_punches)),
            "high_claims_p90": _opt_round(tm["high_claims_p90"], 2),
            "punches_p90": _opt_round(tm["punches_p90"], 2),
        },
        "distribution": {
            "score": _pillar_score((p_pass, p_lb, p_xt)),
            "pass_accuracy_pct": _opt_round(tm["pass_accuracy_pct"], 1),
            "long_balls_pct": _opt_round(tm["long_balls_pct"], 1),
            "xt_pass_p90": _opt_round(tm["xt_pass_p90"], 3),
        },
        "sweeping": {
            "score": _pillar_score((p_runs, p_sweep)),
            "runs_out_p90": _opt_round(tm["runs_out_p90"], 2),
            "sweeper_actions_p90": _opt_round(tm["sweeper_actions_p90"], 2),
        },
    }

    sib = int(target_row["saved_shots_inside_box"]) if target_row["saved_shots_inside_box"] is not None else None
    sob = int(target_row["saved_shots_outside_box"]) if target_row["saved_shots_outside_box"] is not None else None
    gcib = int(target_row["goals_conceded_inside_box"]) if target_row["goals_conceded_inside_box"] is not None else None
    gcob = int(target_row["goals_conceded_outside_box"]) if target_row["goals_conceded_outside_box"] is not None else None
    box_breakdown = {
        "saves_inside_box": sib,
        "saves_outside_box": sob,
        "goals_conceded_inside_box": gcib,
        "goals_conceded_outside_box": gcob,
        "save_pct_inside_box": round((sib / (sib + gcib)) * 100.0, 1) if (sib is not None and gcib is not None and (sib + gcib) > 0) else None,
        "save_pct_outside_box": round((sob / (sob + gcob)) * 100.0, 1) if (sob is not None and gcob is not None and (sob + gcob) > 0) else None,
        "errors_lead_to_shot": int(target_row["error_lead_to_shot"]) if target_row["error_lead_to_shot"] is not None else None,
        "errors_lead_to_goal": int(target_row["error_lead_to_goal"]) if target_row["error_lead_to_goal"] is not None else None,
    }

    team_id = int(target_row["team_id"])
    team_name = target_row["team_name"]
    club_minutes = _build_club_minutes(
        db, team_id, team_name, player_id, resolved_season, tournament=tournament
    )
    shots_faced = _build_shots_faced_section(
        shots_by_gk.get(player_id, []),
        total_xg_by_gk.get(player_id, 0.0),
        xgot_by_gk.get(player_id),
    )

    runs_out = int(target_row["runs_out"]) if target_row["runs_out"] is not None else None
    succ_runs_out = int(target_row["successful_runs_out"]) if target_row["successful_runs_out"] is not None else None
    exits_aerial = {
        "runs_out": runs_out,
        "successful_runs_out": succ_runs_out,
        "runs_out_success_pct": round((succ_runs_out / runs_out) * 100.0, 1) if (runs_out is not None and succ_runs_out is not None and runs_out > 0) else None,
        "runs_out_p90": _opt_round(tm["runs_out_p90"], 2),
        "runs_out_pct": p_runs,
        "high_claims": int(target_row["high_claims"]) if target_row["high_claims"] is not None else None,
        "high_claims_p90": _opt_round(tm["high_claims_p90"], 2),
        "high_claims_pct": p_hc,
        "punches": int(target_row["punches"]) if target_row["punches"] is not None else None,
        "punches_p90": _opt_round(tm["punches_p90"], 2),
        "punches_pct": p_punches,
    }

    minutes_denom = max(float(target_row["minutes_played"] or 0), 90.0)
    sweeper_actions = _build_sweeper_section(def_events_by_gk.get(player_id, []), minutes_denom)

    cohort_ids = set(qualified_ids)
    cohort_ids.add(player_id)
    sorted_cohort_ids = sorted(
        cohort_ids,
        key=lambda pid: (-int(all_gks[pid]["minutes_played"] or 0), pid),
    )
    gk_cohort = _build_gk_cohort_list(sorted_cohort_ids, all_gks, metrics_by_gk, player_id)

    return {
        "meta": {
            "player_id": player_id,
            "player_name": target_row["player_name"],
            "team_id": team_id,
            "team_name": team_name,
            "season_id": resolved_season,
            "minutes_played": int(target_row["minutes_played"] or 0),
            "appearances": int(target_row["appearances"] or 0),
            "qualified_gk_count": qualified_count,
        },
        "pillars": pillars,
        "box_breakdown": box_breakdown,
        "club_minutes": club_minutes,
        "shots_faced": shots_faced,
        "exits_aerial": exits_aerial,
        "sweeper_actions": sweeper_actions,
        "gk_cohort": gk_cohort,
    }
