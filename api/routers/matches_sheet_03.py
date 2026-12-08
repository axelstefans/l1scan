"""
Data Hub builder and helper logic for Match Report Sheet 03
('Data Hub Estadístico' / Statistical Consensus & Deep Metrics).
"""

import sqlite3
from typing import Any, Dict, List, Optional, Tuple, Union
from fastapi import HTTPException, status
from api.repositories.team_repo import _build_flashscore_valid_row_clause, _table_has_columns
from .matches_sheet_03_stadiums import get_stadium_info


def _safe_float(val: Any, default: float = 0.0, round_digits: Optional[int] = None) -> float:
    try:
        if val is None:
            return default
        f = float(val)
        return round(f, round_digits) if round_digits is not None else f
    except (ValueError, TypeError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None:
            return default
        return int(round(float(val)))
    except (ValueError, TypeError):
        return default


def _safe_pct(num: float, den: float, round_digits: int = 1) -> float:
    return round((num * 100.0) / den, round_digits) if den and den > 0 else 0.0


def _opt_float(val: Any, round_digits: Optional[int] = None) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return round(f, round_digits) if round_digits is not None else f
    except (ValueError, TypeError):
        return None


def _opt_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(round(float(val)))
    except (ValueError, TypeError):
        return None


def _opt_pct(num: Optional[float], den: Optional[float], round_digits: int = 1) -> Optional[float]:
    if num is None or den is None or den <= 0:
        return None
    return round((float(num) * 100.0) / float(den), round_digits)


def _fmt_breakdown(
    comp: Optional[int],
    tot: Optional[int],
    allow_numerator_only: bool = False,
) -> Optional[str]:
    """Format 'completed/total' strictly without impossible 'X/0' or phantom '0/0' strings."""
    if comp is None:
        return None
    if tot is not None and (tot > 0 or comp == 0):
        return f"{comp}/{tot}"
    if allow_numerator_only:
        return str(comp)
    return None


def _fmt_pair(first: Optional[int], second: Optional[int]) -> Optional[str]:
    if first is None or second is None:
        return None
    return f"{first}/{second}"


def _is_gk_position(pos: Optional[str]) -> bool:
    p = (pos or "").strip().upper()
    return p == "GK" or p == "G" or "GK" in p


def _period_rank(period: Optional[str]) -> int:
    p = (period or "").strip().upper()
    if p in ("1T", "1ST"):
        return 1
    if p in ("2T", "2ND"):
        return 2
    return 3


def fmt_stat(val: Any, kind: str = "int") -> str:
    """Format statistical numbers strictly without losing fixed trailing decimals or signs."""
    if val is None:
        return "-"
    if kind == "float2":
        return f"{float(val):.2f}"
    if kind == "float1":
        return f"{float(val):.1f}"
    if kind == "pct":
        return f"{float(val):.1f}%"
    if kind == "dist":
        return f"{float(val):.1f} m"
    if kind == "prevented":
        f = float(val)
        return f"{f:+.2f}" if f != 0 else "+0.00"
    return str(val)


def format_player_name(name: str, max_len: int = 20) -> str:
    """Format player names, abbreviating to Initial + Surname if exceeding max_len."""
    name = (name or "N/A").strip()
    if len(name) <= max_len:
        return name
    parts = name.split()
    if len(parts) == 1:
        return name[:max_len]
    elif len(parts) == 2:
        abbr = f"{parts[0][0]}. {parts[1]}"
    elif len(parts) == 3:
        abbr = f"{parts[0][0]}.{parts[1][0]}. {parts[2]}"
    else:
        abbr = f"{''.join(p[0] + '.' for p in parts[:-1])} {parts[-1]}"
    if len(abbr) > max_len:
        abbr = f"{parts[0][0]}. {parts[-1]}"
    return abbr[:max_len]


def _row(key: str, label: str, home_val: Any, away_val: Any, source: str, unit: Optional[str] = None, higher_is_better: bool = True) -> Dict[str, Any]:
    return {"key": key, "label": label, "home_val": home_val, "away_val": away_val, "source": source, "unit": unit, "higher_is_better": higher_is_better}


def _symmetric_pair(
    primary_h: Optional[Any],
    primary_a: Optional[Any],
    primary_src: str,
    fallback_h: Optional[Any],
    fallback_a: Optional[Any],
    fallback_src: str,
) -> Tuple[Optional[Any], Optional[Any], str]:
    """Match-level symmetric provider selection: never mix providers between home and away on the same row."""
    if primary_h is not None and primary_a is not None:
        return primary_h, primary_a, primary_src
    if fallback_h is not None and fallback_a is not None:
        return fallback_h, fallback_a, fallback_src
    return None, None, primary_src


def _resolve_sheet03_tournament(
    tmm_h: Dict[str, Any],
    tmm_a: Dict[str, Any],
    match_date: Optional[str],
) -> str:
    t_val = tmm_h.get("tournament") or tmm_a.get("tournament")
    if t_val:
        return str(t_val)
    if match_date and len(str(match_date)) >= 7:
        month_str = str(match_date)[5:7]
        if month_str.isdigit():
            return "Clausura" if int(month_str) >= 6 else "Apertura"
    return "Liga 1 Te Apuesto"


def _get_team_player_performances(cursor: sqlite3.Cursor, match_id: int, team_id: int, is_home: bool, opponent_score: int) -> List[Dict[str, Any]]:
    try:
        pms_rows = cursor.execute(
            """
            SELECT pms.player_id, p.shirt_number, p.name, pms.position, pms.was_substitute, pms.minutes_played,
                   pms.replaced_player_id, pms.sofascore_rating, pms.goals, pms.assists, pms.expected_goals,
                   pms.total_shots, pms.shots_on_target, pms.key_passes, pms.accurate_passes, pms.accurate_passes_pct,
                   pms.tackles, pms.interceptions, pms.clearances, pms.saves,
                   pms.fouls AS fouls, pms.was_fouled AS was_fouled
            FROM player_match_stats pms
            JOIN players p ON pms.player_id = p.player_id
            WHERE pms.match_id = ? AND pms.team_id = ? AND pms.minutes_played IS NOT NULL AND pms.minutes_played > 0
            ORDER BY pms.was_substitute ASC, pms.minutes_played DESC, pms.id ASC
            """,
            (match_id, team_id),
        ).fetchall()
    except sqlite3.OperationalError:
        pms_rows = cursor.execute(
            """
            SELECT pms.player_id, p.shirt_number, p.name, pms.position, pms.was_substitute, pms.minutes_played,
                   pms.replaced_player_id, pms.sofascore_rating, pms.goals, pms.assists, pms.expected_goals,
                   pms.total_shots, pms.shots_on_target, pms.key_passes, pms.accurate_passes, pms.accurate_passes_pct,
                   pms.tackles, pms.interceptions, pms.clearances, pms.saves,
                   NULL AS fouls, NULL AS was_fouled
            FROM player_match_stats pms
            JOIN players p ON pms.player_id = p.player_id
            WHERE pms.match_id = ? AND pms.team_id = ? AND pms.minutes_played IS NOT NULL AND pms.minutes_played > 0
            ORDER BY pms.was_substitute ASC, pms.minutes_played DESC, pms.id ASC
            """,
            (match_id, team_id),
        ).fetchall()

    raw_players = [dict(r) for r in pms_rows]
    starters_map = {p["player_id"]: p for p in raw_players if not bool(p["was_substitute"])}
    replaced_ids = {p["replaced_player_id"] for p in raw_players if p.get("replaced_player_id")}
    missing_ids = [rid for rid in replaced_ids if rid not in starters_map]
    replaced_names: Dict[int, str] = {}
    for r_id in missing_ids:
        r_row = cursor.execute("SELECT name FROM players WHERE player_id = ?", (r_id,)).fetchone()
        if r_row:
            replaced_names[r_id] = r_row["name"]

    p_counts = cursor.execute("SELECT player_id, COUNT(*) as tot, SUM(is_successful) as comp FROM player_passes WHERE match_id = ? GROUP BY player_id", (match_id,)).fetchall()
    passes_map = {r["player_id"]: (r["tot"], r["comp"]) for r in p_counts}

    rec_counts = cursor.execute("SELECT player_id, COUNT(*) as cnt FROM player_defensive_actions WHERE match_id = ? AND action_type = 'ball-recovery' GROUP BY player_id", (match_id,)).fetchall()
    recovery_map = {r["player_id"]: r["cnt"] for r in rec_counts}

    xg_counts = cursor.execute(
        """
        SELECT ps.player_id, SUM(psx.calculated_xg) AS xg_sum
        FROM player_shots ps
        JOIN player_shots_xg psx ON ps.shot_id = psx.shot_id
        JOIN matches m ON ps.match_id = m.match_id
        WHERE ps.match_id = ?
          AND ((ps.is_home = 1 AND m.home_team_id = ?) OR (ps.is_home = 0 AND m.away_team_id = ?))
        GROUP BY ps.player_id
        """,
        (match_id, team_id, team_id),
    ).fetchall()
    xg_map = {r["player_id"]: r["xg_sum"] for r in xg_counts}

    opp_is_home = 0 if is_home else 1
    s_row = cursor.execute("SELECT COUNT(*) as cnt FROM player_shots WHERE match_id = ? AND is_home = ? AND shot_type = 'save'", (match_id, opp_is_home)).fetchone()
    team_saves = int(s_row["cnt"]) if s_row else 0

    # Read exact substitution minutes from match_substitution_incidents when available
    sub_in_map: Dict[int, Dict[str, Any]] = {}
    sub_out_map: Dict[int, Dict[str, Any]] = {}
    try:
        sub_inc_rows = cursor.execute(
            """
            SELECT player_in_id, player_in_name, player_out_id, player_out_name, minute, extra_minute
            FROM match_substitution_incidents
            WHERE match_id = ? AND team_id = ?
            ORDER BY minute ASC, extra_minute ASC, id ASC
            """,
            (match_id, team_id),
        ).fetchall()
        for sr in sub_inc_rows:
            s_dict = dict(sr)
            sub_in_map[int(sr["player_in_id"])] = s_dict
            sub_out_map[int(sr["player_out_id"])] = s_dict
    except sqlite3.OperationalError:
        pass

    team_gks = [p for p in raw_players if _is_gk_position(p.get("position"))]
    opp_goals: List[Tuple[int, int]] = []
    if len(team_gks) > 1:
        try:
            g_rows = cursor.execute(
                """
                SELECT minute, period
                FROM match_goal_incidents
                WHERE match_id = ? AND team_id != ?
                """,
                (match_id, team_id),
            ).fetchall()
            opp_goals = [(_period_rank(g["period"]), int(g["minute"])) for g in g_rows]
        except sqlite3.OperationalError:
            opp_goals = []

    def _sub_event_key(sub_rec: Dict[str, Any]) -> Tuple[int, int, bool]:
        m_val = int(sub_rec["minute"])
        ex_val = int(sub_rec.get("extra_minute") or 0)
        is_ht = (m_val == 46 and ex_val == 0)
        p_rank = 1 if m_val <= 45 else 2
        return p_rank, m_val + ex_val, is_ht

    def _compute_gk_goals_conceded(gk_pid: int, gk_was_sub: bool) -> Optional[int]:
        if len(team_gks) <= 1:
            return opponent_score
        if len(opp_goals) != opponent_score:
            return None
        in_rec = sub_in_map.get(gk_pid)
        out_rec = sub_out_map.get(gk_pid)
        if gk_was_sub and in_rec is None:
            return None
        if (not gk_was_sub) and out_rec is None:
            return None

        in_key = _sub_event_key(in_rec) if in_rec is not None else None
        out_key = _sub_event_key(out_rec) if out_rec is not None else None
        conceded = 0
        for g_rank, g_min in opp_goals:
            after_in = True
            if in_key is not None:
                in_rank, in_eff, in_ht = in_key
                after_in = (g_rank >= 2) if in_ht else ((g_rank, g_min) > (in_rank, in_eff))
            before_out = True
            if out_key is not None:
                out_rank, out_eff, out_ht = out_key
                before_out = (g_rank <= 1) if out_ht else ((g_rank, g_min) <= (out_rank, out_eff))
            if after_in and before_out:
                conceded += 1
        return conceded

    result = []
    for p in raw_players:
        pid, mins, was_sub = p["player_id"], int(p["minutes_played"]), bool(p["was_substitute"])
        subbed_in_min: Optional[int] = None
        subbed_in_extra: Optional[int] = None
        rep_name: Optional[str] = None
        if was_sub:
            sub_rec = sub_in_map.get(pid)
            rep_id = p.get("replaced_player_id")
            if sub_rec is not None:
                subbed_in_min = int(sub_rec["minute"])
                ex_m = int(sub_rec.get("extra_minute") or 0)
                subbed_in_extra = ex_m if ex_m > 0 else None
                rep_name = sub_rec.get("player_out_name")
                if not rep_name and sub_rec.get("player_out_id") in starters_map:
                    rep_name = starters_map[int(sub_rec["player_out_id"])]["name"]
            elif rep_id and rep_id in starters_map:
                rep_name = starters_map[rep_id]["name"]
                subbed_in_min = int(starters_map[rep_id]["minutes_played"])
            elif rep_id and rep_id in replaced_names:
                rep_name = replaced_names[rep_id]

        acc_pct, passes_comp, passes_tot = p.get("accurate_passes_pct"), p.get("accurate_passes") or 0, 0
        if pid in passes_map:
            p_tot, p_comp = passes_map[pid]
            passes_tot = p_tot
            if passes_comp == 0 and p_comp is not None:
                passes_comp = p_comp
        elif acc_pct is not None and acc_pct > 0 and passes_comp > 0:
            passes_tot = round((passes_comp * 100.0) / acc_pct)
        if passes_tot > 0 and acc_pct is None:
            acc_pct = round((passes_comp * 100.0) / passes_tot, 1)
        if passes_comp == 0 and acc_pct is not None and acc_pct > 0 and passes_tot > 0:
            passes_comp = round(passes_tot * (acc_pct / 100.0))

        pos = p.get("position") or "SUB"
        is_gk = _is_gk_position(pos)
        if p.get("saves") is not None:
            saves_cnt: Optional[int] = int(p["saves"])
        elif is_gk and not was_sub and len(team_gks) == 1:
            saves_cnt = team_saves
        else:
            saves_cnt = None
        goals_conceded: Optional[int] = _compute_gk_goals_conceded(pid, was_sub) if is_gk else 0
        xg_val = p.get("expected_goals") if p.get("expected_goals") is not None else xg_map.get(pid, 0.0)

        result.append({
            "player_id": pid, "jersey_number": p.get("shirt_number"), "name": p["name"], "position": pos,
            "was_substitute": was_sub, "minutes_played": mins, "subbed_in_minute": subbed_in_min,
            "subbed_in_extra_minute": subbed_in_extra,
            "replaced_player_name": rep_name,
            "sofascore_rating": _safe_float(p.get("sofascore_rating"), None, 1) if p.get("sofascore_rating") is not None else None,
            "goals": int(p.get("goals") or 0), "assists": int(p.get("assists") or 0),
            "calculated_xg": round(float(xg_val or 0.0), 2),
            "total_shots": int(p["total_shots"]) if p.get("total_shots") is not None else None,
            "shots_on_target": int(p["shots_on_target"]) if p.get("shots_on_target") is not None else None,
            "key_passes": int(p.get("key_passes") or 0),
            "passes_completed": int(passes_comp), "passes_total": int(passes_tot),
            "accurate_passes_pct": acc_pct, "tackles": int(p.get("tackles") or 0),
            "interceptions": int(p.get("interceptions") or 0), "recoveries": int(recovery_map.get(pid, 0)),
            "clearances": int(p.get("clearances") or 0), "saves": saves_cnt,
            "goals_conceded": goals_conceded,
            "fouls": int(p["fouls"]) if p.get("fouls") is not None else None,
            "was_fouled": int(p["was_fouled"]) if p.get("was_fouled") is not None else None,
        })
    return result


def _format_player_section_for_clipboard(
    players: List[Dict[str, Any]],
    team_name: str,
    role_label: str,
    is_last: bool = False,
) -> str:
    sep_72 = "=" * 72
    header = f"{'DOR':>3}  {'JUGADOR':<20}  {'POS':<3}  {'MIN':>4}  {'RAT':>4}  {'G':>2}  {'A':>2}  {'xG':>5}  {'TIROS':>5}  {'PASES(%)':>9}  {'REC/ENT':>7}"

    lines = [
        sep_72,
        f"RENDIMIENTO INDIVIDUAL: {team_name.upper()} ({role_label})",
        sep_72,
        "TITULARES",
        header,
    ]

    starters = [p for p in players if not p["was_substitute"]]
    subs = [p for p in players if p["was_substitute"]]

    def _format_row(p: Dict[str, Any]) -> str:
        dor = str(p["jersey_number"]) if p.get("jersey_number") is not None else "-"
        name = format_player_name(p.get("name") or "N/A", max_len=20)
        pos = (p.get("position") or "N/A").strip()
        mins = f"{p['minutes_played']}'"
        rat = f"{p['sofascore_rating']:.1f}" if p.get("sofascore_rating") is not None else "-"
        g = str(p["goals"])
        a = str(p["assists"])
        xg = f"{p['calculated_xg']:.2f}"
        tot = p.get("total_shots")
        sot = p.get("shots_on_target")
        if tot is None and sot is None:
            sh = "-"
        elif tot == 0:
            sh = "0"
        elif tot is not None and tot > 0:
            if sot is not None:
                sh = f"{tot}({sot})"
            else:
                sh = f"{tot}(-)"
        else:
            sh = str(tot) if tot is not None else "-"

        p_comp = p.get("passes_completed") or 0
        p_tot = p.get("passes_total") or 0
        pct = p.get("accurate_passes_pct")

        pct_val = None
        if pct is not None:
            try:
                pct_val = int(round(float(pct)))
            except (ValueError, TypeError):
                pct_val = None

        if p_tot > 0 and p_comp > 0:
            pct_display = pct_val if pct_val is not None else int(round(p_comp * 100.0 / p_tot))
            pas = f"{p_comp} ({pct_display}%)"
        elif p_tot > 0 and p_comp == 0:
            if pct_val is not None and pct_val > 0:
                est = max(1, int(round(p_tot * (pct_val / 100.0))))
                pas = f"{est} ({pct_val}%)"
            else:
                pas = "0 (0%)"
        elif p_tot == 0 and p_comp > 0:
            if pct_val is not None and pct_val > 0:
                pas = f"{p_comp} ({pct_val}%)"
            else:
                pas = str(p_comp)
        else:  # p_tot == 0 and p_comp == 0
            if pct_val is not None and pct_val > 0:
                pas = f"{pct_val}%"
            elif pct_val == 0 and pct is not None:
                pas = "0 (0%)"
            else:
                pas = "-"

        recent = f"{p['recoveries']}/{p['tackles']}"
        is_gk = pos.upper() == "GK" or pos.upper() == "G" or "GK" in pos.upper()
        if is_gk:
            saves = p.get("saves")
            if saves is None:
                gk_suffix = "  [- Paradas]"
            elif saves == 1:
                gk_suffix = "  [1 Parada]"
            else:
                gk_suffix = f"  [{saves} Paradas]"
        else:
            gk_suffix = ""

        return f"{dor:>3}  {name:<20}  {pos[:3]:<3}  {mins:>4}  {rat:>4}  {g:>2}  {a:>2}  {xg:>5}  {sh:>5}  {pas:>9}  {recent:>7}{gk_suffix}"

    for p in starters:
        lines.append(_format_row(p))

    lines.append("SUPLENTES CON MINUTOS")
    if not subs:
        lines.append("(Sin sustituciones registradas)")
    else:
        for p in subs:
            lines.append(_format_row(p))
            sub_min = p.get("subbed_in_minute")
            sub_extra = p.get("subbed_in_extra_minute")
            if sub_min is not None:
                sub_min_txt = (
                    f"{sub_min}+{sub_extra}'"
                    if (sub_extra is not None and int(sub_extra) > 0)
                    else f"{sub_min}'"
                )
                if p.get("replaced_player_name"):
                    lines.append(f"     (Entro al {sub_min_txt} por {p['replaced_player_name']})")
                else:
                    lines.append(f"     (Entro al {sub_min_txt})")

    if is_last:
        lines.append(sep_72)
    return "\n".join(lines)


def _get_venue_and_referee(cursor: sqlite3.Cursor, match_row: sqlite3.Row, home_id: int):
    venue = get_stadium_info(home_id)
    ref_id = match_row["referee_id"]
    if ref_id is None:
        return venue, None
    r_row = cursor.execute("SELECT name, country, total_games_sofa, total_yellows_sofa, total_reds_sofa FROM referees WHERE referee_id = ?", (ref_id,)).fetchone()
    if r_row:
        games = int(r_row["total_games_sofa"] or 0)
        yc = r_row["total_yellows_sofa"]
        rc = r_row["total_reds_sofa"]
        return venue, {
            "referee_id": ref_id, "name": r_row["name"], "country": r_row["country"], "sample_matches": games,
            "yellow_cards_per_match": round(float(yc) / games, 2) if (games > 0 and yc is not None) else None,
            "red_cards_per_match": round(float(rc) / games, 2) if (games > 0 and rc is not None) else None,
            "is_small_sample": games < 10,
            "small_sample_threshold": 10,
        }
    return venue, {
        "referee_id": ref_id, "name": None, "country": None, "sample_matches": 0,
        "yellow_cards_per_match": None, "red_cards_per_match": None,
        "is_small_sample": True, "small_sample_threshold": 10,
    }


def _get_goals_and_game_state(cursor: sqlite3.Cursor, match_id: int, home_id: int, away_id: int, home_name: str, away_name: str):
    raw = cursor.execute(
        """
        SELECT minute, period, team_id, player_name, incident_type, is_corner_origin
        FROM match_goal_incidents
        WHERE match_id = ?
        ORDER BY
            CASE
                WHEN UPPER(COALESCE(period, '')) IN ('1T', '1ST') THEN 1
                WHEN UPPER(COALESCE(period, '')) IN ('2T', '2ND') THEN 2
                ELSE 3
            END ASC,
            minute ASC,
            rowid ASC
        """,
        (match_id,),
    ).fetchall()
    goals_list, rh, ra = [], 0, 0
    timeline = [(0, 0, 0)]
    max_timeline_min = 90
    for g in raw:
        min_val, per, t_id, p_name, inc_t, is_corn = int(g["minute"]), str(g["period"]), int(g["team_id"]), str(g["player_name"]), str(g["incident_type"]), bool(g["is_corner_origin"])
        disp = "Autogol" if inc_t == "ownGoal" else ("Penalti" if inc_t == "penalty" else ("Corner" if is_corn else "Jugada"))
        if t_id == home_id:
            rh += 1
        else:
            ra += 1
        p_rank = _period_rank(per)
        if p_rank == 1 and min_val > 45:
            min_disp = f"45+{min_val - 45}'"
            tl_min = 45
        elif min_val > 90:
            min_disp = f"90+{min_val - 90}'"
            tl_min = min_val
        else:
            min_disp = f"{min_val}'"
            tl_min = min_val
        max_timeline_min = max(max_timeline_min, tl_min)
        goals_list.append({
            "minute": min_val, "minute_display": min_disp, "period": per, "team_id": t_id,
            "player_name": p_name, "incident_type": disp, "assister_name": None, "score": f"{rh}-{ra}",
        })
        timeline.append((tl_min, rh, ra))
    total_dur = max(90, max_timeline_min)
    timeline.append((total_dur, rh, ra))

    lm, dm, tm = 0, 0, 0
    for i in range(len(timeline) - 1):
        cur_min, hs, ascore = timeline[i]
        dur = max(0, timeline[i + 1][0] - cur_min)
        if hs > ascore:
            lm += dur
        elif hs < ascore:
            tm += dur
        else:
            dm += dur

    criterion = (
        "Tiempo reglamentario estandar (90 min)"
        if total_dur == 90
        else f"Tiempo efectivo hasta ultimo gol ({total_dur} min)"
    )
    return goals_list, {
        "total_duration_minutes": total_dur,
        "lead_minutes": lm, "lead_pct": round(lm * 100.0 / total_dur, 1),
        "draw_minutes": dm, "draw_pct": round(dm * 100.0 / total_dur, 1),
        "trail_minutes": tm, "trail_pct": round(tm * 100.0 / total_dur, 1),
        "criterion": criterion,
    }


def _get_cards_and_substitutions(cursor: sqlite3.Cursor, match_id: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    def _incident_sort_key(min_val: int, extra_min: int, inc_id: Any) -> Tuple[int, int, int, int, int]:
        # 1st half (0..45) -> rank 1, 2nd half (>45) -> rank 2, post-match (<0, e.g. -5) -> rank 3
        p_rank = 3 if min_val < 0 else (1 if min_val <= 45 else 2)
        return (p_rank, min_val + extra_min, min_val, extra_min, int(inc_id or 0))

    card_incidents = []
    try:
        card_rows = cursor.execute(
            """
            SELECT id, match_id, team_id, player_id, player_name, minute, extra_minute, card_type, reason, rescinded
            FROM match_card_incidents
            WHERE match_id = ?
            """,
            (match_id,),
        ).fetchall()
        sorted_cards = sorted(
            card_rows,
            key=lambda c: _incident_sort_key(int(c["minute"]), int(c["extra_minute"] or 0), c["id"]),
        )
        for c in sorted_cards:
            min_val = int(c["minute"])
            extra_min = int(c["extra_minute"] or 0)
            is_post_match = min_val < 0
            if is_post_match:
                disp = "Final"
            else:
                disp = f"{min_val}'" if extra_min == 0 else f"{min_val}+{extra_min}'"
            card_incidents.append({
                "id": c["id"],
                "minute": min_val,
                "minute_display": disp,
                "extra_minute": extra_min,
                "team_id": int(c["team_id"]),
                "player_id": int(c["player_id"]),
                "player_name": c["player_name"],
                "card_type": c["card_type"],
                "reason": c["reason"],
                "rescinded": bool(c["rescinded"]),
                "is_post_match": is_post_match,
            })
    except sqlite3.OperationalError:
        card_incidents = []

    substitution_incidents = []
    try:
        sub_rows = cursor.execute(
            """
            SELECT id, match_id, team_id, player_in_id, player_in_name, player_out_id, player_out_name, minute, extra_minute
            FROM match_substitution_incidents
            WHERE match_id = ?
            """,
            (match_id,),
        ).fetchall()
        sorted_subs = sorted(
            sub_rows,
            key=lambda s: _incident_sort_key(int(s["minute"]), int(s["extra_minute"] or 0), s["id"]),
        )
        for s in sorted_subs:
            min_val = int(s["minute"])
            extra_min = int(s["extra_minute"] or 0)
            disp = f"{min_val}'" if extra_min == 0 else f"{min_val}+{extra_min}'"
            substitution_incidents.append({
                "id": s["id"],
                "minute": min_val,
                "minute_display": disp,
                "extra_minute": extra_min,
                "team_id": int(s["team_id"]),
                "player_in_id": int(s["player_in_id"]),
                "player_in_name": s["player_in_name"],
                "player_out_id": int(s["player_out_id"]),
                "player_out_name": s["player_out_name"],
            })
    except sqlite3.OperationalError:
        substitution_incidents = []

    return card_incidents, substitution_incidents


def _get_half_period_stats(cursor: sqlite3.Cursor, match_id: int, home_id: int, away_id: int) -> Tuple[List[Dict[str, Any]], Optional[str], Optional[str]]:
    mps_rows = cursor.execute("SELECT period, team_id, goals, corner_kicks, fouls, yellow_cards, possession FROM match_period_stats WHERE match_id = ? AND period IN ('1ST', '2ND')", (match_id,)).fetchall()
    valid_fs_clause = _build_flashscore_valid_row_clause(cursor.connection, alias="fs", match_alias="m")
    fs_rows = cursor.execute(
        f"""
        SELECT fs.*
        FROM flashscore_match_team_stats fs
        LEFT JOIN matches m ON fs.match_id = m.match_id
        WHERE fs.match_id = ? AND fs.period IN ('1T', '2T')
          {valid_fs_clause}
        """,
        (match_id,),
    ).fetchall()

    fs_map = {("1ST" if r["period"] == "1T" else "2ND", int(r["team_id"])): dict(r) for r in fs_rows}
    mps_map = {(r["period"], int(r["team_id"])): dict(r) for r in mps_rows}

    # Decide fouls source per-match (primary: Flashscore if 1T and 2T exist with non-null fouls for both teams)
    fs_h1, fs_a1 = fs_map.get(("1ST", home_id), {}), fs_map.get(("1ST", away_id), {})
    fs_h2, fs_a2 = fs_map.get(("2ND", home_id), {}), fs_map.get(("2ND", away_id), {})
    has_fs_fouls = (
        fs_h1.get("fouls") is not None
        and fs_a1.get("fouls") is not None
        and fs_h2.get("fouls") is not None
        and fs_a2.get("fouls") is not None
    )

    mps_h1, mps_a1 = mps_map.get(("1ST", home_id), {}), mps_map.get(("1ST", away_id), {})
    mps_h2, mps_a2 = mps_map.get(("2ND", home_id), {}), mps_map.get(("2ND", away_id), {})
    has_mps_fouls = (
        mps_h1.get("fouls") is not None
        or mps_a1.get("fouls") is not None
        or mps_h2.get("fouls") is not None
        or mps_a2.get("fouls") is not None
    )

    if has_fs_fouls:
        fouls_source = "flashscore"
    elif has_mps_fouls:
        fouls_source = "sofascore"
    else:
        fouls_source = None

    # Decide shots source per-match (Flashscore if 1T and 2T exist with non-null shots_total for both teams)
    has_fs_shots = (
        fs_h1.get("shots_total") is not None
        and fs_a1.get("shots_total") is not None
        and fs_h2.get("shots_total") is not None
        and fs_a2.get("shots_total") is not None
    )
    shots_source = "flashscore" if has_fs_shots else None

    halves = []
    for per in ["1ST", "2ND"]:
        hm, am = mps_map.get((per, home_id), {}), mps_map.get((per, away_id), {})
        hf, af = fs_map.get((per, home_id), {}), fs_map.get((per, away_id), {})

        if fouls_source == "flashscore":
            h_fouls = int(hf["fouls"]) if hf.get("fouls") is not None else None
            a_fouls = int(af["fouls"]) if af.get("fouls") is not None else None
        elif fouls_source == "sofascore":
            h_fouls = int(hm["fouls"]) if hm.get("fouls") is not None else None
            a_fouls = int(am["fouls"]) if am.get("fouls") is not None else None
        else:
            h_fouls = None
            a_fouls = None

        halves.append({
            "period": per,
            "home_goals": _opt_int(hm.get("goals")),
            "away_goals": _opt_int(am.get("goals")),
            "home_corners": _opt_int(hm.get("corner_kicks")),
            "away_corners": _opt_int(am.get("corner_kicks")),
            "home_fouls": h_fouls,
            "away_fouls": a_fouls,
            "home_yellow_cards": _opt_int(hm.get("yellow_cards")),
            "away_yellow_cards": _opt_int(am.get("yellow_cards")),
            "home_possession": _opt_float(hm.get("possession"), 1),
            "away_possession": _opt_float(am.get("possession"), 1),
            "home_shots": _opt_int(hf.get("shots_total")),
            "away_shots": _opt_int(af.get("shots_total")),
            "home_shots_on_target": _opt_int(hf.get("shots_on_target")),
            "away_shots_on_target": _opt_int(af.get("shots_on_target")),
            "home_xg": _opt_float(hf.get("xg"), 2),
            "away_xg": _opt_float(af.get("xg"), 2),
            "home_xgot": _opt_float(hf.get("xgot"), 2),
            "away_xgot": _opt_float(af.get("xgot"), 2),
            "fouls_source": fouls_source,
            "shots_source": shots_source,
        })
    return halves, fouls_source, shots_source


def _get_attack_channels(cursor: sqlite3.Cursor, match_id: int, team_id: int) -> Dict[str, Any]:
    raw = cursor.execute("SELECT p.y_end, p.is_successful FROM player_passes p JOIN player_match_stats pms ON p.match_id = pms.match_id AND p.player_id = pms.player_id WHERE p.match_id = ? AND pms.team_id = ? AND p.x_end >= 66.67", (match_id, team_id)).fetchall()
    lt = lc = ct = cc = rt = rc = 0
    for r in raw:
        y, succ = float(r["y_end"]), (1 if r["is_successful"] else 0)
        if y > 66.67:
            lt += 1; lc += succ
        elif y < 33.33:
            rt += 1; rc += succ
        else:
            ct += 1; cc += succ
    tot = len(raw)
    return {
        "left_passes": lt, "left_passes_completed": lc, "left_pct": round(lc * 100.0 / lt, 1) if lt > 0 else None,
        "center_passes": ct, "center_passes_completed": cc, "center_pct": round(cc * 100.0 / ct, 1) if ct > 0 else None,
        "right_passes": rt, "right_passes_completed": rc, "right_pct": round(rc * 100.0 / rt, 1) if rt > 0 else None,
        "total_passes": tot,
    }


def _get_shot_typology(cursor: sqlite3.Cursor, match_id: int, is_home: bool) -> Dict[str, Any]:
    rows = cursor.execute(
        """
        SELECT LOWER(COALESCE(ps.situation, '')) AS sit_norm, COUNT(*) AS cnt
        FROM player_shots ps
        JOIN matches m ON ps.match_id = m.match_id
        LEFT JOIN player_match_stats pms
          ON ps.match_id = pms.match_id AND ps.player_id = pms.player_id
        WHERE ps.match_id = ?
          AND ps.is_home = ?
          AND NOT (
              (ps.is_home = 1 AND pms.team_id = m.away_team_id)
              OR (ps.is_home = 0 AND pms.team_id = m.home_team_id)
          )
        GROUP BY LOWER(COALESCE(ps.situation, ''))
        """,
        (match_id, 1 if is_home else 0),
    ).fetchall()
    op = sp = ca = pen = oth = 0
    for r in rows:
        sit, cnt = (r["sit_norm"] or "").strip(), int(r["cnt"])
        if sit in ("assisted", "regular"):
            op += cnt
        elif sit in ("corner", "set-piece", "free-kick", "throw-in-set-piece"):
            sp += cnt
        elif sit == "fast-break":
            ca += cnt
        elif sit == "penalty":
            pen += cnt
        else:
            oth += cnt
    return {"open_play": op, "set_piece": sp, "counter_attack": ca, "penalty": pen, "other": oth, "total": op + sp + ca + pen + oth}


def build_match_sheet_03_datahub(db: sqlite3.Connection, match_id: int) -> Dict[str, Any]:
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row

    match_row = cursor.execute(
        """
        SELECT m.match_id, m.home_team_id, m.away_team_id, m.home_score, m.away_score, m.round, m.match_date, m.referee_id,
               ht.name as home_name, ht.short_name as home_short_name, ht.logo_url as home_logo_url, ht.primary_color as home_primary_color,
               at.name as away_name, at.short_name as away_short_name, at.logo_url as away_logo_url, at.primary_color as away_primary_color
        FROM matches m
        JOIN teams ht ON m.home_team_id = ht.team_id
        JOIN teams at ON m.away_team_id = at.team_id
        WHERE m.match_id = ?
        """,
        (match_id,),
    ).fetchone()

    if not match_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Match {match_id} not found")

    home_id, away_id = int(match_row["home_team_id"]), int(match_row["away_team_id"])
    home_name, away_name = match_row["home_name"] or "Local", match_row["away_name"] or "Visitante"

    tmm_by_team = {int(r["team_id"]): dict(r) for r in cursor.execute("SELECT * FROM team_match_metrics WHERE match_id = ?", (match_id,)).fetchall() if r["team_id"] is not None}
    tmm_h, tmm_a = tmm_by_team.get(home_id, {}), tmm_by_team.get(away_id, {})

    valid_fs_clause = _build_flashscore_valid_row_clause(db, alias="fs", match_alias="m")
    fs_by_team = {
        int(r["team_id"]): dict(r)
        for r in cursor.execute(
            f"""
            SELECT fs.*
            FROM flashscore_match_team_stats fs
            LEFT JOIN matches m ON fs.match_id = m.match_id
            WHERE fs.match_id = ? AND fs.period = 'ALL'
              {valid_fs_clause}
            """,
            (match_id,),
        ).fetchall()
        if r["team_id"] is not None
    }
    fs_h, fs_a = fs_by_team.get(home_id, {}), fs_by_team.get(away_id, {})

    mps_by_team = {int(r["team_id"]): dict(r) for r in cursor.execute("SELECT * FROM match_period_stats WHERE match_id = ? AND period = 'ALL'", (match_id,)).fetchall() if r["team_id"] is not None}
    mps_h, mps_a = mps_by_team.get(home_id, {}), mps_by_team.get(away_id, {})

    metadata = {
        "match_id": match_id,
        "tournament": _resolve_sheet03_tournament(tmm_h, tmm_a, match_row["match_date"]),
        "round": match_row["round"], "match_date": match_row["match_date"],
        "home_team": {"team_id": home_id, "name": home_name, "short_name": match_row["home_short_name"], "score": int(match_row["home_score"] or 0), "logo_url": match_row["home_logo_url"], "primary_color": match_row["home_primary_color"]},
        "away_team": {"team_id": away_id, "name": away_name, "short_name": match_row["away_short_name"], "score": int(match_row["away_score"] or 0), "logo_url": match_row["away_logo_url"], "primary_color": match_row["away_primary_color"]},
    }

    venue, referee = _get_venue_and_referee(cursor, match_row, home_id)
    goals_chronology, game_state = _get_goals_and_game_state(cursor, match_id, home_id, away_id, home_name, away_name)
    card_incidents, substitution_incidents = _get_cards_and_substitutions(cursor, match_id)
    half_period_stats, fouls_source, shots_source = _get_half_period_stats(cursor, match_id, home_id, away_id)
    home_attack_channels = _get_attack_channels(cursor, match_id, home_id)
    away_attack_channels = _get_attack_channels(cursor, match_id, away_id)
    home_shot_typology = _get_shot_typology(cursor, match_id, True)
    away_shot_typology = _get_shot_typology(cursor, match_id, False)

    # Data-driven spatial coverage checks (never hardcode match_ids)
    raw_pass_cnt = 0
    raw_pbox_by_team: Dict[int, int] = {}
    has_pass_box_coords = False
    try:
        raw_pass_cnt = int(
            cursor.execute("SELECT COUNT(*) FROM player_passes WHERE match_id = ?", (match_id,)).fetchone()[0] or 0
        )
        if raw_pass_cnt > 0 and _table_has_columns(db, "player_passes", ("x_start", "y_start", "x_end", "y_end")):
            has_pass_box_coords = True
            pbox_rows = cursor.execute(
                """
                SELECT
                    pms.team_id,
                    SUM(
                        CASE
                            WHEN pp.is_successful = 1
                             AND (pp.x_start < 83.5 OR pp.y_start < 21.1 OR pp.y_start > 78.9)
                             AND pp.x_end >= 83.5
                             AND pp.y_end BETWEEN 21.1 AND 78.9
                            THEN 1 ELSE 0
                        END
                    ) AS pib
                FROM player_passes pp
                JOIN player_match_stats pms
                  ON pp.match_id = pms.match_id AND pp.player_id = pms.player_id
                WHERE pp.match_id = ?
                GROUP BY pms.team_id
                """,
                (match_id,),
            ).fetchall()
            raw_pbox_by_team = {int(r["team_id"]): int(r["pib"] or 0) for r in pbox_rows if r["team_id"] is not None}
    except sqlite3.OperationalError:
        raw_pass_cnt = 0

    def _safe_match_row_count(table_name: str) -> int:
        try:
            return int(cursor.execute(f"SELECT COUNT(*) FROM {table_name} WHERE match_id = ?", (match_id,)).fetchone()[0] or 0)
        except sqlite3.OperationalError:
            return 0

    raw_carry_cnt = _safe_match_row_count("player_ball_carries")
    raw_dribble_cnt = _safe_match_row_count("player_dribbles")
    raw_def_cnt = _safe_match_row_count("player_defensive_actions")

    has_spatial_passes = raw_pass_cnt > 0 or (tmm_h.get("passes_total") or 0) > 0 or (tmm_a.get("passes_total") or 0) > 0
    has_spatial_carries = raw_carry_cnt > 0 or (tmm_h.get("progressive_carries") or 0) > 0 or (tmm_a.get("progressive_carries") or 0) > 0
    has_spatial_dribbles = raw_dribble_cnt > 0 or (tmm_h.get("successful_dribbles") or 0) > 0 or (tmm_a.get("successful_dribbles") or 0) > 0
    has_spatial_def = raw_def_cnt > 0 or (tmm_h.get("defensive_actions") or 0) > 0 or (tmm_a.get("defensive_actions") or 0) > 0

    # Non-own-goal shot counts from player_shots (aligns Panel 01 1:1 with Sheet 01 & Shot Typology)
    ps_shots_h: Optional[int] = None
    ps_shots_a: Optional[int] = None
    ps_sot_h: Optional[int] = None
    ps_sot_a: Optional[int] = None
    ps_in_h: Optional[int] = None
    ps_in_a: Optional[int] = None
    ps_out_h: Optional[int] = None
    ps_out_a: Optional[int] = None
    try:
        has_ps_coords = _table_has_columns(db, "player_shots", ("coord_x", "coord_y"))
        ps_cols = "ps.is_home, ps.shot_type, ps.coord_x, ps.coord_y" if has_ps_coords else "ps.is_home, ps.shot_type"
        raw_off_shots = cursor.execute(
            f"""
            SELECT {ps_cols}
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            LEFT JOIN player_match_stats pms
              ON ps.match_id = pms.match_id AND ps.player_id = pms.player_id
            WHERE ps.match_id = ?
              AND NOT (
                  (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                  OR (ps.is_home = 0 AND pms.team_id = m.home_team_id)
              )
            """,
            (match_id,),
        ).fetchall()
        if raw_off_shots:
            ps_shots_h = sum(1 for r in raw_off_shots if bool(r["is_home"]))
            ps_shots_a = sum(1 for r in raw_off_shots if not bool(r["is_home"]))
            ps_sot_h = sum(1 for r in raw_off_shots if bool(r["is_home"]) and str(r["shot_type"] or "").lower() in ("goal", "save", "saved"))
            ps_sot_a = sum(1 for r in raw_off_shots if (not bool(r["is_home"])) and str(r["shot_type"] or "").lower() in ("goal", "save", "saved"))
            if has_ps_coords and any(r["coord_x"] is not None and r["coord_y"] is not None for r in raw_off_shots):
                ps_in_h = sum(
                    1 for r in raw_off_shots
                    if bool(r["is_home"]) and r["coord_x"] is not None and r["coord_y"] is not None
                    and (100.0 - float(r["coord_x"])) >= 83.5 and 21.1 <= float(r["coord_y"]) <= 78.9
                )
                ps_in_a = sum(
                    1 for r in raw_off_shots
                    if (not bool(r["is_home"])) and r["coord_x"] is not None and r["coord_y"] is not None
                    and (100.0 - float(r["coord_x"])) >= 83.5 and 21.1 <= float(r["coord_y"]) <= 78.9
                )
                ps_out_h = max(0, ps_shots_h - ps_in_h)
                ps_out_a = max(0, ps_shots_a - ps_in_a)
    except sqlite3.OperationalError:
        pass

    h_dist_sum, h_dist_cnt = _opt_float(tmm_h.get("shot_dist_sum_for")), _opt_int(tmm_h.get("shot_dist_count_for"))
    h_avg_dist = round(h_dist_sum / h_dist_cnt, 1) if (h_dist_sum is not None and h_dist_cnt is not None and h_dist_cnt > 0) else None
    a_dist_sum, a_dist_cnt = _opt_float(tmm_a.get("shot_dist_sum_for")), _opt_int(tmm_a.get("shot_dist_count_for"))
    a_avg_dist = round(a_dist_sum / a_dist_cnt, 1) if (a_dist_sum is not None and a_dist_cnt is not None and a_dist_cnt > 0) else None

    h_xg_sofa, a_xg_sofa = _opt_float(tmm_h.get("xg_for"), 2), _opt_float(tmm_a.get("xg_for"), 2)
    h_xg_fs, a_xg_fs = _opt_float(fs_h.get("xg"), 2), _opt_float(fs_a.get("xg"), 2)
    h_npxg, a_npxg = _opt_float(tmm_h.get("npxg_for"), 2), _opt_float(tmm_a.get("npxg_for"), 2)
    h_xgot, a_xgot = _opt_float(fs_h.get("xgot"), 2), _opt_float(fs_a.get("xgot"), 2)

    sofa_shots_h = ps_shots_h if ps_shots_h is not None else _opt_int(tmm_h.get("shots_for"))
    sofa_shots_a = ps_shots_a if ps_shots_a is not None else _opt_int(tmm_a.get("shots_for"))
    h_shots_tot, a_shots_tot, shots_tot_src = _symmetric_pair(
        sofa_shots_h, sofa_shots_a, "sofascore",
        _opt_int(fs_h.get("shots_total")), _opt_int(fs_a.get("shots_total")), "flashscore",
    )

    sofa_sot_h = ps_sot_h if ps_sot_h is not None else _opt_int(tmm_h.get("shots_on_target_for"))
    sofa_sot_a = ps_sot_a if ps_sot_a is not None else _opt_int(tmm_a.get("shots_on_target_for"))
    h_sot, a_sot, sot_src = _symmetric_pair(
        sofa_sot_h, sofa_sot_a, "sofascore",
        _opt_int(fs_h.get("shots_on_target")), _opt_int(fs_a.get("shots_on_target")), "flashscore",
    )

    h_shots_off, a_shots_off = _opt_int(fs_h.get("shots_off_target")), _opt_int(fs_a.get("shots_off_target"))
    h_shots_blk, a_shots_blk = _opt_int(fs_h.get("shots_blocked")), _opt_int(fs_a.get("shots_blocked"))

    sofa_in_h = ps_in_h if ps_in_h is not None else _opt_int(tmm_h.get("shots_inside_box_for"))
    sofa_in_a = ps_in_a if ps_in_a is not None else _opt_int(tmm_a.get("shots_inside_box_for"))
    h_shots_in, a_shots_in, shots_in_src = _symmetric_pair(
        sofa_in_h, sofa_in_a, "sofascore",
        _opt_int(fs_h.get("shots_inside_box")), _opt_int(fs_a.get("shots_inside_box")), "flashscore",
    )

    sofa_out_h = ps_out_h if ps_out_h is not None else _opt_int(tmm_h.get("shots_outside_box_for"))
    sofa_out_a = ps_out_a if ps_out_a is not None else _opt_int(tmm_a.get("shots_outside_box_for"))
    h_shots_out, a_shots_out, shots_out_src = _symmetric_pair(
        sofa_out_h, sofa_out_a, "sofascore",
        _opt_int(fs_h.get("shots_outside_box")), _opt_int(fs_a.get("shots_outside_box")), "flashscore",
    )

    h_wood, a_wood = _opt_int(fs_h.get("hit_woodwork")), _opt_int(fs_a.get("hit_woodwork"))
    h_bc, a_bc = _opt_int(fs_h.get("big_chances")), _opt_int(fs_a.get("big_chances"))
    h_bc_bd = _fmt_pair(_opt_int(fs_h.get("big_chances_scored")), _opt_int(fs_h.get("big_chances_missed")))
    a_bc_bd = _fmt_pair(_opt_int(fs_a.get("big_chances_scored")), _opt_int(fs_a.get("big_chances_missed")))

    attack_metrics = [
        _row("xg_sofascore", "Goles Esperados (xG - L1Scan)", h_xg_sofa, a_xg_sofa, "derived"),
        _row("xg_flashscore", "Goles Esperados (xG - Flashscore)", h_xg_fs, a_xg_fs, "flashscore"),
        _row("npxg", "xG Sin Penaltis (np-xG)", h_npxg, a_npxg, "derived"),
        _row("xgot", "xG a Puerta (xGOT)", h_xgot, a_xgot, "flashscore"),
        _row("goals", "Goles Reales", int(match_row["home_score"] or 0), int(match_row["away_score"] or 0), "consensus"),
        _row("shots_total", "Tiros Totales", h_shots_tot, a_shots_tot, shots_tot_src),
        _row("shots_on_target", "Tiros a Puerta", h_sot, a_sot, sot_src),
        _row("shots_off_target", "Tiros Desviados", h_shots_off, a_shots_off, "flashscore", higher_is_better=False),
        _row("shots_blocked", "Tiros Bloqueados", h_shots_blk, a_shots_blk, "flashscore", higher_is_better=False),
        _row("shots_inside_box", "Tiros Dentro del Area", h_shots_in, a_shots_in, shots_in_src),
        _row("shots_outside_box", "Tiros Fuera del Area", h_shots_out, a_shots_out, shots_out_src),
        _row("hit_woodwork", "Tiros al Poste", h_wood, a_wood, "flashscore"),
        _row("avg_shot_distance", "Distancia Promedio de Tiro", h_avg_dist, a_avg_dist, "sofascore", unit="m", higher_is_better=False),
        _row("big_chances", "Grandes Ocasiones", h_bc, a_bc, "flashscore"),
        _row("big_chances_breakdown", "Grandes Ocasiones (Anotadas / Falladas)", h_bc_bd, a_bc_bd, "flashscore"),
    ]

    h_poss, a_poss, poss_src = _symmetric_pair(
        _opt_float(fs_h.get("possession"), 1), _opt_float(fs_a.get("possession"), 1), "flashscore",
        _opt_float(mps_h.get("possession"), 1), _opt_float(mps_a.get("possession"), 1), "sofascore",
    )

    h_p_tot, a_p_tot, p_tot_src = _symmetric_pair(
        _opt_int(tmm_h.get("passes_total")) if has_spatial_passes else None,
        _opt_int(tmm_a.get("passes_total")) if has_spatial_passes else None,
        "sofascore",
        _opt_int(fs_h.get("passes_total")),
        _opt_int(fs_a.get("passes_total")),
        "flashscore",
    )
    h_p_comp, a_p_comp, p_comp_src = _symmetric_pair(
        _opt_int(tmm_h.get("passes_completed")) if has_spatial_passes else None,
        _opt_int(tmm_a.get("passes_completed")) if has_spatial_passes else None,
        "sofascore",
        _opt_int(fs_h.get("passes_completed")),
        _opt_int(fs_a.get("passes_completed")),
        "flashscore",
    )
    h_p_acc = _opt_pct(h_p_comp, h_p_tot, 1)
    a_p_acc = _opt_pct(a_p_comp, a_p_tot, 1)
    h_p_comp_disp = f"{h_p_comp} ({h_p_acc}%)" if (h_p_comp is not None and h_p_acc is not None) else (str(h_p_comp) if h_p_comp is not None else None)
    a_p_comp_disp = f"{a_p_comp} ({a_p_acc}%)" if (a_p_comp is not None and a_p_acc is not None) else (str(a_p_comp) if a_p_comp is not None else None)

    fs_ft_h_disp = _fmt_breakdown(_opt_int(fs_h.get("passes_final_third_completed")), _opt_int(fs_h.get("passes_final_third_total")))
    fs_ft_a_disp = _fmt_breakdown(_opt_int(fs_a.get("passes_final_third_completed")), _opt_int(fs_a.get("passes_final_third_total")))
    has_tmm_ft = has_spatial_passes or (tmm_h.get("final_third_passes_for") or 0) > 0 or (tmm_a.get("final_third_passes_for") or 0) > 0
    tmm_ft_h = _opt_int(tmm_h.get("final_third_passes_for")) if has_tmm_ft else None
    tmm_ft_a = _opt_int(tmm_a.get("final_third_passes_for")) if has_tmm_ft else None
    h_ft_disp, a_ft_disp, ft_source = _symmetric_pair(
        fs_ft_h_disp, fs_ft_a_disp, "flashscore",
        str(tmm_ft_h) if tmm_ft_h is not None else None,
        str(tmm_ft_a) if tmm_ft_a is not None else None,
        "sofascore",
    )

    fs_cr_h_disp = _fmt_breakdown(_opt_int(fs_h.get("crosses_completed")), _opt_int(fs_h.get("crosses_total")))
    fs_cr_a_disp = _fmt_breakdown(_opt_int(fs_a.get("crosses_completed")), _opt_int(fs_a.get("crosses_total")))
    has_tmm_cr = has_spatial_passes or (tmm_h.get("crosses_completed") or 0) > 0 or (tmm_a.get("crosses_completed") or 0) > 0
    tmm_cr_h = _opt_int(tmm_h.get("crosses_completed")) if has_tmm_cr else None
    tmm_cr_a = _opt_int(tmm_a.get("crosses_completed")) if has_tmm_cr else None
    h_cross_disp, a_cross_disp, cross_source = _symmetric_pair(
        fs_cr_h_disp, fs_cr_a_disp, "flashscore",
        str(tmm_cr_h) if tmm_cr_h is not None else None,
        str(tmm_cr_a) if tmm_cr_a is not None else None,
        "sofascore",
    )

    h_long_comp, h_long_tot = _opt_int(fs_h.get("long_balls_completed")), _opt_int(fs_h.get("long_balls_total"))
    a_long_comp, a_long_tot = _opt_int(fs_a.get("long_balls_completed")), _opt_int(fs_a.get("long_balls_total"))
    h_long_disp = _fmt_breakdown(h_long_comp, h_long_tot)
    a_long_disp = _fmt_breakdown(a_long_comp, a_long_tot)

    h_fwd = _opt_int(tmm_h.get("forward_passes")) if has_spatial_passes else None
    a_fwd = _opt_int(tmm_a.get("forward_passes")) if has_spatial_passes else None
    if has_pass_box_coords:
        h_pbox: Optional[int] = int(raw_pbox_by_team.get(home_id, 0))
        a_pbox: Optional[int] = int(raw_pbox_by_team.get(away_id, 0))
    elif has_spatial_passes:
        h_pbox, a_pbox = _opt_int(tmm_h.get("passes_into_box")), _opt_int(tmm_a.get("passes_into_box"))
    else:
        h_pbox, a_pbox = None, None
    h_prog_p = _opt_int(tmm_h.get("progressive_passes")) if has_spatial_passes else None
    a_prog_p = _opt_int(tmm_a.get("progressive_passes")) if has_spatial_passes else None
    h_prog_c = _opt_int(tmm_h.get("progressive_carries")) if has_spatial_carries else None
    a_prog_c = _opt_int(tmm_a.get("progressive_carries")) if has_spatial_carries else None
    h_kp, a_kp = _opt_int(fs_h.get("key_passes")), _opt_int(fs_a.get("key_passes"))
    h_tbox, a_tbox = _opt_int(fs_h.get("touches_in_box")), _opt_int(fs_a.get("touches_in_box"))
    h_drib = _opt_int(tmm_h.get("successful_dribbles")) if has_spatial_dribbles else None
    a_drib = _opt_int(tmm_a.get("successful_dribbles")) if has_spatial_dribbles else None

    passing_metrics = [
        _row("possession", "Posesion de Balon", h_poss, a_poss, poss_src, unit="%"),
        _row("passes_total", "Pases Totales (Intentados)", h_p_tot, a_p_tot, p_tot_src),
        _row("passes_completed", "Pases Completados", h_p_comp_disp, a_p_comp_disp, p_comp_src),
        _row("pass_accuracy_pct", "Precision de Pases", h_p_acc, a_p_acc, p_comp_src, unit="%"),
        _row("forward_passes", "Pases Hacia Adelante", h_fwd, a_fwd, "sofascore"),
        _row("passes_final_third", "Pases en Ultimo Tercio", h_ft_disp, a_ft_disp, ft_source),
        _row("passes_into_box", "Pases al Area", h_pbox, a_pbox, "sofascore"),
        _row("progressive_passes", "Pases Progresivos", h_prog_p, a_prog_p, "sofascore"),
        _row("progressive_carries", "Conducciones Progresivas", h_prog_c, a_prog_c, "sofascore"),
        _row("key_passes", "Pases Clave", h_kp, a_kp, "flashscore"),
        _row("crosses_breakdown", "Centros (Completados / Intentados)", h_cross_disp, a_cross_disp, cross_source),
        _row("long_balls_breakdown", "Balones Largos (Completados / Intentados)", h_long_disp, a_long_disp, "flashscore"),
        _row("touches_in_box", "Toques en el Area", h_tbox, a_tbox, "flashscore"),
        _row("successful_dribbles", "Regates Exitosos", h_drib, a_drib, "sofascore"),
    ]

    h_f3, a_f3 = _opt_int(tmm_h.get("final_third_passes_for")), _opt_int(tmm_a.get("final_third_passes_for"))
    if h_f3 is not None and a_f3 is not None and (h_f3 + a_f3) > 0:
        tot_f3 = h_f3 + a_f3
        h_tilt_val: Optional[float] = round(h_f3 * 100.0 / tot_f3, 1)
        a_tilt_val: Optional[float] = round(100.0 - h_tilt_val, 1)
    else:
        h_tilt_val = None
        a_tilt_val = None

    h_tkl_fs = _fmt_breakdown(_opt_int(fs_h.get("tackles_won")), _opt_int(fs_h.get("tackles_total")))
    a_tkl_fs = _fmt_breakdown(_opt_int(fs_a.get("tackles_won")), _opt_int(fs_a.get("tackles_total")))
    if h_tkl_fs is not None and a_tkl_fs is not None:
        h_tkl_disp, a_tkl_disp = h_tkl_fs, a_tkl_fs
    else:
        h_tkl_disp, a_tkl_disp = None, None

    # Option B (match-level symmetric saves): prefer Flashscore when both teams present;
    # otherwise fallback symmetrically to SUM(player_match_stats.saves) across active GKs per team.
    fs_saves_h, fs_saves_a = _opt_int(fs_h.get("saves")), _opt_int(fs_a.get("saves"))
    pms_gk_saves: Dict[int, int] = {}
    try:
        gk_s_rows = cursor.execute(
            """
            SELECT team_id,
                   SUM(CASE WHEN saves IS NOT NULL THEN saves ELSE 0 END) AS saves_sum,
                   SUM(CASE WHEN saves IS NOT NULL THEN 1 ELSE 0 END) AS nonnull_cnt
            FROM player_match_stats
            WHERE match_id = ? AND minutes_played IS NOT NULL AND minutes_played > 0
              AND (UPPER(COALESCE(position, '')) IN ('GK', 'G') OR UPPER(COALESCE(position, '')) LIKE '%GK%')
            GROUP BY team_id
            """,
            (match_id,),
        ).fetchall()
        for r_gk in gk_s_rows:
            if r_gk["team_id"] is not None and int(r_gk["nonnull_cnt"] or 0) > 0:
                pms_gk_saves[int(r_gk["team_id"])] = int(r_gk["saves_sum"] or 0)
    except sqlite3.OperationalError:
        pass

    if fs_saves_h is not None and fs_saves_a is not None:
        h_saves_val, a_saves_val, saves_source = fs_saves_h, fs_saves_a, "flashscore"
    elif home_id in pms_gk_saves and away_id in pms_gk_saves:
        h_saves_val, a_saves_val, saves_source = pms_gk_saves[home_id], pms_gk_saves[away_id], "sofascore"
    else:
        h_saves_val, a_saves_val, saves_source = None, None, "flashscore"

    h_duels, a_duels = _opt_int(fs_h.get("duels_won")), _opt_int(fs_a.get("duels_won"))
    h_int, a_int, int_src = _symmetric_pair(
        _opt_int(fs_h.get("interceptions")), _opt_int(fs_a.get("interceptions")), "flashscore",
        _opt_int(tmm_h.get("interceptions")) if has_spatial_def else None,
        _opt_int(tmm_a.get("interceptions")) if has_spatial_def else None,
        "sofascore",
    )
    h_clr, a_clr, clr_src = _symmetric_pair(
        _opt_int(fs_h.get("clearances")), _opt_int(fs_a.get("clearances")), "flashscore",
        _opt_int(tmm_h.get("clearances")) if has_spatial_def else None,
        _opt_int(tmm_a.get("clearances")) if has_spatial_def else None,
        "sofascore",
    )
    h_def = _opt_int(tmm_h.get("defensive_actions")) if has_spatial_def else None
    a_def = _opt_int(tmm_a.get("defensive_actions")) if has_spatial_def else None
    h_def_hi = _opt_int(tmm_h.get("defensive_actions_high")) if has_spatial_def else None
    a_def_hi = _opt_int(tmm_a.get("defensive_actions_high")) if has_spatial_def else None
    h_rec_hi = _opt_int(tmm_h.get("high_recoveries")) if has_spatial_def else None
    a_rec_hi = _opt_int(tmm_a.get("high_recoveries")) if has_spatial_def else None
    h_gp, a_gp = _opt_float(fs_h.get("goals_prevented"), 2), _opt_float(fs_a.get("goals_prevented"), 2)

    defense_metrics = [
        _row("field_tilt", "Inclinacion de Campo (Field Tilt)", h_tilt_val, a_tilt_val, "derived", unit="%"),
        _row("duels_won", "Duelos Ganados", h_duels, a_duels, "flashscore"),
        _row("tackles_breakdown", "Entradas Ganadas (Exitosas / Totales)", h_tkl_disp, a_tkl_disp, "flashscore"),
        _row("interceptions", "Intercepciones", h_int, a_int, int_src),
        _row("clearances", "Despejes", h_clr, a_clr, clr_src),
        _row("defensive_actions", "Total Acciones Defensivas", h_def, a_def, "sofascore"),
        _row("defensive_actions_high", "Acciones Defensivas Altas", h_def_hi, a_def_hi, "sofascore"),
        _row("high_recoveries", "Recuperaciones Altas", h_rec_hi, a_rec_hi, "sofascore"),
        _row("saves", "Paradas del Portero", h_saves_val, a_saves_val, saves_source),
        _row("goals_prevented", "Goles Prevenidos", h_gp, a_gp, "flashscore"),
    ]

    if fouls_source == "flashscore":
        h_f_tot = fs_h.get("fouls")
        a_f_tot = fs_a.get("fouls")
        sum_h = (half_period_stats[0]["home_fouls"] or 0) + (half_period_stats[1]["home_fouls"] or 0)
        sum_a = (half_period_stats[0]["away_fouls"] or 0) + (half_period_stats[1]["away_fouls"] or 0)
        home_fouls_total: Optional[int] = int(h_f_tot) if h_f_tot is not None else sum_h
        away_fouls_total: Optional[int] = int(a_f_tot) if a_f_tot is not None else sum_a
    elif fouls_source == "sofascore":
        h_f_tot = mps_h.get("fouls")
        a_f_tot = mps_a.get("fouls")
        h1_f, h2_f = half_period_stats[0]["home_fouls"], half_period_stats[1]["home_fouls"]
        a1_f, a2_f = half_period_stats[0]["away_fouls"], half_period_stats[1]["away_fouls"]
        home_fouls_total = int(h_f_tot) if h_f_tot is not None else ((h1_f + h2_f) if (h1_f is not None and h2_f is not None) else None)
        away_fouls_total = int(a_f_tot) if a_f_tot is not None else ((a1_f + a2_f) if (a1_f is not None and a2_f is not None) else None)
    else:
        home_fouls_total = None
        away_fouls_total = None

    h_yc, a_yc, yc_src = _symmetric_pair(
        _opt_int(fs_h.get("yellow_cards")), _opt_int(fs_a.get("yellow_cards")), "flashscore",
        _opt_int(mps_h.get("yellow_cards")), _opt_int(mps_a.get("yellow_cards")), "sofascore",
    )
    h_rc, a_rc, rc_src = _symmetric_pair(
        _opt_int(fs_h.get("red_cards")), _opt_int(fs_a.get("red_cards")), "flashscore",
        _opt_int(mps_h.get("red_cards")), _opt_int(mps_a.get("red_cards")), "sofascore",
    )
    h_ck, a_ck, ck_src = _symmetric_pair(
        _opt_int(fs_h.get("corner_kicks")), _opt_int(fs_a.get("corner_kicks")), "flashscore",
        _opt_int(mps_h.get("corner_kicks")), _opt_int(mps_a.get("corner_kicks")), "sofascore",
    )
    h_off, a_off = _opt_int(fs_h.get("offsides")), _opt_int(fs_a.get("offsides"))
    h_fk, a_fk = _opt_int(fs_h.get("free_kicks")), _opt_int(fs_a.get("free_kicks"))
    h_ti, a_ti = _opt_int(fs_h.get("throw_ins")), _opt_int(fs_a.get("throw_ins"))
    h_gk, a_gk = _opt_int(fs_h.get("goal_kicks")), _opt_int(fs_a.get("goal_kicks"))

    discipline_metrics = [
        _row("fouls", "Faltas Cometidas", home_fouls_total, away_fouls_total, fouls_source or "consensus", higher_is_better=False),
        _row("yellow_cards", "Tarjetas Amarillas", h_yc, a_yc, yc_src, higher_is_better=False),
        _row("red_cards", "Tarjetas Rojas", h_rc, a_rc, rc_src, higher_is_better=False),
        _row("corner_kicks", "Tiros de Esquina", h_ck, a_ck, ck_src),
        _row("offsides", "Fueras de Juego", h_off, a_off, "flashscore", higher_is_better=False),
        _row("free_kicks", "Tiros Libres Concedidos", h_fk, a_fk, "flashscore"),
        _row("throw_ins", "Saques de Banda", h_ti, a_ti, "flashscore"),
        _row("goal_kicks", "Saques de Meta", h_gk, a_gk, "flashscore"),
    ]

    sep_52 = "=" * 52
    sep_52_dash = "-" * 52
    r_fmt = lambda h, lbl, a: f"{('-' if h is None else str(h)):>8}    {lbl:<28}    {('-' if a is None else str(a)):>8}"

    ref_yc_txt = f"{referee['yellow_cards_per_match']}" if referee and referee.get("yellow_cards_per_match") is not None else "-"
    ref_rc_txt = f"{referee['red_cards_per_match']}" if referee and referee.get("red_cards_per_match") is not None else "-"
    venue_alt_txt = f"{venue['altitude']} m" if venue and venue.get("altitude") is not None else "-"
    match_date_txt = (match_row["match_date"] or "")[:10]
    header_lines = [
        f"REPORTE ESTADISTICO: {home_name} {match_row['home_score']} - {match_row['away_score']} {away_name}",
        f"Competicion: {metadata['tournament']} | Jornada: {match_row['round'] if match_row['round'] is not None else '-'} | Fecha: {match_date_txt}",
        f"Sede: {venue['stadium']} ({venue.get('city') or '-'}, {venue_alt_txt}, {venue.get('surface') or '-'})" if venue and venue.get("stadium") else "Sede: -",
        f"Arbitro: {referee['name']} ({referee['sample_matches']} partidos, {ref_yc_txt} AM/p, {ref_rc_txt} RO/p)" if referee and referee.get("name") else "Arbitro: -",
    ]

    team_lines = header_lines + [
        sep_52, "   LOCAL    METRICA                         VISITANTE", sep_52,
        "-- CALIDAD DE OCASIONES Y REMATE -----------------",
        r_fmt(fmt_stat(h_xg_sofa, "float2"), "xG (L1Scan)", fmt_stat(a_xg_sofa, "float2")),
        r_fmt(fmt_stat(h_xg_fs, "float2"), "xG (Flashscore)", fmt_stat(a_xg_fs, "float2")),
        r_fmt(fmt_stat(h_npxg, "float2"), "npxG (Sin Penales)", fmt_stat(a_npxg, "float2")),
        r_fmt(fmt_stat(h_xgot, "float2"), "xGOT", fmt_stat(a_xgot, "float2")),
        r_fmt(str(int(match_row["home_score"] or 0)), "Goles Reales", str(int(match_row["away_score"] or 0))),
        r_fmt(fmt_stat(h_shots_tot), "Tiros Totales", fmt_stat(a_shots_tot)),
        r_fmt(fmt_stat(h_sot), "Tiros a Puerta", fmt_stat(a_sot)),
        r_fmt(fmt_stat(h_shots_off), "Tiros Desviados", fmt_stat(a_shots_off)),
        r_fmt(fmt_stat(h_shots_blk), "Tiros Bloqueados", fmt_stat(a_shots_blk)),
        r_fmt(fmt_stat(h_shots_in), "Tiros Dentro del Area", fmt_stat(a_shots_in)),
        r_fmt(fmt_stat(h_shots_out), "Tiros Fuera del Area", fmt_stat(a_shots_out)),
        r_fmt(fmt_stat(h_wood), "Tiros al Poste", fmt_stat(a_wood)),
        r_fmt(fmt_stat(h_avg_dist, "dist"), "Distancia Media Tiro", fmt_stat(a_avg_dist, "dist")),
        r_fmt(fmt_stat(h_bc), "Grandes Ocasiones", fmt_stat(a_bc)),
        r_fmt(h_bc_bd, "G. Ocasiones Anot/Fall", a_bc_bd),
        "-- CONSTRUCCION Y DISTRIBUCION -------------------",
        r_fmt(fmt_stat(h_poss, "pct"), "Posesion", fmt_stat(a_poss, "pct")),
        r_fmt(fmt_stat(h_p_tot), "Pases Totales", fmt_stat(a_p_tot)),
        r_fmt(fmt_stat(h_p_comp), "Pases Completados", fmt_stat(a_p_comp)),
        r_fmt(fmt_stat(h_p_acc, "pct"), "Precision de Pases", fmt_stat(a_p_acc, "pct")),
        r_fmt(fmt_stat(h_fwd), "Pases Hacia Adelante", fmt_stat(a_fwd)),
        r_fmt(h_ft_disp, "Pases Ultimo Tercio (Acc)", a_ft_disp),
        r_fmt(fmt_stat(h_pbox), "Pases al Area", fmt_stat(a_pbox)),
        r_fmt(fmt_stat(h_prog_p), "Pases Progresivos", fmt_stat(a_prog_p)),
        r_fmt(fmt_stat(h_prog_c), "Conducciones Progresivas", fmt_stat(a_prog_c)),
        r_fmt(fmt_stat(h_kp), "Pases Clave", fmt_stat(a_kp)),
        r_fmt(fmt_stat(h_tbox), "Toques en el Area", fmt_stat(a_tbox)),
        r_fmt(h_cross_disp, "Centros (Comp/Tot)", a_cross_disp),
        r_fmt(h_long_disp, "Balones Largos (Comp/Tot)", a_long_disp),
        r_fmt(fmt_stat(h_drib), "Regates Exitosos", fmt_stat(a_drib)),
        "-- PRESION, DUELOS Y PORTERIA --------------------",
        r_fmt(fmt_stat(h_tilt_val, "pct"), "Field Tilt", fmt_stat(a_tilt_val, "pct")),
        r_fmt(fmt_stat(h_duels), "Duelos Ganados", fmt_stat(a_duels)),
        r_fmt(h_tkl_disp, "Entradas Ganadas (Tot)", a_tkl_disp),
        r_fmt(fmt_stat(h_int), "Intercepciones", fmt_stat(a_int)),
        r_fmt(fmt_stat(h_clr), "Despejes", fmt_stat(a_clr)),
        r_fmt(fmt_stat(h_def), "Total Acciones Defensivas", fmt_stat(a_def)),
        r_fmt(fmt_stat(h_def_hi), "Acciones Defensivas Altas", fmt_stat(a_def_hi)),
        r_fmt(fmt_stat(h_rec_hi), "Recuperaciones Altas", fmt_stat(a_rec_hi)),
        r_fmt(fmt_stat(h_saves_val), "Paradas del Portero", fmt_stat(a_saves_val)),
        r_fmt(fmt_stat(h_gp, "prevented"), "Goles Prevenidos", fmt_stat(a_gp, "prevented")),
        "-- DISCIPLINA Y PELOTA PARADA --------------------",
        r_fmt(fmt_stat(home_fouls_total), "Faltas Cometidas", fmt_stat(away_fouls_total)),
        r_fmt(fmt_stat(h_yc), "Tarjetas Amarillas", fmt_stat(a_yc)),
        r_fmt(fmt_stat(h_rc), "Tarjetas Rojas", fmt_stat(a_rc)),
        r_fmt(fmt_stat(h_ck), "Tiros de Esquina", fmt_stat(a_ck)),
        r_fmt(fmt_stat(h_off), "Fueras de Juego", fmt_stat(a_off)),
        r_fmt(fmt_stat(h_fk), "Tiros Libres Concedidos", fmt_stat(a_fk)),
        r_fmt(fmt_stat(h_ti), "Saques de Banda", fmt_stat(a_ti)),
        r_fmt(fmt_stat(h_gk), "Saques de Meta", fmt_stat(a_gk)),
        sep_52,
    ]

    goals_lines = ["CRONOLOGIA DE GOLES Y ESTADO DE JUEGO", sep_52]
    if not goals_chronology:
        goals_lines.append("Sin goles en el partido.")
    else:
        for g in goals_chronology:
            t_label = home_name if g["team_id"] == home_id else away_name
            goals_lines.append(f"{g['minute_display']:>5}  [{g['score']}]  {g['player_name']} ({t_label}) - {g['incident_type']}")
    goals_lines.extend([
        sep_52_dash,
        f"ESTADO DE JUEGO ({game_state['total_duration_minutes']} min):",
        f"  Ventaja Local:     {game_state['lead_minutes']:>2} min  ({game_state['lead_pct']:>5.1f}%)",
        f"  Empate:            {game_state['draw_minutes']:>2} min  ({game_state['draw_pct']:>5.1f}%)",
        f"  Ventaja Visitante: {game_state['trail_minutes']:>2} min  ({game_state['trail_pct']:>5.1f}%)",
        sep_52,
    ])

    halves_lines = ["DESGLOSE POR PERIODOS (1T / 2T)", sep_52]
    for h in half_period_stats:
        p_label = "PRIMER TIEMPO" if h["period"] == "1ST" else "SEGUNDO TIEMPO"
        halves_lines.extend([
            f"   LOCAL    {p_label:<28}   VISITANTE", sep_52_dash,
            r_fmt(fmt_stat(h.get("home_xg"), "float2"), "xG (Flashscore)", fmt_stat(h.get("away_xg"), "float2")),
            r_fmt(fmt_stat(h.get("home_goals")), "Goles", fmt_stat(h.get("away_goals"))),
            r_fmt(fmt_stat(h.get("home_shots")), "Tiros Totales", fmt_stat(h.get("away_shots"))),
            r_fmt(fmt_stat(h.get("home_shots_on_target")), "Tiros a Puerta", fmt_stat(h.get("away_shots_on_target"))),
            r_fmt(fmt_stat(h.get("home_corners")), "Tiros de Esquina", fmt_stat(h.get("away_corners"))),
            r_fmt(fmt_stat(h.get("home_fouls")), "Faltas", fmt_stat(h.get("away_fouls"))),
            r_fmt(fmt_stat(h.get("home_yellow_cards")), "Tarjetas Amarillas", fmt_stat(h.get("away_yellow_cards"))),
            r_fmt(fmt_stat(h.get("home_possession"), "pct"), "Posesion", fmt_stat(h.get("away_possession"), "pct")),
            sep_52_dash,
        ])

    tactics_lines = [
        "CANALES DE ATAQUE (PASES ULTIMO TERCIO)", sep_52,
        "   LOCAL    ZONA / PASILLO                  VISITANTE", sep_52_dash,
        r_fmt(f"{home_attack_channels['left_passes_completed']} ({home_attack_channels['left_pct']:.0f}%)" if home_attack_channels['left_pct'] is not None else "-", "Banda Izquierda", f"{away_attack_channels['left_passes_completed']} ({away_attack_channels['left_pct']:.0f}%)" if away_attack_channels['left_pct'] is not None else "-"),
        r_fmt(f"{home_attack_channels['center_passes_completed']} ({home_attack_channels['center_pct']:.0f}%)" if home_attack_channels['center_pct'] is not None else "-", "Pasillo Central", f"{away_attack_channels['center_passes_completed']} ({away_attack_channels['center_pct']:.0f}%)" if away_attack_channels['center_pct'] is not None else "-"),
        r_fmt(f"{home_attack_channels['right_passes_completed']} ({home_attack_channels['right_pct']:.0f}%)" if home_attack_channels['right_pct'] is not None else "-", "Banda Derecha", f"{away_attack_channels['right_passes_completed']} ({away_attack_channels['right_pct']:.0f}%)" if away_attack_channels['right_pct'] is not None else "-"),
        sep_52_dash,
        "   LOCAL    TIPOLOGIA DE REMATES            VISITANTE", sep_52_dash,
        r_fmt(str(home_shot_typology["open_play"]), "Jugada Abierta", str(away_shot_typology["open_play"])),
        r_fmt(str(home_shot_typology["set_piece"]), "Balon Parado", str(away_shot_typology["set_piece"])),
        r_fmt(str(home_shot_typology["counter_attack"]), "Contraataque", str(away_shot_typology["counter_attack"])),
        r_fmt(str(home_shot_typology["penalty"]), "Penalti", str(away_shot_typology["penalty"])),
    ]
    if home_shot_typology["other"] > 0 or away_shot_typology["other"] > 0:
        tactics_lines.append(
            r_fmt(str(home_shot_typology["other"]), "Otros", str(away_shot_typology["other"]))
        )
    tactics_lines.append(
        r_fmt(str(home_shot_typology["total"]), "Total Remates", str(away_shot_typology["total"]))
    )

    clipboard_text = "\n".join(team_lines + goals_lines + halves_lines + tactics_lines)

    home_players = _get_team_player_performances(cursor=cursor, match_id=match_id, team_id=home_id, is_home=True, opponent_score=int(match_row["away_score"] or 0))
    away_players = _get_team_player_performances(cursor=cursor, match_id=match_id, team_id=away_id, is_home=False, opponent_score=int(match_row["home_score"] or 0))
    home_player_text = _format_player_section_for_clipboard(home_players, home_name, "LOCAL", is_last=False)
    away_player_text = _format_player_section_for_clipboard(away_players, away_name, "VISITANTE", is_last=True)
    full_clipboard_text = f"{clipboard_text}\n{home_player_text}\n{away_player_text}"

    return {
        "match_id": match_id,
        "metadata": metadata,
        "attack_metrics": attack_metrics,
        "passing_metrics": passing_metrics,
        "defense_metrics": defense_metrics,
        "discipline_metrics": discipline_metrics,
        "clipboard_text": full_clipboard_text,
        "home_players": home_players,
        "away_players": away_players,
        "venue": venue,
        "referee": referee,
        "goals_chronology": goals_chronology,
        "card_incidents": card_incidents,
        "substitution_incidents": substitution_incidents,
        "game_state": game_state,
        "half_period_stats": half_period_stats,
        "home_attack_channels": home_attack_channels,
        "away_attack_channels": away_attack_channels,
        "home_shot_typology": home_shot_typology,
        "away_shot_typology": away_shot_typology,
        "fouls_source": fouls_source,
        "shots_source": shots_source,
    }


# Convenient alias
_build_sheet_03_datahub = build_match_sheet_03_datahub
