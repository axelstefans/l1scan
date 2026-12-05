import {
  MatchSheet03DataHubResponse,
  PlayerMatchPerformance,
  CardIncident,
  DataHubMetricRow,
  GoalIncident,
} from '../../services/api';

/**
 * Truncates or formats long player names for fixed-width text export.
 */
function formatPlayerName(name: string, maxLen: number = 20): string {
  if (!name) return 'N/A';
  if (name.length <= maxLen) return name;
  const parts = name.trim().split(/\s+/);
  if (parts.length > 1) {
    const abbr = `${parts[0][0]}. ${parts.slice(1).join(' ')}`;
    if (abbr.length <= maxLen) return abbr;
    return abbr.slice(0, maxLen - 1) + '…';
  }
  return name.slice(0, maxLen - 1) + '…';
}

/**
 * Standardizes card labels for plain text export.
 */
function getCardLabel(cardType: string, isEs: boolean): string {
  const ct = (cardType || '').toLowerCase();
  if (ct.includes('red') || ct === 'red' || ct === 'yellowred' || ct === 'secondyellow') {
    return isEs ? 'ROJA' : 'RED';
  }
  return isEs ? 'AMARILLA' : 'YELLOW';
}

/**
 * Helper to extract metric values from DataHubMetricRow lists.
 */
function getMetricRow(metrics: DataHubMetricRow[] = [], key: string): DataHubMetricRow | undefined {
  return metrics.find((m) => m.key === key);
}

/**
 * Sanitizes numeric or string values into clean display strings, replacing
 * empty, null, undefined or non-finite values with "—".
 */
function sanitizeDisplay(
  val: number | string | null | undefined,
  fallback: string = '—'
): string {
  if (val === null || val === undefined || val === '' || val === '-' || val === 'N/A') {
    return fallback;
  }
  if (typeof val === 'number') {
    if (!Number.isFinite(val)) return fallback;
    return String(val);
  }
  const trimmed = String(val).trim();
  if (trimmed === '' || trimmed.toLowerCase() === 'null') return fallback;
  return trimmed;
}

function toFiniteNumber(val: number | string | null | undefined): number | null {
  if (val === null || val === undefined) return null;
  if (typeof val === 'number') return Number.isFinite(val) ? val : null;
  const match = val.trim().match(/^([-+]?\d+(?:\.\d+)?)/);
  if (!match) return null;
  const parsed = parseFloat(match[1]);
  return Number.isFinite(parsed) ? parsed : null;
}

function sumPlayerStat(
  players: PlayerMatchPerformance[],
  getter: (p: PlayerMatchPerformance) => number | null | undefined
): number | null {
  let total = 0;
  let hasAny = false;
  for (const p of players) {
    const val = getter(p);
    if (val != null && Number.isFinite(val)) {
      total += val;
      hasAny = true;
    }
  }
  return hasAny ? total : null;
}

function getPeriodRank(period?: string | null, fallbackMinute?: number): number {
  const p = (period || '').trim().toUpperCase();
  if (p === '1T' || p === '1ST') return 1;
  if (p === '2T' || p === '2ND') return 2;
  if (fallbackMinute != null) return fallbackMinute <= 45 ? 1 : 2;
  return 3;
}

function isFirstHalfGoal(g: GoalIncident): boolean {
  const p = (g.period || '').trim().toUpperCase();
  if (p === '1T' || p === '1ST') return true;
  if (p === '2T' || p === '2ND') return false;
  return g.minute <= 45;
}

function formatSubMinute(minute: number, extraMinute?: number | null): string {
  return extraMinute != null && Number.isFinite(extraMinute) && extraMinute > 0
    ? `${minute}+${extraMinute}'`
    : `${minute}'`;
}

/**
 * Formats an individual player row with all performance columns,
 * including FAL/REC (fouls / was_fouled) and TAR (🟨 37' / 🟥 82').
 */
function formatPlayerRow(
  p: PlayerMatchPerformance,
  cardIncidents: CardIncident[] = [],
  isEs: boolean = true
): string {
  const dor = p.jersey_number != null ? String(p.jersey_number) : '—';
  const name = formatPlayerName(p.name || 'N/A', 20);
  const pos = (p.position || 'N/A').trim().slice(0, 3);
  const mins = p.minutes_played != null && Number.isFinite(p.minutes_played) ? `${p.minutes_played}'` : '—';
  const rat = p.sofascore_rating != null && Number.isFinite(p.sofascore_rating) ? p.sofascore_rating.toFixed(1) : '—';
  const g = p.goals != null && Number.isFinite(p.goals) ? String(p.goals) : '—';
  const a = p.assists != null && Number.isFinite(p.assists) ? String(p.assists) : '—';
  const xg = p.calculated_xg != null && Number.isFinite(p.calculated_xg) ? p.calculated_xg.toFixed(2) : '—';

  // Tiros: tot(sot)
  const tot = p.total_shots;
  const sot = p.shots_on_target;
  let sh = '—';
  if (tot === 0) {
    sh = '0';
  } else if (tot != null && Number.isFinite(tot) && tot > 0) {
    sh = sot != null && Number.isFinite(sot) ? `${tot}(${sot})` : `${tot}(—)`;
  }

  // Pases: comp (pct%)
  const pComp = p.passes_completed != null && Number.isFinite(p.passes_completed) ? p.passes_completed : null;
  const pTot = p.passes_total != null && Number.isFinite(p.passes_total) ? p.passes_total : null;
  const pct = p.accurate_passes_pct;
  let pas = '—';
  if (pTot != null && pTot > 0 && pComp != null && pComp > 0) {
    const pctVal = pct != null && Number.isFinite(pct) ? Math.round(pct) : Math.round((pComp * 100) / pTot);
    pas = `${pComp} (${pctVal}%)`;
  } else if (pTot != null && pTot > 0 && pComp === 0) {
    pas = '0 (0%)';
  } else if (pComp != null && pComp > 0) {
    pas = String(pComp);
  }

  // Recuperaciones / Entradas
  const recValid = p.recoveries != null && Number.isFinite(p.recoveries);
  const tklValid = p.tackles != null && Number.isFinite(p.tackles);
  const recEnt = !recValid && !tklValid ? '—' : `${recValid ? p.recoveries : '—'}/${tklValid ? p.tackles : '—'}`;

  // Faltas cometidas / Faltas recibidas (FAL/REC)
  const fValid = p.fouls != null && Number.isFinite(p.fouls);
  const wfValid = p.was_fouled != null && Number.isFinite(p.was_fouled);
  const falRec = !fValid && !wfValid ? '—' : `${fValid ? p.fouls : '—'}/${wfValid ? p.was_fouled : '—'}`;

  // Distintivo de tarjetas recibidas en el partido (TAR)
  const playerCards = cardIncidents.filter((c) => c.player_id === p.player_id);
  let tar = '—';
  if (playerCards.length > 0) {
    tar = playerCards
      .map((c) => {
        const isRed = (c.card_type || '').toLowerCase().includes('red');
        const icon = isRed ? '🟥' : '🟨';
        const m = c.minute_display || (c.extra_minute ? `${c.minute}+${c.extra_minute}'` : `${c.minute}'`);
        return `${icon} ${m}`;
      })
      .join(' ');
  }

  // Sufijo si es portero
  const isGk = pos.toUpperCase().includes('GK') || pos.toUpperCase() === 'G';
  let gkSuffix = '';
  if (isGk) {
    const s = p.saves;
    if (s == null || !Number.isFinite(s)) {
      gkSuffix = isEs ? '  [— Paradas]' : '  [— Saves]';
    } else if (s === 1) {
      gkSuffix = isEs ? '  [1 Parada]' : '  [1 Save]';
    } else {
      gkSuffix = isEs ? `  [${s} Paradas]` : `  [${s} Saves]`;
    }
  }

  return (
    `${dor.padStart(3, ' ')}  ` +
    `${name.padEnd(20, ' ')}  ` +
    `${pos.padEnd(3, ' ')}  ` +
    `${mins.padStart(4, ' ')}  ` +
    `${rat.padStart(4, ' ')}  ` +
    `${g.padStart(2, ' ')}  ` +
    `${a.padStart(2, ' ')}  ` +
    `${xg.padStart(5, ' ')}  ` +
    `${sh.padStart(5, ' ')}  ` +
    `${pas.padStart(9, ' ')}  ` +
    `${recEnt.padStart(7, ' ')}  ` +
    `${falRec.padStart(7, ' ')}  ` +
    `${tar}` +
    `${gkSuffix}`
  );
}

/**
 * Formats a player table section (starters + substitutes) for a team.
 */
function formatTeamPlayerSection(
  players: PlayerMatchPerformance[],
  teamName: string,
  roleLabel: string,
  cardIncidents: CardIncident[] = [],
  isEs: boolean = true
): string[] {
  const sep92 = '='.repeat(92);
  const header = `DOR  JUGADOR               POS   MIN   RAT   G   A     xG  TIROS   PASES(%)  REC/ENT  FAL/REC  TAR`;

  const starters = players.filter((p) => !p.was_substitute);
  const subs = players.filter((p) => p.was_substitute);

  const lines: string[] = [
    sep92,
    `${isEs ? 'RENDIMIENTO INDIVIDUAL' : 'INDIVIDUAL PERFORMANCE'}: ${teamName.toUpperCase()} (${roleLabel})`,
    sep92,
    isEs ? 'TITULARES' : 'STARTERS',
    header,
  ];

  for (const p of starters) {
    lines.push(formatPlayerRow(p, cardIncidents, isEs));
  }

  lines.push(isEs ? 'SUPLENTES CON MINUTOS' : 'SUBSTITUTES WITH MINUTES');
  if (subs.length === 0) {
    lines.push(isEs ? '(Sin sustituciones registradas)' : '(No substitutions recorded)');
  } else {
    for (const p of subs) {
      lines.push(formatPlayerRow(p, cardIncidents, isEs));
      if (p.subbed_in_minute != null && Number.isFinite(p.subbed_in_minute)) {
        const minStr = formatSubMinute(p.subbed_in_minute, p.subbed_in_extra_minute);
        const rep = p.replaced_player_name
          ? (isEs ? ` por ${p.replaced_player_name}` : ` for ${p.replaced_player_name}`)
          : '';
        lines.push(`     (${isEs ? 'Entró al' : 'Subbed in at'} ${minStr}${rep})`);
      } else if (p.replaced_player_name) {
        lines.push(`     (${isEs ? 'Entró por' : 'Subbed in for'} ${p.replaced_player_name})`);
      }
    }
  }

  return lines;
}

/**
 * Main generator for the plain text export ("Copy statistics") on Sheet 03.
 * Implements strict mathematical aggregation with mandatory fallbacks based
 * on in-memory player statistics and eliminates phantom zeros.
 */
export function formatMatchReportText(
  data: MatchSheet03DataHubResponse,
  isEs: boolean = true
): string {
  const { metadata, home_players = [], away_players = [] } = data;
  const homeTeam = metadata.home_team;
  const awayTeam = metadata.away_team;
  const homeName = homeTeam.name;
  const awayName = awayTeam.name;
  const homeScore = homeTeam.score != null ? String(homeTeam.score) : '—';
  const awayScore = awayTeam.score != null ? String(awayTeam.score) : '—';

  const sep52 = '='.repeat(52);
  const sep52Dash = '-'.repeat(52);
  const rFmt = (
    h: string | number | null | undefined,
    lbl: string,
    a: string | number | null | undefined
  ) =>
    `${(h == null ? '—' : String(h)).padStart(8, ' ')}    ${lbl.padEnd(28, ' ')}    ${(a == null ? '—' : String(a)).padStart(8, ' ')}`;

  // 0. AGREGACIONES INDIVIDUALES EN MEMORIA (ESTRICTAMENTE NULL-SAFE)
  const homePlayerShotsSum = sumPlayerStat(home_players, (p) => p.total_shots);
  const homePlayerSotSum = sumPlayerStat(home_players, (p) => p.shots_on_target);
  const awayPlayerShotsSum = sumPlayerStat(away_players, (p) => p.total_shots);
  const awayPlayerSotSum = sumPlayerStat(away_players, (p) => p.shots_on_target);

  const homePassesTotalSum = sumPlayerStat(home_players, (p) => p.passes_total);
  const homePassesCompSum = sumPlayerStat(home_players, (p) => p.passes_completed);
  const awayPassesTotalSum = sumPlayerStat(away_players, (p) => p.passes_total);
  const awayPassesCompSum = sumPlayerStat(away_players, (p) => p.passes_completed);

  const homeKeyPassesSum = sumPlayerStat(home_players, (p) => p.key_passes);
  const awayKeyPassesSum = sumPlayerStat(away_players, (p) => p.key_passes);

  const homeInterceptionsSum = sumPlayerStat(home_players, (p) => p.interceptions);
  const awayInterceptionsSum = sumPlayerStat(away_players, (p) => p.interceptions);

  const homeTacklesSum = sumPlayerStat(home_players, (p) => p.tackles);
  const awayTacklesSum = sumPlayerStat(away_players, (p) => p.tackles);

  // 1. ENCABEZADO PRINCIPAL DEL PARTIDO
  const matchDate = (metadata.match_date || '').slice(0, 10);
  const headerLines = [
    `${isEs ? 'REPORTE ESTADÍSTICO' : 'MATCH REPORT'}: ${homeName} ${homeScore} - ${awayScore} ${awayName}`,
    `${isEs ? 'Competición' : 'Competition'}: ${metadata.tournament || '—'} | ${isEs ? 'Jornada' : 'Round'}: ${metadata.round ?? '—'} | ${isEs ? 'Fecha' : 'Date'}: ${matchDate || '—'}`,
    data.venue?.stadium
      ? `${isEs ? 'Sede' : 'Venue'}: ${data.venue.stadium} (${data.venue.city || '—'}, ${data.venue.altitude != null ? `${data.venue.altitude} m` : '—'}, ${data.venue.surface || '—'})`
      : `${isEs ? 'Sede' : 'Venue'}: —`,
    data.referee?.name
      ? `${isEs ? 'Árbitro' : 'Referee'}: ${data.referee.name} (${data.referee.sample_matches != null ? data.referee.sample_matches : '—'} ${isEs ? 'partidos' : 'matches'}, ${data.referee.yellow_cards_per_match ?? '—'} AM/p, ${data.referee.red_cards_per_match ?? '—'} RO/p)`
      : `${isEs ? 'Árbitro' : 'Referee'}: —`,
  ];

  const fmt2 = (val: number | string | null | undefined): string => {
    const n = toFiniteNumber(val);
    return n != null ? n.toFixed(2) : '—';
  };

  // 2. MÉTRICAS COMPARATIVAS DE EQUIPO (PRESERVACIÓN ESTRICTA DE NULL -> '—')
  const xgSofaRow = getMetricRow(data.attack_metrics, 'xg_sofascore') || getMetricRow(data.attack_metrics, 'xg_for');
  const xgFlashRow = getMetricRow(data.attack_metrics, 'xg_flashscore') || getMetricRow(data.attack_metrics, 'xg');
  const npxgRow = getMetricRow(data.attack_metrics, 'npxg') || getMetricRow(data.attack_metrics, 'npxg_for');
  const xgotRow = getMetricRow(data.attack_metrics, 'xgot');
  const shotsTotalRow = getMetricRow(data.attack_metrics, 'shots_total');
  const sotRow = getMetricRow(data.attack_metrics, 'shots_on_target');
  const offTargetRow = getMetricRow(data.attack_metrics, 'shots_off_target');
  const blockedRow = getMetricRow(data.attack_metrics, 'shots_blocked');
  const inBoxRow = getMetricRow(data.attack_metrics, 'shots_inside_box');
  const outBoxRow = getMetricRow(data.attack_metrics, 'shots_outside_box');
  const distRow = getMetricRow(data.attack_metrics, 'avg_shot_distance');

  const hShotsTot = toFiniteNumber(shotsTotalRow?.home_val) ?? homePlayerShotsSum;
  const aShotsTot = toFiniteNumber(shotsTotalRow?.away_val) ?? awayPlayerShotsSum;
  const hSot = toFiniteNumber(sotRow?.home_val) ?? homePlayerSotSum;
  const aSot = toFiniteNumber(sotRow?.away_val) ?? awayPlayerSotSum;
  const hOff = toFiniteNumber(offTargetRow?.home_val);
  const aOff = toFiniteNumber(offTargetRow?.away_val);
  const hBlk = toFiniteNumber(blockedRow?.home_val);
  const aBlk = toFiniteNumber(blockedRow?.away_val);
  const hDist = toFiniteNumber(distRow?.home_val) != null ? `${distRow?.home_val} m` : '—';
  const aDist = toFiniteNumber(distRow?.away_val) != null ? `${distRow?.away_val} m` : '—';

  const chanceLines = [
    isEs ? '-- CALIDAD DE OCASIONES Y REMATE -----------------' : '-- CHANCE QUALITY & SHOOTING --------------------',
    rFmt(fmt2(xgSofaRow?.home_val), 'xG (Sofascore)', fmt2(xgSofaRow?.away_val)),
    rFmt(fmt2(xgFlashRow?.home_val), 'xG (Flashscore)', fmt2(xgFlashRow?.away_val)),
    rFmt(fmt2(npxgRow?.home_val), 'npxG (Sin Penales)', fmt2(npxgRow?.away_val)),
    rFmt(fmt2(xgotRow?.home_val), 'xGOT', fmt2(xgotRow?.away_val)),
    rFmt(homeScore, isEs ? 'Goles Reales' : 'Actual Goals', awayScore),
    rFmt(hShotsTot ?? '—', isEs ? 'Tiros Totales' : 'Total Shots', aShotsTot ?? '—'),
    rFmt(hSot ?? '—', isEs ? 'Tiros a Puerta' : 'Shots on Target', aSot ?? '—'),
    rFmt(hOff ?? sanitizeDisplay(offTargetRow?.home_val), isEs ? 'Tiros Desviados' : 'Shots Off Target', aOff ?? sanitizeDisplay(offTargetRow?.away_val)),
    rFmt(hBlk ?? sanitizeDisplay(blockedRow?.home_val), isEs ? 'Tiros Bloqueados' : 'Shots Blocked', aBlk ?? sanitizeDisplay(blockedRow?.away_val)),
    rFmt(toFiniteNumber(inBoxRow?.home_val) ?? '—', isEs ? 'Tiros Dentro del Área' : 'Shots Inside Box', toFiniteNumber(inBoxRow?.away_val) ?? '—'),
    rFmt(toFiniteNumber(outBoxRow?.home_val) ?? '—', isEs ? 'Tiros Fuera del Área' : 'Shots Outside Box', toFiniteNumber(outBoxRow?.away_val) ?? '—'),
    rFmt(sanitizeDisplay(getMetricRow(data.attack_metrics, 'hit_woodwork')?.home_val), isEs ? 'Tiros al Poste' : 'Hit Woodwork', sanitizeDisplay(getMetricRow(data.attack_metrics, 'hit_woodwork')?.away_val)),
    rFmt(hDist, isEs ? 'Distancia Media Tiro' : 'Avg Shot Distance', aDist),
    rFmt(sanitizeDisplay(getMetricRow(data.attack_metrics, 'big_chances')?.home_val), isEs ? 'Grandes Ocasiones' : 'Big Chances', sanitizeDisplay(getMetricRow(data.attack_metrics, 'big_chances')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.attack_metrics, 'big_chances_breakdown')?.home_val), isEs ? 'G. Ocasiones Anot/Fall' : 'Big Chances Scored/Missed', sanitizeDisplay(getMetricRow(data.attack_metrics, 'big_chances_breakdown')?.away_val)),
  ];

  const possRow = getMetricRow(data.passing_metrics, 'possession');
  const hPossNum = toFiniteNumber(possRow?.home_val);
  const aPossNum = toFiniteNumber(possRow?.away_val);
  const hPoss = hPossNum != null ? `${Math.round(hPossNum)}%` : '—';
  const aPoss = aPossNum != null ? `${Math.round(aPossNum)}%` : '—';

  // Pases Totales y Completados (sin coerción null -> 0)
  const passesTotRow = getMetricRow(data.passing_metrics, 'passes_total');
  const passesCompRow = getMetricRow(data.passing_metrics, 'passes_completed');

  const hPassTot = toFiniteNumber(passesTotRow?.home_val) ?? (homePassesTotalSum != null && homePassesTotalSum > 0 ? homePassesTotalSum : null);
  const aPassTot = toFiniteNumber(passesTotRow?.away_val) ?? (awayPassesTotalSum != null && awayPassesTotalSum > 0 ? awayPassesTotalSum : null);
  const hPassComp = toFiniteNumber(passesCompRow?.home_val) ?? (homePassesCompSum != null && homePassesCompSum > 0 ? homePassesCompSum : null);
  const aPassComp = toFiniteNumber(passesCompRow?.away_val) ?? (awayPassesCompSum != null && awayPassesCompSum > 0 ? awayPassesCompSum : null);

  const passAccRow = getMetricRow(data.passing_metrics, 'pass_accuracy_pct');
  const hPassAccNum = toFiniteNumber(passAccRow?.home_val);
  const aPassAccNum = toFiniteNumber(passAccRow?.away_val);
  const hPassAcc =
    hPassAccNum != null
      ? `${Math.round(hPassAccNum)}%`
      : hPassTot != null && hPassTot > 0 && hPassComp != null
      ? `${Math.round((hPassComp * 100) / hPassTot)}%`
      : '—';
  const aPassAcc =
    aPassAccNum != null
      ? `${Math.round(aPassAccNum)}%`
      : aPassTot != null && aPassTot > 0 && aPassComp != null
      ? `${Math.round((aPassComp * 100) / aPassTot)}%`
      : '—';

  // Pases clave
  const keyPassRow = getMetricRow(data.passing_metrics, 'key_passes');
  const hKey = toFiniteNumber(keyPassRow?.home_val) ?? (homeKeyPassesSum != null && homeKeyPassesSum > 0 ? homeKeyPassesSum : null);
  const aKey = toFiniteNumber(keyPassRow?.away_val) ?? (awayKeyPassesSum != null && awayKeyPassesSum > 0 ? awayKeyPassesSum : null);

  const f3Row = getMetricRow(data.passing_metrics, 'passes_final_third');
  const hF3Display = sanitizeDisplay(f3Row?.home_val);
  const aF3Display = sanitizeDisplay(f3Row?.away_val);

  const crossesRow = getMetricRow(data.passing_metrics, 'crosses_breakdown');
  const hCrossDisplay = sanitizeDisplay(crossesRow?.home_val);
  const aCrossDisplay = sanitizeDisplay(crossesRow?.away_val);

  const longRow = getMetricRow(data.passing_metrics, 'long_balls_breakdown');
  const hLongDisplay = sanitizeDisplay(longRow?.home_val);
  const aLongDisplay = sanitizeDisplay(longRow?.away_val);

  const passingLines = [
    isEs ? '-- CONSTRUCCIÓN Y DISTRIBUCIÓN -------------------' : '-- BUILDUP & DISTRIBUTION ------------------------',
    rFmt(hPoss, isEs ? 'Posesión' : 'Possession', aPoss),
    rFmt(hPassTot ?? '—', isEs ? 'Pases Totales' : 'Total Passes', aPassTot ?? '—'),
    rFmt(hPassComp ?? '—', isEs ? 'Pases Completados' : 'Completed Passes', aPassComp ?? '—'),
    rFmt(hPassAcc, isEs ? 'Precisión de Pases' : 'Pass Accuracy', aPassAcc),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'forward_passes')?.home_val), isEs ? 'Pases Hacia Adelante' : 'Forward Passes', sanitizeDisplay(getMetricRow(data.passing_metrics, 'forward_passes')?.away_val)),
    rFmt(hF3Display, isEs ? 'Pases Último Tercio (Acc)' : 'Final Third Passes (Acc)', aF3Display),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'passes_into_box')?.home_val), isEs ? 'Pases al Área' : 'Passes into Box', sanitizeDisplay(getMetricRow(data.passing_metrics, 'passes_into_box')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'progressive_passes')?.home_val), isEs ? 'Pases Progresivos' : 'Progressive Passes', sanitizeDisplay(getMetricRow(data.passing_metrics, 'progressive_passes')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'progressive_carries')?.home_val), isEs ? 'Conducciones Progresivas' : 'Progressive Carries', sanitizeDisplay(getMetricRow(data.passing_metrics, 'progressive_carries')?.away_val)),
    rFmt(hKey ?? '—', isEs ? 'Pases Clave' : 'Key Passes', aKey ?? '—'),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'touches_in_box')?.home_val), isEs ? 'Toques en el Área' : 'Touches in Box', sanitizeDisplay(getMetricRow(data.passing_metrics, 'touches_in_box')?.away_val)),
    rFmt(hCrossDisplay, isEs ? 'Centros (Comp/Tot)' : 'Crosses (Comp/Tot)', aCrossDisplay),
    rFmt(hLongDisplay, isEs ? 'Balones Largos (Comp/Tot)' : 'Long Balls (Comp/Tot)', aLongDisplay),
    rFmt(sanitizeDisplay(getMetricRow(data.passing_metrics, 'successful_dribbles')?.home_val), isEs ? 'Regates Exitosos' : 'Successful Dribbles', sanitizeDisplay(getMetricRow(data.passing_metrics, 'successful_dribbles')?.away_val)),
  ];

  // Field Tilt: preservar null -> '—'
  const hacTot = data.home_attack_channels?.total_passes;
  const aacTot = data.away_attack_channels?.total_passes;
  const hasSpatialChannels =
    hacTot != null && aacTot != null && Number.isFinite(hacTot) && Number.isFinite(aacTot) && hacTot + aacTot > 0;
  const tiltRow = getMetricRow(data.defense_metrics, 'field_tilt');
  const hTiltNum = toFiniteNumber(tiltRow?.home_val);
  const aTiltNum = toFiniteNumber(tiltRow?.away_val);
  let hTiltDisplay = '—';
  let aTiltDisplay = '—';
  if (hTiltNum != null && aTiltNum != null) {
    hTiltDisplay = `${hTiltNum}%`;
    aTiltDisplay = `${aTiltNum}%`;
  } else if (hasSpatialChannels && hacTot != null && aacTot != null) {
    const hPct = Math.round((hacTot * 100) / (hacTot + aacTot));
    hTiltDisplay = `${hPct}%`;
    aTiltDisplay = `${100 - hPct}%`;
  }

  // Paradas del Portero: respetar Opción B simétrica del backend (nunca coercionar null a 0)
  const savesRow = getMetricRow(data.defense_metrics, 'saves');
  const hSaves = toFiniteNumber(savesRow?.home_val);
  const aSaves = toFiniteNumber(savesRow?.away_val);

  // Intercepciones
  const intRow = getMetricRow(data.defense_metrics, 'interceptions');
  const hInt = toFiniteNumber(intRow?.home_val) ?? (homeInterceptionsSum != null && homeInterceptionsSum > 0 ? homeInterceptionsSum : null);
  const aInt = toFiniteNumber(intRow?.away_val) ?? (awayInterceptionsSum != null && awayInterceptionsSum > 0 ? awayInterceptionsSum : null);

  // Entradas
  const tacklesRow = getMetricRow(data.defense_metrics, 'tackles_breakdown');
  const hTackles =
    tacklesRow?.home_val != null
      ? sanitizeDisplay(tacklesRow.home_val)
      : homeTacklesSum != null && homeTacklesSum > 0
      ? String(homeTacklesSum)
      : '—';
  const aTackles =
    tacklesRow?.away_val != null
      ? sanitizeDisplay(tacklesRow.away_val)
      : awayTacklesSum != null && awayTacklesSum > 0
      ? String(awayTacklesSum)
      : '—';

  const defenseLines = [
    isEs ? '-- PRESIÓN, DUELOS Y PORTERÍA --------------------' : '-- PRESSING, DUELS & GOALKEEPING -----------------',
    rFmt(hTiltDisplay, isEs ? 'Inclinación de Campo' : 'Field Tilt', aTiltDisplay),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'duels_won')?.home_val), isEs ? 'Duelos Ganados' : 'Duels Won', sanitizeDisplay(getMetricRow(data.defense_metrics, 'duels_won')?.away_val)),
    rFmt(hTackles, isEs ? 'Entradas Ganadas (Tot)' : 'Tackles Won (Tot)', aTackles),
    rFmt(hInt ?? '—', isEs ? 'Intercepciones' : 'Interceptions', aInt ?? '—'),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'clearances')?.home_val), isEs ? 'Despejes' : 'Clearances', sanitizeDisplay(getMetricRow(data.defense_metrics, 'clearances')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'defensive_actions')?.home_val), isEs ? 'Total Acciones Defensivas' : 'Total Defensive Actions', sanitizeDisplay(getMetricRow(data.defense_metrics, 'defensive_actions')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'defensive_actions_high')?.home_val), isEs ? 'Acciones Defensivas Altas' : 'High Defensive Actions', sanitizeDisplay(getMetricRow(data.defense_metrics, 'defensive_actions_high')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'high_recoveries')?.home_val), isEs ? 'Recuperaciones Altas' : 'High Recoveries', sanitizeDisplay(getMetricRow(data.defense_metrics, 'high_recoveries')?.away_val)),
    rFmt(hSaves ?? '—', isEs ? 'Paradas del Portero' : 'Goalkeeper Saves', aSaves ?? '—'),
    rFmt(sanitizeDisplay(getMetricRow(data.defense_metrics, 'goals_prevented')?.home_val), isEs ? 'Goles Prevenidos' : 'Goals Prevented', sanitizeDisplay(getMetricRow(data.defense_metrics, 'goals_prevented')?.away_val)),
  ];

  // Faltas Cometidas: preservar null -> '—' (sin coerción a 0 cuando fouls_source es null)
  const foulsRow = getMetricRow(data.discipline_metrics, 'fouls');
  const hFouls = toFiniteNumber(foulsRow?.home_val);
  const aFouls = toFiniteNumber(foulsRow?.away_val);

  // Faltas Recibidas = Faltas Cometidas por el rival (preservando null -> '—')
  const hWasFouled = aFouls;
  const aWasFouled = hFouls;

  const yCardsRow = getMetricRow(data.discipline_metrics, 'yellow_cards');
  const rCardsRow = getMetricRow(data.discipline_metrics, 'red_cards');
  const cornersRow = getMetricRow(data.discipline_metrics, 'corner_kicks');

  const disciplineLines = [
    isEs ? '-- DISCIPLINA Y PELOTA PARADA --------------------' : '-- DISCIPLINE & SET PIECES -----------------------',
    rFmt(hFouls ?? '—', isEs ? 'Faltas Cometidas' : 'Fouls Committed', aFouls ?? '—'),
    rFmt(hWasFouled ?? '—', isEs ? 'Faltas Recibidas' : 'Fouls Suffered', aWasFouled ?? '—'),
    rFmt(sanitizeDisplay(yCardsRow?.home_val), isEs ? 'Tarjetas Amarillas' : 'Yellow Cards', sanitizeDisplay(yCardsRow?.away_val)),
    rFmt(sanitizeDisplay(rCardsRow?.home_val), isEs ? 'Tarjetas Rojas' : 'Red Cards', sanitizeDisplay(rCardsRow?.away_val)),
    rFmt(sanitizeDisplay(cornersRow?.home_val), isEs ? 'Tiros de Esquina' : 'Corner Kicks', sanitizeDisplay(cornersRow?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.discipline_metrics, 'offsides')?.home_val), isEs ? 'Fueras de Juego' : 'Offsides', sanitizeDisplay(getMetricRow(data.discipline_metrics, 'offsides')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.discipline_metrics, 'free_kicks')?.home_val), isEs ? 'Tiros Libres Concedidos' : 'Free Kicks Conceded', sanitizeDisplay(getMetricRow(data.discipline_metrics, 'free_kicks')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.discipline_metrics, 'throw_ins')?.home_val), isEs ? 'Saques de Banda' : 'Throw-ins', sanitizeDisplay(getMetricRow(data.discipline_metrics, 'throw_ins')?.away_val)),
    rFmt(sanitizeDisplay(getMetricRow(data.discipline_metrics, 'goal_kicks')?.home_val), isEs ? 'Saques de Meta' : 'Goal Kicks', sanitizeDisplay(getMetricRow(data.discipline_metrics, 'goal_kicks')?.away_val)),
    sep52,
  ];

  const teamComparisonLines = [
    ...headerLines,
    sep52,
    `   ${(isEs ? 'LOCAL' : 'HOME').padEnd(8, ' ')}    ${(isEs ? 'MÉTRICA' : 'METRIC').padEnd(28, ' ')}    ${(isEs ? 'VISITANTE' : 'AWAY').padStart(8, ' ')}`,
    sep52,
    ...chanceLines,
    ...passingLines,
    ...defenseLines,
    ...disciplineLines,
  ];

  // 3. CRONOLOGÍA PROGRESIVA DE GOLES E INCIDENCIAS (MARCADOR EN TIEMPO REAL)
  interface RawGoalEvent {
    type: 'goal';
    periodRank: number;
    minute: number;
    extraMinute: number;
    minuteDisplay: string;
    team_id: number;
    player_name: string;
    incident_type: string;
  }

  interface RawCardEvent {
    type: 'card';
    periodRank: number;
    minute: number;
    extraMinute: number;
    minuteDisplay: string;
    team_id: number;
    player_name?: string | null;
    card_type: string;
    reason?: string | null;
    rescinded?: boolean;
  }

  type RawMatchEvent = RawGoalEvent | RawCardEvent;

  const rawEvents: RawMatchEvent[] = [];

  // Recolectar goles
  if (data.goals_chronology && data.goals_chronology.length > 0) {
    for (const g of data.goals_chronology) {
      const minDisplay = g.minute_display || `${g.minute}'`;
      rawEvents.push({
        type: 'goal',
        periodRank: getPeriodRank(g.period, g.minute),
        minute: g.minute,
        extraMinute: 0,
        minuteDisplay: minDisplay,
        team_id: g.team_id,
        player_name: g.player_name,
        incident_type: g.incident_type || (isEs ? 'Gol' : 'Goal'),
      });
    }
  }

  // Recolectar tarjetas
  if (data.card_incidents && data.card_incidents.length > 0) {
    for (const c of data.card_incidents) {
      const extraMin = c.extra_minute != null && Number.isFinite(c.extra_minute) ? c.extra_minute : 0;
      const minDisplay =
        c.minute_display || (extraMin > 0 ? `${c.minute}+${extraMin}'` : `${c.minute}'`);
      rawEvents.push({
        type: 'card',
        periodRank: c.minute <= 45 ? 1 : 2,
        minute: c.minute,
        extraMinute: extraMin,
        minuteDisplay: minDisplay,
        team_id: c.team_id,
        player_name: c.player_name,
        card_type: c.card_type,
        reason: c.reason,
        rescinded: c.rescinded,
      });
    }
  }

  // Ordenar estrictamente por periodo, minuto y tiempo extra (goles antes que tarjetas si coinciden)
  rawEvents.sort((a, b) => {
    if (a.periodRank !== b.periodRank) return a.periodRank - b.periodRank;
    if (a.minute !== b.minute) return a.minute - b.minute;
    if (a.extraMinute !== b.extraMinute) return a.extraMinute - b.extraMinute;
    return a.type === 'goal' ? -1 : 1;
  });

  // Generar marcador progresivo dinámico en tiempo de ejecución
  let runningHomeScore = 0;
  let runningAwayScore = 0;

  const incidentsLines: string[] = [
    isEs ? 'CRONOLOGÍA DE INCIDENCIAS (GOLES Y TARJETAS)' : 'INCIDENTS CHRONOLOGY (GOALS & CARDS)',
    sep52,
  ];

  if (rawEvents.length === 0) {
    incidentsLines.push(isEs ? 'Sin goles ni tarjetas registradas.' : 'No goals or cards recorded.');
  } else {
    for (const ev of rawEvents) {
      const isHome = ev.team_id === homeTeam.team_id;
      const teamLabel = isHome
        ? (homeTeam.short_name || homeTeam.name)
        : (awayTeam.short_name || awayTeam.name);

      if (ev.type === 'goal') {
        if (isHome) {
          runningHomeScore++;
        } else {
          runningAwayScore++;
        }
        const scoreStr = `${runningHomeScore}-${runningAwayScore}`;
        incidentsLines.push(
          `${ev.minuteDisplay.padStart(5, ' ')}  [GOL ${scoreStr}] ${ev.player_name} (${teamLabel}) - ${ev.incident_type}`
        );
      } else {
        const cardLbl = getCardLabel(ev.card_type, isEs);
        const reasonStr = ev.reason ? ` - ${ev.reason}` : '';
        const rescindedStr = ev.rescinded ? (isEs ? ' (Anulada)' : ' (Rescinded)') : '';
        const pName = ev.player_name || (isEs ? 'Jugador' : 'Player');
        incidentsLines.push(
          `${ev.minuteDisplay.padStart(5, ' ')}  [${cardLbl}] ${pName} (${teamLabel})${reasonStr}${rescindedStr}`
        );
      }
    }
  }

  // Estado de juego
  if (data.game_state) {
    const gs = data.game_state;
    incidentsLines.push(
      sep52Dash,
      `${isEs ? 'ESTADO DE JUEGO' : 'GAME STATE'} (${gs.total_duration_minutes} ${isEs ? 'min reglamentarios' : 'regulation mins'}):`,
      `  ${(isEs ? 'Ventaja Local:' : 'Home Lead:').padEnd(20, ' ')} ${String(gs.lead_minutes).padStart(2, ' ')} min  (${gs.lead_pct.toFixed(1)}%)`,
      `  ${(isEs ? 'Empate:' : 'Draw:').padEnd(20, ' ')} ${String(gs.draw_minutes).padStart(2, ' ')} min  (${gs.draw_pct.toFixed(1)}%)`,
      `  ${(isEs ? 'Ventaja Visitante:' : 'Away Lead:').padEnd(20, ' ')} ${String(gs.trail_minutes).padStart(2, ' ')} min  (${gs.trail_pct.toFixed(1)}%)`
    );
  }
  incidentsLines.push(sep52);

  // 4. DESGLOSE TEMPORAL (1T / 2T) AGRUPADO POR PERIODO Y PRESERVANDO NULL -> '—'
  const halvesLines: string[] = [];
  if (data.half_period_stats && data.half_period_stats.length > 0) {
    halvesLines.push(isEs ? 'DESGLOSE POR PERIODOS (1T / 2T)' : 'HALF-BY-HALF BREAKDOWN (1H / 2H)', sep52);

    const goalsChronology = data.goals_chronology || [];
    const goals1THome = goalsChronology.filter((g) => g.team_id === homeTeam.team_id && isFirstHalfGoal(g)).length;
    const goals1TAway = goalsChronology.filter((g) => g.team_id === awayTeam.team_id && isFirstHalfGoal(g)).length;
    const goals2THome = goalsChronology.filter((g) => g.team_id === homeTeam.team_id && !isFirstHalfGoal(g)).length;
    const goals2TAway = goalsChronology.filter((g) => g.team_id === awayTeam.team_id && !isFirstHalfGoal(g)).length;

    for (const h of data.half_period_stats) {
      const is1T = h.period === '1ST' || h.period === '1T';
      const pLabel = is1T
        ? (isEs ? 'PRIMER TIEMPO' : 'FIRST HALF')
        : (isEs ? 'SEGUNDO TIEMPO' : 'SECOND HALF');

      const hGoals =
        h.home_goals != null && Number.isFinite(h.home_goals)
          ? h.home_goals
          : goalsChronology.length > 0
          ? is1T
            ? goals1THome
            : goals2THome
          : '—';
      const aGoals =
        h.away_goals != null && Number.isFinite(h.away_goals)
          ? h.away_goals
          : goalsChronology.length > 0
          ? is1T
            ? goals1TAway
            : goals2TAway
          : '—';

      const hHalfXg = h.home_xg != null && Number.isFinite(h.home_xg) ? h.home_xg.toFixed(2) : '—';
      const aHalfXg = h.away_xg != null && Number.isFinite(h.away_xg) ? h.away_xg.toFixed(2) : '—';

      const hHalfShots = h.home_shots != null && Number.isFinite(h.home_shots) ? h.home_shots : '—';
      const aHalfShots = h.away_shots != null && Number.isFinite(h.away_shots) ? h.away_shots : '—';
      const hHalfSot = h.home_shots_on_target != null && Number.isFinite(h.home_shots_on_target) ? h.home_shots_on_target : '—';
      const aHalfSot = h.away_shots_on_target != null && Number.isFinite(h.away_shots_on_target) ? h.away_shots_on_target : '—';

      const hHalfFouls = h.home_fouls != null && Number.isFinite(h.home_fouls) ? h.home_fouls : '—';
      const aHalfFouls = h.away_fouls != null && Number.isFinite(h.away_fouls) ? h.away_fouls : '—';

      const hHalfPoss = h.home_possession != null && Number.isFinite(h.home_possession) ? `${Math.round(h.home_possession)}%` : '—';
      const aHalfPoss = h.away_possession != null && Number.isFinite(h.away_possession) ? `${Math.round(h.away_possession)}%` : '—';

      halvesLines.push(
        `   ${(isEs ? 'LOCAL' : 'HOME').padEnd(8, ' ')}    ${pLabel.padEnd(28, ' ')}    ${(isEs ? 'VISITANTE' : 'AWAY').padStart(8, ' ')}`,
        sep52Dash,
        rFmt(hHalfXg, 'xG (Flashscore)', aHalfXg),
        rFmt(hGoals, isEs ? 'Goles' : 'Goals', aGoals),
        rFmt(hHalfShots, isEs ? 'Tiros Totales' : 'Total Shots', aHalfShots),
        rFmt(hHalfSot, isEs ? 'Tiros a Puerta' : 'Shots on Target', aHalfSot),
        rFmt(h.home_corners ?? '—', isEs ? 'Tiros de Esquina' : 'Corner Kicks', h.away_corners ?? '—'),
        rFmt(hHalfFouls, isEs ? 'Faltas' : 'Fouls', aHalfFouls),
        rFmt(h.home_yellow_cards ?? '—', isEs ? 'Tarjetas Amarillas' : 'Yellow Cards', h.away_yellow_cards ?? '—'),
        rFmt(hHalfPoss, isEs ? 'Posesión' : 'Possession', aHalfPoss),
        sep52Dash
      );
    }
  }

  // 5. CANALES DE ATAQUE Y TIPOLOGÍA DE REMATES
  const tacticsLines: string[] = [];
  if (data.home_attack_channels && data.away_attack_channels && hasSpatialChannels) {
    const hac = data.home_attack_channels;
    const aac = data.away_attack_channels;
    tacticsLines.push(
      isEs ? 'CANALES DE ATAQUE (PASES ÚLTIMO TERCIO)' : 'ATTACK CHANNELS (FINAL THIRD PASSES)',
      sep52,
      `   ${(isEs ? 'LOCAL' : 'HOME').padEnd(8, ' ')}    ${(isEs ? 'ZONA / PASILLO' : 'LANE / ZONE').padEnd(28, ' ')}    ${(isEs ? 'VISITANTE' : 'AWAY').padStart(8, ' ')}`,
      sep52Dash,
      rFmt(
        hac.left_pct != null && Number.isFinite(hac.left_pct) ? `${hac.left_passes_completed} (${Math.round(hac.left_pct)}%)` : '—',
        isEs ? 'Banda Izquierda' : 'Left Wing',
        aac.left_pct != null && Number.isFinite(aac.left_pct) ? `${aac.left_passes_completed} (${Math.round(aac.left_pct)}%)` : '—'
      ),
      rFmt(
        hac.center_pct != null && Number.isFinite(hac.center_pct) ? `${hac.center_passes_completed} (${Math.round(hac.center_pct)}%)` : '—',
        isEs ? 'Pasillo Central' : 'Central Lane',
        aac.center_pct != null && Number.isFinite(aac.center_pct) ? `${aac.center_passes_completed} (${Math.round(aac.center_pct)}%)` : '—'
      ),
      rFmt(
        hac.right_pct != null && Number.isFinite(hac.right_pct) ? `${hac.right_passes_completed} (${Math.round(hac.right_pct)}%)` : '—',
        isEs ? 'Banda Derecha' : 'Right Wing',
        aac.right_pct != null && Number.isFinite(aac.right_pct) ? `${aac.right_passes_completed} (${Math.round(aac.right_pct)}%)` : '—'
      ),
      sep52Dash
    );
  }

  if (data.home_shot_typology && data.away_shot_typology) {
    const hst = data.home_shot_typology;
    const ast = data.away_shot_typology;
    const hasShotTypologyData = hst.total > 0 || ast.total > 0;
    if (hasShotTypologyData) {
      tacticsLines.push(
        `   ${(isEs ? 'LOCAL' : 'HOME').padEnd(8, ' ')}    ${(isEs ? 'TIPOLOGÍA DE REMATES' : 'SHOT TYPOLOGY').padEnd(28, ' ')}    ${(isEs ? 'VISITANTE' : 'AWAY').padStart(8, ' ')}`,
        sep52Dash,
        rFmt(hst.open_play, isEs ? 'Jugada Abierta' : 'Open Play', ast.open_play),
        rFmt(hst.set_piece, isEs ? 'Balón Parado' : 'Set Piece', ast.set_piece),
        rFmt(hst.counter_attack, isEs ? 'Contraataque' : 'Counter Attack', ast.counter_attack),
        rFmt(hst.penalty, isEs ? 'Penalti' : 'Penalty', ast.penalty),
        rFmt(hst.total, isEs ? 'Total Remates' : 'Total Shots', ast.total),
        sep52
      );
    }
  }

  // 6 y 7. TABLAS DE RENDIMIENTO INDIVIDUAL (CON FAL/REC Y TAR)
  const homePlayerLines = formatTeamPlayerSection(
    home_players,
    homeName,
    isEs ? 'LOCAL' : 'HOME',
    data.card_incidents,
    isEs
  );

  const awayPlayerLines = formatTeamPlayerSection(
    away_players,
    awayName,
    isEs ? 'VISITANTE' : 'AWAY',
    data.card_incidents,
    isEs
  );
  awayPlayerLines.push('='.repeat(92));

  // Consolidación final del texto plano
  return [
    ...teamComparisonLines,
    ...incidentsLines,
    ...halvesLines,
    ...tacticsLines,
    ...homePlayerLines,
    ...awayPlayerLines,
  ].join('\n');
}
