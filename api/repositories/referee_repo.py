import sqlite3
from typing import List, Optional, Dict, Any
from ..schemas.referee import RefereeSummary, RefereeMatchItem, RefereeDetailResponse, TeamRef, YellowCardsSplit

# Bayesian smoothing parameters for home cards percentage (Sesgo Local)
# Prior is derived from empirical Liga 1 data (~46.8% home cards proportion)
# Formula: (home_cards + BAYESIAN_PRIOR_HOME_CARDS) / (total_cards + BAYESIAN_PRIOR_WEIGHT) * 100.0
BAYESIAN_PRIOR_WEIGHT: float = 4.0  # Equivalent pseudo-sample of 4 total cards
BAYESIAN_PRIOR_HOME_CARDS: float = 1.87  # 4.0 * 0.468 = 1.872 expected home cards in Liga 1
MIN_MATCHES_BIAS_RANKING: int = 3  # Minimum matches directed to qualify for home bias ranking
ACTIVE_SEASON_ID: int = 88529


def _normalize_tournament(tournament: Optional[str]) -> Optional[str]:
    """Normalize tournament filter: None/''/'all' -> None, 'apertura'/'clausura' -> Title case."""
    if not tournament:
        return None
    cleaned = tournament.strip().lower()
    if cleaned in ("", "all"):
        return None
    if cleaned == "apertura":
        return "Apertura"
    if cleaned == "clausura":
        return "Clausura"
    return tournament.strip()


def get_referees_summary(
    db: sqlite3.Connection,
    season_id: Optional[int] = ACTIVE_SEASON_ID,
    tournament: Optional[str] = None,
    min_matches: int = 1,
    referee_id: Optional[int] = None,
) -> List[RefereeSummary]:
    """
    Aggregates cards, fouls, and penalties for each referee across played/finished matches.
    Avoids COALESCE(..., 0) on matches lacking match_period_stats rows so per-match averages
    are divided strictly by matches with recorded period stats (returning None when 0).
    """
    conditions = ["m.referee_id IS NOT NULL", "m.status = 'played'"]
    params: List[Any] = []

    if referee_id is not None:
        conditions.append("m.referee_id = ?")
        params.append(referee_id)

    if season_id is not None:
        conditions.append("m.season_id = ?")
        params.append(season_id)

    norm_tournament = _normalize_tournament(tournament)
    if norm_tournament:
        conditions.append("""
            (COALESCE(tmm.tournament, CASE WHEN strftime('%m', m.match_date) < '06' THEN 'Apertura' ELSE 'Clausura' END) = ?)
        """)
        params.append(norm_tournament)

    where_clause = " AND ".join(conditions)
    effective_min_matches = max(int(min_matches), 1)
    params.append(effective_min_matches)

    # Pre-aggregate match_period_stats per match without COALESCE(..., 0) so matches
    # lacking mps rows yield NULL and never dilute referee averages with artificial zeros.
    query = f"""
    WITH filtered_matches AS (
        SELECT DISTINCT
            m.match_id,
            m.referee_id,
            m.home_team_id,
            m.away_team_id
        FROM matches m
        LEFT JOIN team_match_metrics tmm ON m.match_id = tmm.match_id
        WHERE {where_clause}
    ),
    mps_all_agg AS (
        SELECT
            mps.match_id,
            SUM(mps.yellow_cards) AS match_yellows,
            SUM(mps.red_cards) AS match_reds,
            SUM(mps.fouls) AS match_fouls,
            SUM(
                CASE
                    WHEN mps.yellow_cards IS NOT NULL OR mps.red_cards IS NOT NULL
                    THEN COALESCE(mps.yellow_cards, 0) + COALESCE(mps.red_cards, 0)
                    ELSE NULL
                END
            ) AS total_cards,
            SUM(
                CASE
                    WHEN mps.team_id = fm.home_team_id AND (mps.yellow_cards IS NOT NULL OR mps.red_cards IS NOT NULL)
                    THEN COALESCE(mps.yellow_cards, 0) + COALESCE(mps.red_cards, 0)
                    WHEN mps.yellow_cards IS NOT NULL OR mps.red_cards IS NOT NULL
                    THEN 0
                    ELSE NULL
                END
            ) AS home_cards
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = 'ALL'
        GROUP BY mps.match_id
    ),
    mps_1t_agg AS (
        SELECT
            mps.match_id,
            SUM(
                CASE
                    WHEN mps.yellow_cards IS NOT NULL OR mps.red_cards IS NOT NULL
                    THEN COALESCE(mps.yellow_cards, 0) + COALESCE(mps.red_cards, 0)
                    ELSE NULL
                END
            ) AS total_cards_1t
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = '1ST'
        GROUP BY mps.match_id
    ),
    mps_2t_agg AS (
        SELECT
            mps.match_id,
            SUM(
                CASE
                    WHEN mps.yellow_cards IS NOT NULL OR mps.red_cards IS NOT NULL
                    THEN COALESCE(mps.yellow_cards, 0) + COALESCE(mps.red_cards, 0)
                    ELSE NULL
                END
            ) AS total_cards_2t
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = '2ND'
        GROUP BY mps.match_id
    ),
    match_discipline AS (
        SELECT
            fm.match_id,
            fm.referee_id,
            fm.home_team_id,
            ma.match_yellows,
            ma.match_reds,
            ma.match_fouls,
            ma.home_cards,
            ma.total_cards,
            m1.total_cards_1t,
            m2.total_cards_2t
        FROM filtered_matches fm
        LEFT JOIN mps_all_agg ma ON fm.match_id = ma.match_id
        LEFT JOIN mps_1t_agg m1 ON fm.match_id = m1.match_id
        LEFT JOIN mps_2t_agg m2 ON fm.match_id = m2.match_id
    ),
    match_penalties AS (
        SELECT 
            fm.match_id,
            COUNT(ps.shot_id) AS match_pens
        FROM filtered_matches fm
        JOIN player_shots ps ON fm.match_id = ps.match_id AND ps.situation = 'penalty'
        GROUP BY fm.match_id
    )
    SELECT 
        r.referee_id,
        r.name,
        r.slug,
        COALESCE(r.country, 'Peru') AS country,
        COUNT(md.match_id) AS matches_count,
        COUNT(md.total_cards) AS cards_matches_count,
        COUNT(md.match_yellows) AS yellows_matches_count,
        COUNT(md.match_reds) AS reds_matches_count,
        COUNT(md.total_cards_1t) AS cards_1t_matches_count,
        COUNT(md.total_cards_2t) AS cards_2t_matches_count,
        COUNT(md.match_fouls) AS fouls_matches_count,
        COALESCE(SUM(md.match_yellows), 0) AS yellow_cards_total,
        COALESCE(SUM(md.match_reds), 0) AS red_cards_total,
        COALESCE(SUM(md.total_cards), 0) AS total_cards_sum,
        COALESCE(SUM(md.total_cards_1t), 0) AS total_cards_1t_sum,
        COALESCE(SUM(md.total_cards_2t), 0) AS total_cards_2t_sum,
        COALESCE(SUM(mp.match_pens), 0) AS penalties_total,
        COALESCE(SUM(md.match_fouls), 0) AS fouls_total,
        COALESCE(SUM(CASE WHEN md.total_cards IS NOT NULL AND md.total_cards > 4.5 THEN 1 ELSE 0 END), 0) AS over_4_5_count,
        COALESCE(SUM(CASE WHEN md.total_cards_1t IS NOT NULL AND md.total_cards_1t > 1.5 THEN 1 ELSE 0 END), 0) AS over_1_5_1t_count,
        COALESCE(SUM(md.home_cards), 0) AS home_cards_sum
    FROM referees r
    JOIN match_discipline md ON r.referee_id = md.referee_id
    LEFT JOIN match_penalties mp ON md.match_id = mp.match_id
    GROUP BY r.referee_id, r.name, r.slug, r.country
    HAVING matches_count >= ?
    ORDER BY matches_count DESC, (CAST(total_cards_sum AS FLOAT) / NULLIF(cards_matches_count, 0)) DESC;
    """

    cursor = db.cursor()
    rows = cursor.execute(query, params).fetchall()

    results: List[RefereeSummary] = []
    for row in rows:
        (
            ref_id, name, slug, country,
            m_count, cards_m_count, yellows_m_count, reds_m_count,
            cards_1t_m_count, cards_2t_m_count, fouls_m_count,
            y_total, r_total, total_cards,
            cards_1t_sum, cards_2t_sum,
            pens_total, fouls_total,
            over_4_5_count, over_1_5_1t_count, home_cards_sum
        ) = row

        y_avg = round(y_total / yellows_m_count, 2) if yellows_m_count > 0 else None
        r_avg = round(r_total / reds_m_count, 2) if reds_m_count > 0 else None
        cards_avg = round(total_cards / cards_m_count, 2) if cards_m_count > 0 else None
        cards_1t_avg = round(cards_1t_sum / cards_1t_m_count, 1) if cards_1t_m_count > 0 else None
        cards_2t_avg = round(cards_2t_sum / cards_2t_m_count, 1) if cards_2t_m_count > 0 else None
        over_1_5_1t_pct = round((over_1_5_1t_count / cards_1t_m_count) * 100.0, 1) if cards_1t_m_count > 0 else None
        pens_avg = round(pens_total / m_count, 2) if m_count > 0 else None
        fouls_avg = round(fouls_total / fouls_m_count, 1) if fouls_m_count > 0 else None
        over_4_5_pct = round((over_4_5_count / cards_m_count) * 100.0, 1) if cards_m_count > 0 else None
        # Bayesian smoothing toward empirical Liga 1 home cards proportion (~46.8%);
        # preserve None when no match has recorded card stats (stats_matches_count == 0).
        home_cards_pct = (
            round(((home_cards_sum + BAYESIAN_PRIOR_HOME_CARDS) / (total_cards + BAYESIAN_PRIOR_WEIGHT)) * 100.0, 1)
            if cards_m_count > 0
            else None
        )
        is_sufficient = (m_count >= MIN_MATCHES_BIAS_RANKING)
        sample_label = "Suficiente" if is_sufficient else "Muestra en construcción"

        results.append(
            RefereeSummary(
                referee_id=ref_id,
                name=name,
                slug=slug,
                country=country,
                category="FIFA / CONAR",
                matches_count=m_count,
                stats_matches_count=cards_m_count,
                stats_1t_matches_count=cards_1t_m_count,
                yellow_cards_total=y_total,
                yellow_cards_avg=y_avg,
                red_cards_total=r_total,
                red_cards_avg=r_avg,
                cards_avg=cards_avg,
                cards_1t_avg=cards_1t_avg,
                cards_2t_avg=cards_2t_avg,
                over_1_5_cards_1t_pct=over_1_5_1t_pct,
                over_1_5_cards_1t_count=over_1_5_1t_count,
                penalties_total=pens_total,
                penalties_avg=pens_avg,
                fouls_avg=fouls_avg,
                over_4_5_cards_pct=over_4_5_pct,
                home_cards_pct=home_cards_pct,
                sample_label=sample_label,
                is_sample_sufficient=is_sufficient
            )
        )

    return results


def get_referee_matches(
    db: sqlite3.Connection,
    referee_id: int,
    limit: Optional[int] = None,
    season_id: Optional[int] = None,
    tournament: Optional[str] = None,
) -> List[RefereeMatchItem]:
    """
    Retrieves match history for a specific referee ordered by date DESC.
    Includes 1T / 2T yellow cards breakdown, red cards, fouls, and penalties.
    Preserves None on matches lacking match_period_stats rows.
    """
    limit_clause = f"LIMIT {int(limit)}" if limit is not None and limit > 0 else ""

    conditions = ["m.referee_id = ?", "m.status = 'played'"]
    params: List[Any] = [referee_id]

    if season_id is not None:
        conditions.append("m.season_id = ?")
        params.append(season_id)

    tourn_expr = (
        "COALESCE("
        "(SELECT tmm.tournament FROM team_match_metrics tmm WHERE tmm.match_id = m.match_id LIMIT 1), "
        "CASE WHEN strftime('%m', m.match_date) < '06' THEN 'Apertura' ELSE 'Clausura' END"
        ")"
    )
    norm_tournament = _normalize_tournament(tournament)
    if norm_tournament:
        conditions.append(f"{tourn_expr} = ?")
        params.append(norm_tournament)

    where_clause = " AND ".join(conditions)

    query = f"""
    WITH filtered_matches AS (
        SELECT
            m.match_id,
            m.match_date,
            m.round,
            {tourn_expr} AS tournament,
            m.home_score,
            m.away_score,
            m.home_team_id,
            m.away_team_id
        FROM matches m
        WHERE {where_clause}
        ORDER BY m.match_date DESC
        {limit_clause}
    ),
    mps_all AS (
        SELECT mps.match_id, SUM(mps.yellow_cards) AS yellows, SUM(mps.red_cards) AS reds, SUM(mps.fouls) AS fouls
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = 'ALL'
        GROUP BY mps.match_id
    ),
    mps_1t AS (
        SELECT mps.match_id, SUM(mps.yellow_cards) AS yellows
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = '1ST'
        GROUP BY mps.match_id
    ),
    mps_2t AS (
        SELECT mps.match_id, SUM(mps.yellow_cards) AS yellows
        FROM filtered_matches fm
        JOIN match_period_stats mps ON fm.match_id = mps.match_id AND mps.period = '2ND'
        GROUP BY mps.match_id
    ),
    pens AS (
        SELECT ps.match_id, COUNT(*) AS penalties
        FROM filtered_matches fm
        JOIN player_shots ps ON fm.match_id = ps.match_id AND ps.situation = 'penalty'
        GROUP BY ps.match_id
    )
    SELECT
        fm.match_id,
        fm.match_date,
        fm.round,
        fm.tournament,
        fm.home_score,
        fm.away_score,
        ht.team_id AS home_id,
        ht.name AS home_name,
        ht.short_name AS home_short_name,
        ht.logo_url AS home_logo,
        at.team_id AS away_id,
        at.name AS away_name,
        at.short_name AS away_short_name,
        at.logo_url AS away_logo,
        mps_all.yellows AS yellows_all,
        mps_1t.yellows AS yellows_1t,
        mps_2t.yellows AS yellows_2t,
        mps_all.reds AS reds_all,
        mps_all.fouls AS fouls_all,
        COALESCE(pens.penalties, 0) AS penalties
    FROM filtered_matches fm
    JOIN teams ht ON fm.home_team_id = ht.team_id
    JOIN teams at ON fm.away_team_id = at.team_id
    LEFT JOIN mps_all ON fm.match_id = mps_all.match_id
    LEFT JOIN mps_1t ON fm.match_id = mps_1t.match_id
    LEFT JOIN mps_2t ON fm.match_id = mps_2t.match_id
    LEFT JOIN pens ON fm.match_id = pens.match_id
    ORDER BY fm.match_date DESC;
    """

    cursor = db.cursor()
    rows = cursor.execute(query, tuple(params)).fetchall()

    match_items: List[RefereeMatchItem] = []
    for row in rows:
        (
            m_id, m_date, m_round, tourn, h_score, a_score,
            h_id, h_name, h_short, h_logo,
            a_id, a_name, a_short, a_logo,
            y_all, y_1t, y_2t, r_all, fouls_all, pens_count
        ) = row

        if y_all is not None and r_all is not None:
            total_cards = y_all + r_all
            over_4_5: Optional[bool] = total_cards > 4.5
        else:
            over_4_5 = None

        yellow_split = (
            YellowCardsSplit(
                total=y_all,
                first_half=y_1t,
                second_half=y_2t,
            )
            if y_all is not None
            else None
        )

        match_items.append(
            RefereeMatchItem(
                match_id=m_id,
                date=m_date,
                tournament=tourn,
                round=m_round,
                home_team=TeamRef(id=h_id, name=h_name, short_name=h_short, logo_url=h_logo),
                away_team=TeamRef(id=a_id, name=a_name, short_name=a_short, logo_url=a_logo),
                home_score=h_score,
                away_score=a_score,
                yellow_cards=y_all,
                yellow_cards_split=yellow_split,
                red_cards=r_all,
                fouls=fouls_all,
                penalties=pens_count,
                over_4_5_cards=over_4_5,
            )
        )

    return match_items


def get_referee_detail(
    db: sqlite3.Connection,
    referee_id: int,
    limit: Optional[int] = 5,
    tournament: Optional[str] = None,
    scope: str = "season",
) -> Optional[RefereeDetailResponse]:
    """
    Returns full profile and recent match history for a referee, scoped by
    `scope` ('season' -> season_id=88529 by default, or 'all') and optional `tournament`.
    """
    effective_season_id = ACTIVE_SEASON_ID if (scope or "season").strip().lower() == "season" else None
    norm_tournament = _normalize_tournament(tournament)

    summaries = get_referees_summary(
        db,
        season_id=effective_season_id,
        tournament=norm_tournament,
        min_matches=1,
        referee_id=referee_id,
    )
    ref_summary = summaries[0] if summaries else None

    if not ref_summary:
        # Check if referee exists in referees table even with 0 matches in requested scope/tournament
        row = db.execute("SELECT referee_id, name, slug, country FROM referees WHERE referee_id = ?", (referee_id,)).fetchone()
        if not row:
            return None
        ref_summary = RefereeSummary(
            referee_id=row[0],
            name=row[1],
            slug=row[2],
            country=row[3] or "Peru",
            category="FIFA / CONAR",
            matches_count=0,
            stats_matches_count=0,
            stats_1t_matches_count=0,
            yellow_cards_total=0,
            yellow_cards_avg=None,
            red_cards_total=0,
            red_cards_avg=None,
            cards_avg=None,
            cards_1t_avg=None,
            cards_2t_avg=None,
            over_1_5_cards_1t_pct=None,
            over_1_5_cards_1t_count=0,
            penalties_total=0,
            penalties_avg=None,
            fouls_avg=None,
            over_4_5_cards_pct=None,
            home_cards_pct=None,
            sample_label="Muestra en construcción",
            is_sample_sufficient=False
        )

    total_matches = ref_summary.matches_count
    matches = get_referee_matches(
        db,
        referee_id=referee_id,
        limit=limit,
        season_id=effective_season_id,
        tournament=norm_tournament,
    )

    return RefereeDetailResponse(
        referee=ref_summary,
        recent_matches=matches,
        total_matches=total_matches
    )
