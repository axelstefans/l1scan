import type {
  MostUsedXIResponse,
  TeamFlashscoreSummaryResponse,
  TeamPeriodMetricsResponse,
} from '../api';
import {
  calcRoundedPct,
  formatFoulsNetBalance,
  formatNullableFixed,
  formatPlayerDiscipline,
} from './reportFormatters';
import type {
  DisciplineReport,
  FlashscoreAdvancedReport,
  MostUsedXIReportPlayer,
  PeriodDynamicsReport,
  SetPiecesReport,
} from './reportTypes';

/** Prepares Section 3 (Set Pieces, Corners, Penalties, Crosses) report state. */
export function prepareSetPiecesReport(
  matchesPlayed: number,
  periodMetricsData?: TeamPeriodMetricsResponse,
  flashscoreSummary?: TeamFlashscoreSummaryResponse,
  perspective: 'for' | 'against' = 'for'
): SetPiecesReport {
  const isAgainst = perspective === 'against';
  const cornerStats = periodMetricsData?.corner_stats;
  const o85 = cornerStats?.over_8_5_corners;
  const o95 = cornerStats?.over_9_5_corners;
  const o45Conceded = cornerStats?.corners_conceded_over_4_5;
  const hasFsMatches = !isAgainst && Boolean(flashscoreSummary && flashscoreSummary.matches_analyzed > 0);
  const pAll = flashscoreSummary?.periods?.ALL;

  const pct45Conceded =
    cornerStats?.corners_conceded_over_4_5_pct ??
    periodMetricsData?.corners_conceded_over_4_5_pct ??
    calcRoundedPct(o45Conceded?.count, o45Conceded?.total);

  const o45ForPct =
    periodMetricsData?.over_4_5_corners_for_pct ??
    cornerStats?.over_4_5_corners_for_pct ??
    calcRoundedPct(
      cornerStats?.over_4_5_corners_for?.count,
      cornerStats?.over_4_5_corners_for?.total
    );

  const o55ForPct =
    periodMetricsData?.over_5_5_corners_for_pct ??
    cornerStats?.over_5_5_corners_for_pct ??
    calcRoundedPct(
      cornerStats?.over_5_5_corners_for?.count,
      cornerStats?.over_5_5_corners_for?.total
    );

  const spGoals = periodMetricsData?.set_pieces?.set_piece_goals ?? 0;
  const spGoalsConceded = periodMetricsData?.set_pieces?.set_piece_goals_conceded ?? 0;
  const spGoalsScoredAvg =
    periodMetricsData?.set_pieces?.set_piece_goals_per_match ??
    (matchesPlayed > 0 ? spGoals / matchesPlayed : null);
  const spGoalsConcededAvg =
    periodMetricsData?.set_pieces?.set_piece_goals_conceded_per_match ??
    (matchesPlayed > 0 ? spGoalsConceded / matchesPlayed : null);

  return {
    cornersForAvg: cornerStats?.corners_for_avg ?? null,
    cornersAgainstAvg: cornerStats?.corners_against_avg ?? null,
    cornersTotalAvg: cornerStats?.corners_total_avg ?? null,
    over45CornersForPct: o45ForPct,
    over45CornersForCount:
      periodMetricsData?.over_4_5_corners_for_count ??
      cornerStats?.over_4_5_corners_for_count ??
      cornerStats?.over_4_5_corners_for?.count ??
      0,
    over45CornersForTotal: cornerStats?.over_4_5_corners_for?.total ?? matchesPlayed,
    over55CornersForPct: o55ForPct,
    over55CornersForCount:
      periodMetricsData?.over_5_5_corners_for_count ??
      cornerStats?.over_5_5_corners_for_count ??
      cornerStats?.over_5_5_corners_for?.count ??
      0,
    over55CornersForTotal: cornerStats?.over_5_5_corners_for?.total ?? matchesPlayed,
    over85CornersPct: calcRoundedPct(o85?.count, o85?.total),
    over85CornersCount: o85?.count ?? 0,
    over85CornersTotal: o85?.total ?? 0,
    over95CornersPct: calcRoundedPct(o95?.count, o95?.total),
    over95CornersCount: o95?.count ?? 0,
    over95CornersTotal: o95?.total ?? 0,
    concededOver45Pct: pct45Conceded,
    concededOver45Count:
      o45Conceded?.count ?? cornerStats?.corners_conceded_over_4_5_count ?? 0,
    concededOver45Total: o45Conceded?.total ?? matchesPlayed,
    penaltiesAwarded:
      periodMetricsData?.penalties_awarded ?? periodMetricsData?.set_pieces?.penalties_awarded ?? 0,
    penaltiesScored:
      periodMetricsData?.penalties_scored ?? periodMetricsData?.set_pieces?.penalties_scored ?? 0,
    penaltiesConceded:
      periodMetricsData?.penalties_conceded ?? periodMetricsData?.set_pieces?.penalties_conceded ?? 0,
    setPieceGoals: spGoals,
    setPieceGoalsAvg: spGoalsScoredAvg,
    cornerGoals: periodMetricsData?.set_pieces?.corner_goals ?? 0,
    setPieceGoalsConceded: spGoalsConceded,
    setPieceGoalsConcededAvg: spGoalsConcededAvg,
    cornerGoalsConceded: periodMetricsData?.set_pieces?.corner_goals_conceded ?? 0,
    crossesAvailable: hasFsMatches,
    avgCrossesTotal: pAll?.avg_crosses_total ?? null,
    avgCrossesCompleted: pAll?.avg_crosses_completed ?? null,
    crossAccuracyPct: pAll?.cross_accuracy_pct ?? null,
    headedGoals: pAll?.total_headed_goals ?? null,
  };
}

/** Prepares Section 4 (Period Dynamics & Game States) report state. */
export function preparePeriodDynamicsReport(
  matchesPlayed: number,
  periodMetricsData?: TeamPeriodMetricsResponse
): PeriodDynamicsReport {
  const cornerStats = periodMetricsData?.corner_stats;
  const splits = periodMetricsData?.time_splits;
  const periods = periodMetricsData?.periods;
  const dynamics = periodMetricsData?.match_dynamics;

  const htWon = dynamics?.ht_won?.count ?? 0;
  const htTotal = dynamics?.ht_won?.total ?? 0;
  const btts = dynamics?.btts;
  const scored1st = dynamics?.scored_first;
  const conceded1st = dynamics?.conceded_first;
  const cleanSheets = dynamics?.clean_sheets;
  const failedToScore = dynamics?.failed_to_score;
  const earlyConceded = dynamics?.conceded_early_0_20;

  const ck1tVal =
    periodMetricsData?.corners_1t_avg ?? cornerStats?.corners_1t_avg ?? splits?.corners_1t_avg;
  const ck2tVal =
    periodMetricsData?.corners_2t_avg ?? cornerStats?.corners_2t_avg ?? splits?.corners_2t_avg;

  return {
    goals1T: splits?.goals_1t ?? '—',
    goals2T: splits?.goals_2t ?? '—',
    pctGoals2T: splits?.pct_goals_2t ?? null,
    xg1T: formatNullableFixed(periods?.['1ST']?.avg_xg, 2),
    xg2T: formatNullableFixed(periods?.['2ND']?.avg_xg, 2),
    corners1T: formatNullableFixed(ck1tVal, 1),
    corners2T: formatNullableFixed(ck2tVal, 1),
    peakScoringInterval:
      (periodMetricsData?.goal_distribution?.peak_goals ?? 0) > 0 && splits?.peak_scoring_interval
        ? splits.peak_scoring_interval
        : '—',
    bttsPct: calcRoundedPct(btts?.count, btts?.total),
    bttsCount: btts?.count ?? 0,
    bttsTotal: btts?.total ?? 0,
    cleanSheetsCount: cleanSheets?.count ?? 0,
    cleanSheetsTotal: cleanSheets?.total ?? htTotal,
    cleanSheetsPct:
      dynamics?.clean_sheets_pct ?? calcRoundedPct(cleanSheets?.count, cleanSheets?.total),
    failedToScoreCount: failedToScore?.count ?? 0,
    failedToScoreTotal: failedToScore?.total ?? htTotal,
    failedToScorePct:
      dynamics?.failed_to_score_pct ?? calcRoundedPct(failedToScore?.count, failedToScore?.total),
    earlyConcededCount: earlyConceded?.count ?? 0,
    earlyConcededTotal: earlyConceded?.total ?? htTotal,
    earlyConcededPct:
      dynamics?.conceded_early_0_20_pct ??
      calcRoundedPct(earlyConceded?.count, earlyConceded?.total),
    htWon,
    htDrawn: dynamics?.ht_drawn?.count ?? 0,
    htLost: dynamics?.ht_lost?.count ?? 0,
    htTotal: htTotal || matchesPlayed,
    scored1stCount: scored1st?.count ?? 0,
    scored1stTotal: scored1st?.total ?? 0,
    scored1stPct: calcRoundedPct(scored1st?.count, scored1st?.total),
    scored1stRecord: scored1st && scored1st.total > 0 && scored1st.record ? scored1st.record : '—',
    conceded1stCount: conceded1st?.count ?? 0,
    conceded1stTotal: conceded1st?.total ?? 0,
    conceded1stPct: calcRoundedPct(conceded1st?.count, conceded1st?.total),
    conceded1stRecord:
      conceded1st && conceded1st.total > 0 && conceded1st.record ? conceded1st.record : '—',
  };
}

/** Prepares Section 5 (Discipline & Fouls) report state. */
export function prepareDisciplineReport(
  matchesPlayed: number,
  periodMetricsData?: TeamPeriodMetricsResponse
): DisciplineReport {
  const disc = periodMetricsData?.discipline_stats;
  const cardsTotalAvg = disc?.cards_for_avg ?? null;
  const redsAvg = disc?.red_cards_avg ?? null;
  const yellowsAvg =
    cardsTotalAvg != null && redsAvg != null ? Math.max(0, cardsTotalAvg - redsAvg) : null;
  const o35Cards = disc?.over_3_5_cards;
  const o45Cards = disc?.over_4_5_cards;
  const foulsCommittedAvg = disc?.fouls_committed_avg ?? null;
  const foulsDrawnAvg = disc?.fouls_drawn_avg ?? null;
  const foulsDiff =
    foulsCommittedAvg != null && foulsDrawnAvg != null
      ? foulsCommittedAvg - foulsDrawnAvg
      : null;

  return {
    yellowsAvg,
    redsAvg,
    cardsTotalAvg,
    cardsForcedAvg: disc?.cards_forced_avg ?? null,
    cardsMatchTotalAvg: disc?.cards_match_total_avg ?? null,
    redCardsTotal: disc?.red_cards_total ?? 0,
    redCardsAvg: redsAvg,
    cards2hPct: disc?.cards_2h_pct != null ? disc.cards_2h_pct : '—',
    over35CardsPct: calcRoundedPct(o35Cards?.count, o35Cards?.total),
    over35CardsCount: o35Cards?.count ?? 0,
    over35CardsTotal: o35Cards?.total ?? 0,
    over45CardsPct:
      periodMetricsData?.over_4_5_cards_pct ??
      disc?.over_4_5_cards_pct ??
      calcRoundedPct(o45Cards?.count, o45Cards?.total),
    over45CardsCount:
      periodMetricsData?.over_4_5_cards_count ??
      disc?.over_4_5_cards_count ??
      o45Cards?.count ??
      0,
    over45CardsTotal: o45Cards?.total ?? matchesPlayed,
    foulsCommittedAvg,
    foulsDrawnAvg,
    foulsNetStr: formatFoulsNetBalance(foulsDiff),
  };
}

/** Maps Most Used Starting XI rows for Section 6. */
export function prepareMostUsedXIPlayers(
  mostUsedXIData?: MostUsedXIResponse
): MostUsedXIReportPlayer[] {
  return (mostUsedXIData?.players || []).map((p) => {
    const slot = p.slot || '—';
    const isGK = slot === 'GK' || slot === 'G' || p.position_group === 'Goalkeeper';
    const rawYc = p.yellow_cards ?? null;
    const rawRc = p.red_cards ?? null;
    const { isEnCapilla, disciplineStr } = formatPlayerDiscipline(rawYc, rawRc);
    const setPieceRoles = p.set_piece_roles || [];

    return {
      slot,
      name: p.name || 'Desconocido',
      minutesSharePct: Math.round(p.minutes_share || p.minutes_pct || 0),
      age: p.age ?? '—',
      starts: p.starts ?? p.appearances ?? '—',
      ga: isGK ? '—' : p.g_plus_a ?? p.goals + p.assists,
      xg: isGK ? '—' : formatNullableFixed(p.xg, 2),
      shotsP90: isGK ? '—' : formatNullableFixed(p.shots_p90, 1),
      foulsP90: isGK ? '—' : formatNullableFixed(p.fouls_p90, 1),
      yellowCards: rawYc,
      redCards: rawRc,
      isEnCapilla,
      disciplineStr,
      setPieceRoles,
      setPieceRolesStr: setPieceRoles.length > 0 ? setPieceRoles.join(', ') : '—',
      isGK,
      saves: p.saves ?? null,
      savesP90: p.saves_p90 ?? null,
    };
  });
}

/** Maps Flashscore advanced goalkeeper & territorial metrics for Section 7. */
export function prepareFlashscoreReport(
  flashscoreSummary?: TeamFlashscoreSummaryResponse
): FlashscoreAdvancedReport | undefined {
  if (!flashscoreSummary || flashscoreSummary.matches_analyzed <= 0) {
    return undefined;
  }

  const pAll = flashscoreSummary.periods?.ALL ?? null;
  const p1T = flashscoreSummary.periods?.['1T'] ?? null;
  const p2T = flashscoreSummary.periods?.['2T'] ?? null;
  const gk = flashscoreSummary.goalkeeper_efficiency;

  const bigScored = pAll?.total_big_chances_scored ?? null;
  const bigMissed = pAll?.total_big_chances_missed ?? null;
  const bigTotal =
    pAll?.total_big_chances ??
    (bigScored != null && bigMissed != null ? bigScored + bigMissed : null);
  const bigConvPct =
    pAll?.big_chances_conversion_pct != null
      ? pAll.big_chances_conversion_pct
      : bigTotal != null && bigTotal > 0 && bigScored != null
      ? (bigScored * 100.0) / bigTotal
      : null;

  const avgXgot = pAll?.avg_xgot ?? null;
  const avgXg = pAll?.avg_xg ?? null;
  const xgFav1T = p1T?.avg_xg ?? null;
  const xgCon1T = p1T?.avg_xg_conceded ?? null;
  const xgFav2T = p2T?.avg_xg ?? null;
  const xgCon2T = p2T?.avg_xg_conceded ?? null;

  return {
    available: true,
    avgTouchesBox: pAll?.avg_touches_in_box ?? null,
    touches1T: p1T?.avg_touches_in_box ?? null,
    touches2T: p2T?.avg_touches_in_box ?? null,
    avgXgot,
    avgXg,
    deltaXgotXg: avgXgot != null && avgXg != null ? avgXgot - avgXg : null,
    avgP3: pAll?.avg_passes_final_third_completed ?? null,
    p3_1T: p1T?.avg_passes_final_third_completed ?? null,
    p3_2T: p2T?.avg_passes_final_third_completed ?? null,
    bigScored,
    bigMissed,
    bigTotal,
    bigConvPct,
    goalsPrevented: gk?.goals_prevented ?? null,
    preventedPerMatch: gk?.prevented_per_match ?? null,
    xgotFaced: gk?.xgot_faced ?? null,
    goalsConceded: gk?.goals_conceded ?? null,
    netXg1T: xgFav1T != null && xgCon1T != null ? xgFav1T - xgCon1T : null,
    xgFav1T,
    xgCon1T,
    netXg2T: xgFav2T != null && xgCon2T != null ? xgFav2T - xgCon2T : null,
    xgFav2T,
    xgCon2T,
    possession1T: p1T?.avg_possession ?? null,
    possession2T: p2T?.avg_possession ?? null,
  };
}
