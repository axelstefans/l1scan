"""Shared tournament scoping helpers for `/scouting` endpoints (all | Apertura | Clausura)."""

from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any, Dict, List, Literal, Optional, Tuple

TournamentParam = Literal["all", "Apertura", "Clausura"]
HeatmapSource = Literal["sofascore_heatmap", "event_aggregate"]

HEATMAP_SOURCE_SOFASCORE: HeatmapSource = "sofascore_heatmap"
HEATMAP_SOURCE_EVENT_AGGREGATE: HeatmapSource = "event_aggregate"

TOURNAMENT_MIN_MINUTES: Dict[str, int] = {
    "all": 450,
    "Apertura": 225,
    "Clausura": 225,
}

GOAL_MOUTH_ZONES: Tuple[str, ...] = (
    "high-left",
    "high-centre",
    "high-right",
    "low-left",
    "low-centre",
    "low-right",
)


def is_single_tournament(tournament: Optional[str]) -> bool:
    return tournament in ("Apertura", "Clausura")


def resolve_heatmap_source(tournament: str) -> HeatmapSource:
    """Return provenance source identifier for player heatmap points."""
    return HEATMAP_SOURCE_EVENT_AGGREGATE if is_single_tournament(tournament) else HEATMAP_SOURCE_SOFASCORE


def resolve_min_minutes(tournament: str, explicit_min_minutes: Optional[int]) -> int:
    """Return explicit `min_minutes` when provided, else proportional tournament default."""
    if explicit_min_minutes is not None:
        return int(explicit_min_minutes)
    return TOURNAMENT_MIN_MINUTES.get(tournament, 450)


def resolve_latest_season_id(db: sqlite3.Connection) -> Optional[int]:
    row = db.execute("SELECT MAX(season_id) AS max_season FROM matches").fetchone()
    if row and row[0] is not None:
        return int(row[0])
    return None


def resolve_tournament_role_group(
    db: sqlite3.Connection,
    player_id: int,
    season_id: Optional[int],
    tournament: str,
    fallback_role: Optional[str],
) -> Optional[str]:
    """Return tournament-scoped role_group from player_tournament_role_groups when available."""
    if season_id is None:
        return None
    has_ptrg = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'player_tournament_role_groups'"
    ).fetchone()
    if not has_ptrg:
        return fallback_role
    r = db.execute(
        "SELECT role_group FROM player_tournament_role_groups "
        "WHERE player_id = ? AND season_id = ? AND tournament = ?",
        (player_id, season_id, tournament),
    ).fetchone()
    return r["role_group"] if r else None


def count_pos_group_cohort(
    db: sqlite3.Connection,
    pos_group: Optional[str],
    single_t: bool,
    season_id: Optional[int],
    tournament: str,
) -> Optional[int]:
    """Count qualified players in a position_group for season ('all') or single tournament."""
    if not pos_group:
        return None
    if single_t:
        if season_id is None:
            return None
        min_t = TOURNAMENT_MIN_MINUTES.get(tournament, 450)
        cnt_r = db.execute(
            "SELECT COUNT(*) FROM player_tournament_stats pts JOIN players p ON pts.player_id = p.player_id "
            "WHERE p.position_group = ? AND pts.season_id = ? AND pts.tournament = ? AND pts.minutes_played >= ?",
            (pos_group, season_id, tournament, min_t),
        ).fetchone()
    else:
        cnt_r = db.execute(
            "SELECT COUNT(*) FROM player_season_stats pss JOIN players p ON pss.player_id = p.player_id "
            "WHERE p.position_group = ? AND pss.minutes_played >= 450",
            (pos_group,),
        ).fetchone()
    return int(cnt_r[0]) if cnt_r else None


def build_gk_xgot_cte(tournament: str = "all") -> str:
    """Build deterministic SQL CTE assigning Flashscore `xgot_faced` & `goals_prevented` per GK.

    Rules:
      - Case 1 (1 GK with minutes_played > 0): assign 1:1 from period = 'ALL'.
        * Exclude spurious all-zeros Flashscore rows (xgot=0, gp=0, shots_total=0, saves=0)
          when official_gc > 0 from both numerator and `xgot_minutes`.
        * Recover valid 0-SOT clean sheets (xgot=0.0, gp IS NULL, official_gc=0) as 0.0 / 0.0.
        * Compute `effective_gp = xgot_faced - MAX(0, official_gc - own_goals_against)` to
          eliminate Flashscore's upstream +1.0 shift on own goals benefiting the GK's team
          while still excluding own goals conceded from the GK's post-shot evaluation.
      - Case 2 (2 GKs with exact 45 min each): assign '1T' to starter (was_substitute=0)
        and '2T' to sub (was_substitute=1) only when both halves have non-null xGOT & GP.
      - Case 3 (intra-half swap, missing Flashscore match, or unrecoverable NULL):
        exclude match from both numerator and `xgot_minutes` denominator so /90 is never diluted.

    Parameters expected by this CTE:
      - When tournament == 'all': `(season_id,)`
      - When tournament in ('Apertura', 'Clausura'): `(season_id, season_id, tournament)`
    """
    tourney_filter = (
        "AND m.match_id IN (SELECT DISTINCT match_id FROM team_match_metrics WHERE season_id = ? AND tournament = ?)"
        if is_single_tournament(tournament)
        else ""
    )
    return f"""
WITH gk_counts AS (
    SELECT
        pms.match_id,
        pms.team_id,
        CASE
            WHEN pms.team_id = m.home_team_id THEN COALESCE(m.away_score, 0)
            ELSE COALESCE(m.home_score, 0)
        END AS official_gc,
        COUNT(DISTINCT pms.player_id) AS gk_cnt,
        SUM(CASE WHEN COALESCE(pms.minutes_played, 0) = 45 THEN 1 ELSE 0 END) AS exact_45_cnt
    FROM player_match_stats pms
    JOIN players p ON p.player_id = pms.player_id
    JOIN matches m ON m.match_id = pms.match_id
    WHERE p.position_group = 'Goalkeeper'
      AND COALESCE(pms.minutes_played, 0) > 0
      AND m.season_id = ?
      AND m.status = 'played'
      {tourney_filter}
    GROUP BY pms.match_id, pms.team_id
),
own_goals_against AS (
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
    GROUP BY
        mgi.match_id,
        CASE
            WHEN mgi.team_id = m.home_team_id THEN m.away_team_id
            ELSE m.home_team_id
        END
),
valid_halves AS (
    SELECT match_id, team_id
    FROM flashscore_match_team_stats
    WHERE period IN ('1T', '2T')
      AND xgot_faced IS NOT NULL
      AND goals_prevented IS NOT NULL
    GROUP BY match_id, team_id
    HAVING COUNT(DISTINCT period) = 2
),
gk_ordered AS (
    SELECT
        pms.player_id,
        pms.match_id,
        pms.team_id,
        pms.minutes_played,
        gc.official_gc,
        gc.gk_cnt,
        gc.exact_45_cnt,
        vh.match_id AS has_valid_halves,
        ROW_NUMBER() OVER (
            PARTITION BY pms.match_id, pms.team_id
            ORDER BY COALESCE(pms.was_substitute, 0) ASC, pms.player_id ASC
        ) AS gk_ord
    FROM player_match_stats pms
    JOIN players p ON p.player_id = pms.player_id
    JOIN gk_counts gc ON gc.match_id = pms.match_id AND gc.team_id = pms.team_id
    LEFT JOIN valid_halves vh ON vh.match_id = pms.match_id AND vh.team_id = pms.team_id
    WHERE p.position_group = 'Goalkeeper'
      AND COALESCE(pms.minutes_played, 0) > 0
),
gk_assigned AS (
    SELECT
        player_id,
        match_id,
        team_id,
        minutes_played,
        official_gc,
        CASE
            WHEN gk_cnt = 1 THEN 'ALL'
            WHEN gk_cnt = 2 AND exact_45_cnt = 2 AND has_valid_halves IS NOT NULL AND gk_ord = 1 THEN '1T'
            WHEN gk_cnt = 2 AND exact_45_cnt = 2 AND has_valid_halves IS NOT NULL AND gk_ord = 2 THEN '2T'
            ELSE NULL
        END AS target_period
    FROM gk_ordered
),
gk_xgot_rows AS (
    SELECT
        ga.player_id,
        ga.match_id,
        ga.team_id,
        ga.target_period,
        ga.minutes_played,
        ga.official_gc,
        COALESCE(oga.og_against, 0) AS og_against,
        f.xgot_faced AS xgot_faced,
        CASE
            WHEN ga.target_period = 'ALL' THEN
                f.xgot_faced - MAX(0, ga.official_gc - COALESCE(oga.og_against, 0))
            ELSE f.goals_prevented
        END AS effective_gp
    FROM gk_assigned ga
    JOIN flashscore_match_team_stats f
      ON f.match_id = ga.match_id
     AND f.team_id = ga.team_id
     AND f.period = ga.target_period
    LEFT JOIN own_goals_against oga
      ON oga.match_id = ga.match_id
     AND oga.team_id = ga.team_id
    WHERE ga.target_period IS NOT NULL
      AND f.xgot_faced IS NOT NULL
      AND (
          f.goals_prevented IS NOT NULL
          OR (ga.target_period = 'ALL' AND f.xgot_faced = 0.0 AND ga.official_gc = 0)
      )
      AND NOT (
          ga.target_period = 'ALL'
          AND COALESCE(f.xgot_faced, 0.0) = 0.0
          AND COALESCE(f.goals_prevented, 0.0) = 0.0
          AND COALESCE(f.shots_total, 0) = 0
          AND COALESCE(f.saves, 0) = 0
          AND ga.official_gc > 0
      )
),
gk_xgot_agg AS (
    SELECT
        player_id,
        COUNT(*) AS xgot_matches,
        SUM(minutes_played) AS xgot_minutes,
        SUM(xgot_faced) AS xgot_faced,
        SUM(effective_gp) AS goals_prevented
    FROM gk_xgot_rows
    GROUP BY player_id
)
"""


def fetch_gk_xgot_stats(
    db: sqlite3.Connection,
    season_id: int,
    tournament: str = "all",
) -> Dict[int, Dict[str, Any]]:
    """Fetch per-GK Flashscore `xgot_faced`, `goals_prevented`, and `xgot_minutes`."""
    has_fs = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'flashscore_match_team_stats'"
    ).fetchone()
    if not has_fs:
        return {}

    cte = build_gk_xgot_cte(tournament)
    params: Tuple[Any, ...] = (
        (season_id, season_id, tournament) if is_single_tournament(tournament) else (season_id,)
    )
    rows = db.execute(
        f"{cte} SELECT player_id, xgot_matches, xgot_minutes, xgot_faced, goals_prevented FROM gk_xgot_agg",
        params,
    ).fetchall()
    return {
        int(r[0]): {
            "xgot_matches": int(r[1] or 0),
            "xgot_minutes": int(r[2] or 0),
            "xgot_faced": float(r[3]) if r[3] is not None else None,
            "goals_prevented": float(r[4]) if r[4] is not None else None,
        }
        for r in rows
    }


def build_empty_tournament_season_stats(
    player_id: int,
    cohort_role_group: Optional[str],
    cohort_size: Optional[int],
) -> Dict[str, Any]:
    """Clean PlayerSeasonStats payload for a player with 0 minutes in the requested tournament."""
    return {
        "player_id": player_id,
        "appearances": 0,
        "started": 0,
        "minutes_played": 0,
        "cohort_role_group": cohort_role_group,
        "cohort_size": cohort_size,
        "low_confidence_metrics": [],
    }


def _clamp_int_coord(val: float) -> int:
    return max(0, min(100, int(round(val))))


def synthesize_tournament_heatmap(
    db: sqlite3.Connection,
    player_id: int,
    season_id: Optional[int],
    tournament: str,
) -> List[Dict[str, Any]]:
    """Synthesize `[{x, y, count}, ...]` heatmap points for a player in a single tournament.

    Combines spatial actions in `[0, 100]` attacking-right coordinates:
      - `player_passes` (`x_start`, `y_start`)
      - `player_ball_carries` (`x_start`, `y_start`)
      - `player_defensive_actions` (`x`, `y`)
      - `player_dribbles` (`x`, `y`)
      - `player_shots` (`100 - coord_x`, `100 - coord_y`, aligned to attacking-right orientation)
    """
    resolved_season = season_id if season_id is not None else resolve_latest_season_id(db)
    if resolved_season is None:
        return []

    subq = (
        "SELECT DISTINCT match_id FROM team_match_metrics "
        "WHERE season_id = ? AND tournament = ?"
    )
    params = (player_id, resolved_season, tournament)

    counts: Counter[Tuple[int, int]] = Counter()

    def _accumulate(sql: str, invert_180: bool = False) -> None:
        for r in db.execute(sql, params).fetchall():
            x_raw, y_raw = r[0], r[1]
            if x_raw is None or y_raw is None:
                continue
            xf, yf = float(x_raw), float(y_raw)
            if invert_180:
                xf, yf = 100.0 - xf, 100.0 - yf
            counts[(_clamp_int_coord(xf), _clamp_int_coord(yf))] += 1

    _accumulate(
        f"SELECT x_start, y_start FROM player_passes "
        f"WHERE player_id = ? AND match_id IN ({subq}) "
        f"AND x_start IS NOT NULL AND y_start IS NOT NULL"
    )
    _accumulate(
        f"SELECT x_start, y_start FROM player_ball_carries "
        f"WHERE player_id = ? AND match_id IN ({subq}) "
        f"AND x_start IS NOT NULL AND y_start IS NOT NULL"
    )
    _accumulate(
        f"SELECT x, y FROM player_defensive_actions "
        f"WHERE player_id = ? AND match_id IN ({subq}) "
        f"AND x IS NOT NULL AND y IS NOT NULL"
    )
    _accumulate(
        f"SELECT x, y FROM player_dribbles "
        f"WHERE player_id = ? AND match_id IN ({subq}) "
        f"AND x IS NOT NULL AND y IS NOT NULL"
    )
    _accumulate(
        f"SELECT coord_x, coord_y FROM player_shots "
        f"WHERE player_id = ? AND match_id IN ({subq}) "
        f"AND coord_x IS NOT NULL AND coord_y IS NOT NULL",
        invert_180=True,
    )

    return [
        {"x": x, "y": y, "count": cnt, "source": HEATMAP_SOURCE_EVENT_AGGREGATE}
        for (x, y), cnt in sorted(counts.items())
    ]


def build_empty_tournament_gk_profile(
    player_id: int,
    player_name: str,
    team_id: Optional[int],
    team_name: str,
    season_id: int,
    qualified_count: int,
    club_minutes: Dict[str, Any],
    gk_cohort: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Clean 7-section Goalkeeper Profile payload when a GK played 0 minutes in the tournament."""
    return {
        "meta": {
            "player_id": player_id,
            "player_name": player_name,
            "team_id": team_id,
            "team_name": team_name,
            "season_id": season_id,
            "minutes_played": 0,
            "appearances": 0,
            "qualified_gk_count": qualified_count,
        },
        "pillars": {
            "shot_stopping": {
                "score": 0,
                "save_pct": None,
                "goals_conceded_p90": None,
                "clean_sheets_pct": None,
            },
            "command_aerial": {
                "score": 0,
                "high_claims_p90": None,
                "punches_p90": None,
            },
            "distribution": {
                "score": 0,
                "pass_accuracy_pct": None,
                "long_balls_pct": None,
                "xt_pass_p90": None,
            },
            "sweeping": {
                "score": 0,
                "runs_out_p90": None,
                "sweeper_actions_p90": None,
            },
        },
        "box_breakdown": {
            "saves_inside_box": None,
            "saves_outside_box": None,
            "goals_conceded_inside_box": None,
            "goals_conceded_outside_box": None,
            "save_pct_inside_box": None,
            "save_pct_outside_box": None,
            "errors_lead_to_shot": None,
            "errors_lead_to_goal": None,
        },
        "club_minutes": club_minutes,
        "shots_faced": {
            "summary": {
                "total_sot": 0,
                "saved": 0,
                "goals_conceded": 0,
                "save_pct": None,
                "xg_faced": 0.0,
                "goals_vs_xg": 0.0,
                "xgot_faced": None,
                "goals_prevented": None,
                "xgot_faced_p90": None,
                "goals_prevented_p90": None,
                "xgot_minutes": 0,
            },
            "goal_mouth_zones": [
                {"zone": z, "shots": 0, "saved": 0, "goals": 0, "save_pct": None}
                for z in GOAL_MOUTH_ZONES
            ],
            "shots": [],
        },
        "exits_aerial": {
            "runs_out": None,
            "successful_runs_out": None,
            "runs_out_success_pct": None,
            "runs_out_p90": None,
            "runs_out_pct": None,
            "high_claims": None,
            "high_claims_p90": None,
            "high_claims_pct": None,
            "punches": None,
            "punches_p90": None,
            "punches_pct": None,
        },
        "sweeper_actions": {
            "summary": {
                "total_raw": 0,
                "total_filtered": 0,
                "in_6yd": 0,
                "in_box_control": 0,
                "outside_box_sweeper": 0,
                "avg_action_x": 0.0,
                "avg_action_m": 0.0,
                "sweeper_p90": None,
                "clearances": 0,
                "tackles": 0,
                "recoveries_out_6yd": 0,
            },
            "events": [],
        },
        "gk_cohort": gk_cohort,
    }
