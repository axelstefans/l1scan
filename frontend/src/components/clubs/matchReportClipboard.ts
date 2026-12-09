import {
  MatchSheet03DataHubResponse,
  PlayerMatchPerformance,
  CardIncident,
  DataHubMetricRow,
} from '../../services/api';

const EMPTY_PLACEHOLDER_RE = /^(?:-|n\/a|n\/d|\?|null)$/i;

/**
 * Truncates or formats long player names for fixed-width text export.
 */
function formatPlayerName(name: string, maxLen: number = 20): string {
  const clean = (name || '').trim();
  if (!clean) return '—';
  if (clean.length <= maxLen) return clean;
  const parts = clean.split(/\s+/);
  if (parts.length > 1) {
    const abbr = `${parts[0][0]}. ${parts.slice(1).join(' ')}`;
    if (abbr.length <= maxLen) return abbr;
    return abbr.slice(0, maxLen - 1) + '…';
  }
  return clean.slice(0, maxLen - 1) + '…';
}

/**
 * Standardizes card labels for plain text export.
 */
function getCardLabel(cardType: string, isEs: boolean): string {
  const ct = (cardType || '').toLowerCase();
  if (ct === 'yellowred' || ct === 'secondyellow') {
    return isEs ? 'DOBLE AMARILLA / ROJA' : 'SECOND YELLOW / RED';
  }
  if (ct.includes('red') || ct === 'red') {
    return isEs ? 'ROJA' : 'RED';
  }
  return isEs ? 'AMARILLA' : 'YELLOW';
}

function getCardShortCode(cardType: string, isEs: boolean): string {
  const ct = (cardType || '').toLowerCase();
  if (ct === 'yellowred' || ct === 'secondyellow') {
    return isEs ? '2A/TR' : '2Y/RC';
  }
  if (ct.includes('red') || ct === 'red') {
    return isEs ? 'TR' : 'RC';
  }
  return isEs ? 'TA' : 'YC';
}

function formatCardMinuteDisplay(c: CardIncident, isEs: boolean): string {
  const isPostMatch = Boolean(c.is_post_match) || c.minute < 0;
  if (isPostMatch) {
    const disp = (c.minute_display || '').trim();
    return disp && !disp.startsWith('-') ? disp : (isEs ? 'Final' : 'FT');
  }
  if (c.minute_display && !c.minute_display.trim().startsWith('-')) {
    return c.minute_display.trim();
  }
  const extraMin = c.extra_minute != null && Number.isFinite(c.extra_minute) && c.extra_minute > 0 ? c.extra_minute : 0;
  return extraMin > 0 ? `${c.minute}+${extraMin}'` : `${c.minute}'`;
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
  if (val === null || val === undefined) {
    return fallback;
  }
  if (typeof val === 'number') {
    if (!Number.isFinite(val)) return fallback;
    return String(val);
  }
  const trimmed = String(val).trim();
  if (trimmed === '' || EMPTY_PLACEHOLDER_RE.test(trimmed)) return fallback;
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

function formatSigned2(val: number | string | null | undefined): string {
  const n = toFiniteNumber(val);
  if (n === null) return '—';
  const normalized = Math.abs(n) < 0.005 ? 0 : n;
  return normalized >= 0 ? `+${normalized.toFixed(2)}` : normalized.toFixed(2);
}

function getPeriodRank(period?: string | null, fallbackMinute?: number): number {
  const p = (period || '').trim().toUpperCase();
  if (p === '1T' || p === '1ST') return 1;
  if (p === '2T' || p === '2ND') return 2;
  if (fallbackMinute != null) return fallbackMinute <= 45 ? 1 : 2;
  return 3;
}

function formatSubMinute(minute: number, extraMinute?: number | null): string {
  return extraMinute != null && Number.isFinite(extraMinute) && extraMinute > 0
    ? `${minute}+${extraMinute}'`
    : `${minute}'`;
}

/**
 * Formats an individual player row with all performance columns,
 * including FAL/REC (fouls / was_fouled) and TAR (TA 37' / TR 82').
 */
function formatPlayerRow(
  p: PlayerMatchPerformance,
  cardIncidents: CardIncident[] = [],
  isEs: boolean = true
): string {
  const dor = p.jersey_number != null && Number.isFinite(p.jersey_number) ? String(p.jersey_number) : '—';
  const name = formatPlayerName(p.name || '', 20);
  const pos = (p.position || '—').trim().slice(0, 3);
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

  // Pases: comp (pct%) aligned with Sheet 03 player table & backend
  const pComp = p.passes_completed != null && Number.isFinite(p.passes_completed) ? p.passes_completed : null;
  const pTot = p.passes_total != null && Number.isFinite(p.passes_total) ? p.passes_total : null;
  const rawPct = p.accurate_passes_pct != null && Number.isFinite(p.accurate_passes_pct) ? p.accurate_passes_pct : null;
  const pctVal =
    rawPct != null
      ? Math.round(rawPct)
      : pTot != null && pTot > 0 && pComp != null
      ? Math.round((pComp * 100) / pTot)
      : null;

  let pas = '—';
  if (pTot != null && pTot > 0 && pComp != null && pComp > 0) {
    pas = pctVal != null ? `${pComp} (${pctVal}%)` : `${pComp}`;
  } else if (pTot != null && pTot > 0 && pComp === 0) {
    pas =
      pctVal != null && pctVal > 0
        ? `${Math.max(1, Math.round((pTot * pctVal) / 100))} (${pctVal}%)`
        : '0 (0%)';
  } else if (pComp != null && pComp > 0) {
    pas = pctVal != null && pctVal > 0 ? `${pComp} (${pctVal}%)` : `${pComp}`;
  } else if (pctVal != null && pctVal > 0) {
    pas = `${pctVal}%`;
  } else if (rawPct === 0) {
    pas = '0 (0%)';
  }

  // Recuperaciones / Entradas
  const recValid = p.recoveries != null && Number.isFinite(p.recoveries);
  const tklValid = p.tackles != null && Number.isFinite(p.tackles);
  const recEnt = !recValid && !tklValid ? '—' : `${recValid ? p.recoveries : '—'}/${tklValid ? p.tackles : '—'}`;

  // Faltas cometidas / Faltas recibidas (FAL/REC)
  const fValid = p.fouls != null && Number.isFinite(p.fouls);
  const wfValid = p.was_fouled != null && Number.isFinite(p.was_fouled);
  const falRec = !fValid && !wfValid ? '—' : `${fValid ? p.fouls : '—'}/${wfValid ? p.was_fouled : '—'}`;

  // Distintivo de tarjetas recibidas en el partido (TAR, sin emojis)
  const playerCards = cardIncidents.filter((c) => c.player_id === p.player_id);
  let tar = '—';
  if (playerCards.length > 0) {
    tar = playerCards
      .map((c) => {
        const code = getCardShortCode(c.card_type, isEs);
        const m = formatCardMinuteDisplay(c, isEs);
        return `${code} ${m}`;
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

  const fmt2 = (val: number | string | null | undefined): string => {
    const n = toFiniteNumber(val);
    return n != null ? n.toFixed(2) : '—';
  };
  const fmt1 = (val: number | string | null | undefined): string => {
    const n = toFiniteNumber(val);
    return n != null ? n.toFixed(1) : '—';
  };
  const fmtPct1 = (val: number | string | null | undefined): string => {
    const n = toFiniteNumber(val);
    return n != null ? `${n.toFixed(1)}%` : '—';
  };

  // 1. ENCABEZADO PRINCIPAL DEL PARTIDO
  const matchDate = (metadata.match_date || '').slice(0, 10);
  const venueAltStr =
    data.venue?.altitude != null && Number.isFinite(data.venue.altitude)
      ? `${data.venue.altitude} m`
      : '—';
  const refMatchesStr =
    data.referee?.sample_matches != null && Number.isFinite(data.referee.sample_matches)
      ? String(data.referee.sample_matches)
      : '—';
  const refYcStr = fmt2(data.referee?.yellow_cards_per_match);
  const refRcStr = fmt2(data.referee?.red_cards_per_match);
  const headerLines = [
    `${isEs ? 'REPORTE ESTADÍSTICO' : 'MATCH REPORT'}: ${homeName} ${homeScore} - ${awayScore} ${awayName}`,
    `${isEs ? 'Competición' : 'Competition'}: ${metadata.tournament || '—'} | ${isEs ? 'Jornada' : 'Round'}: ${metadata.round ?? '—'} | ${isEs ? 'Fecha' : 'Date'}: ${matchDate || '—'}`,
    data.venue?.stadium
      ? `${isEs ? 'Sede' : 'Venue'}: ${data.venue.stadium} (${data.venue.city || '—'}, ${venueAltStr}, ${data.venue.surface || '—'})`
      : `${isEs ? 'Sede' : 'Venue'}: —`,
    data.referee?.name
      ? `${isEs ? 'Árbitro' : 'Referee'}: ${data.referee.name} (${refMatchesStr} ${isEs ? 'partidos' : 'matches'}, ${refYcStr} AM/p, ${refRcStr} RO/p)`
      : `${isEs ? 'Árbitro' : 'Referee'}: —`,
  ];

  // 2. MÉTRICAS COMPARATIVAS DE EQUIPO (PRESERVACIÓN ESTRICTA DE NULL -> '—', SIN FALLBACKS DE JUGADORES)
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

  const hShotsTot = toFiniteNumber(shotsTotalRow?.home_val);
  const aShotsTot = toFiniteNumber(shotsTotalRow?.away_val);
  const hSot = toFiniteNumber(sotRow?.home_val);
  const aSot = toFiniteNumber(sotRow?.away_val);
  const hOff = toFiniteNumber(offTargetRow?.home_val);
  const aOff = toFiniteNumber(offTargetRow?.away_val);
  const hBlk = toFiniteNumber(blockedRow?.home_val);
  const aBlk = toFiniteNumber(blockedRow?.away_val);
  const hDistNum = toFiniteNumber(distRow?.home_val);
  const aDistNum = toFiniteNumber(distRow?.away_val);
  const hDist = hDistNum != null ? `${fmt1(hDistNum)} m` : '—';
  const aDist = aDistNum != null ? `${fmt1(aDistNum)} m` : '—';

  const chanceLines = [
    isEs ? '-- CALIDAD DE OCASIONES Y REMATE -----------------' : '-- CHANCE QUALITY & SHOOTING --------------------',
    rFmt(fmt2(xgSofaRow?.home_val), 'xG (L1Scan)', fmt2(xgSofaRow?.away_val)),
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
  const hPoss = fmtPct1(possRow?.home_val);
  const aPoss = fmtPct1(possRow?.away_val);

  // Pases Totales y Completados (estrictamente desde passing_metrics, sin coerción null -> 0)
  const passesTotRow = getMetricRow(data.passing_metrics, 'passes_total');
  const passesCompRow = getMetricRow(data.passing_metrics, 'passes_completed');

  const hPassTot = toFiniteNumber(passesTotRow?.home_val);
  const aPassTot = toFiniteNumber(passesTotRow?.away_val);
  const hPassComp = toFiniteNumber(passesCompRow?.home_val);
  const aPassComp = toFiniteNumber(passesCompRow?.away_val);

  const passAccRow = getMetricRow(data.passing_metrics, 'pass_accuracy_pct');
  const hPassAccNum = toFiniteNumber(passAccRow?.home_val);
  const aPassAccNum = toFiniteNumber(passAccRow?.away_val);
  const hPassAcc =
    hPassAccNum != null
      ? `${hPassAccNum.toFixed(1)}%`
      : hPassTot != null && hPassTot > 0 && hPassComp != null
      ? `${((hPassComp * 100) / hPassTot).toFixed(1)}%`
      : '—';
  const aPassAcc =
    aPassAccNum != null
      ? `${aPassAccNum.toFixed(1)}%`
      : aPassTot != null && aPassTot > 0 && aPassComp != null
      ? `${((aPassComp * 100) / aPassTot).toFixed(1)}%`
      : '—';

  // Pases clave (estrictamente desde passing_metrics, alineado con pantalla)
  const keyPassRow = getMetricRow(data.passing_metrics, 'key_passes');
  const hKey = toFiniteNumber(keyPassRow?.home_val);
  const aKey = toFiniteNumber(keyPassRow?.away_val);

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

  // Cobertura espacial de canales (solo para sección Canales de Ataque)
  const hacTot = data.home_attack_channels?.total_passes;
  const aacTot = data.away_attack_channels?.total_passes;
  const hasSpatialChannels =
    hacTot != null && aacTot != null && Number.isFinite(hacTot) && Number.isFinite(aacTot) && hacTot + aacTot > 0;

  // Field Tilt: estrictamente desde defense_metrics (preservar null -> '—', 1 decimal)
  const tiltRow = getMetricRow(data.defense_metrics, 'field_tilt');
  const hTiltDisplay = fmtPct1(tiltRow?.home_val);
  const aTiltDisplay = fmtPct1(tiltRow?.away_val);

  // Paradas del Portero: respetar Opción B simétrica del backend (nunca coercionar null a 0)
  const savesRow = getMetricRow(data.defense_metrics, 'saves');
  const hSaves = toFiniteNumber(savesRow?.home_val);
  const aSaves = toFiniteNumber(savesRow?.away_val);

  // Intercepciones (estrictamente desde defense_metrics)
  const intRow = getMetricRow(data.defense_metrics, 'interceptions');
  const hInt = toFiniteNumber(intRow?.home_val);
  const aInt = toFiniteNumber(intRow?.away_val);

  // Entradas (estrictamente desde defense_metrics)
  const tacklesRow = getMetricRow(data.defense_metrics, 'tackles_breakdown');
  const hTackles = sanitizeDisplay(tacklesRow?.home_val);
  const aTackles = sanitizeDisplay(tacklesRow?.away_val);

  const goalsPreventedRow = getMetricRow(data.defense_metrics, 'goals_prevented');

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
    rFmt(formatSigned2(goalsPreventedRow?.home_val), isEs ? 'Goles Prevenidos' : 'Goals Prevented', formatSigned2(goalsPreventedRow?.away_val)),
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
    effectiveMinute: number;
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
    effectiveMinute: number;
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
      const safeMin = Number.isFinite(g.minute) ? g.minute : 0;
      const pRank = getPeriodRank(g.period, safeMin);
      const minDisplay = g.minute_display || `${safeMin}'`;
      rawEvents.push({
        type: 'goal',
        periodRank: pRank,
        effectiveMinute: safeMin,
        minute: safeMin,
        extraMinute: 0,
        minuteDisplay: minDisplay,
        team_id: g.team_id,
        player_name: g.player_name,
        incident_type: g.incident_type || (isEs ? 'Gol' : 'Goal'),
      });
    }
  }

  // Recolectar tarjetas (soportando tiempo añadido y tarjetas post-partido con periodRank = 3)
  if (data.card_incidents && data.card_incidents.length > 0) {
    for (const c of data.card_incidents) {
      const isPostMatch = Boolean(c.is_post_match) || c.minute < 0;
      const extraMin =
        !isPostMatch && c.extra_minute != null && Number.isFinite(c.extra_minute) && c.extra_minute > 0
          ? c.extra_minute
          : 0;
      const periodRank = isPostMatch ? 3 : c.minute <= 45 ? 1 : 2;
      const effectiveMinute = isPostMatch ? 999 : c.minute + extraMin;
      const minDisplay = formatCardMinuteDisplay(c, isEs);
      rawEvents.push({
        type: 'card',
        periodRank,
        effectiveMinute,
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

  // Ordenar estrictamente por periodo, minuto efectivo (minute + extraMinute), minuto base y tiempo extra
  rawEvents.sort((a, b) => {
    if (a.periodRank !== b.periodRank) return a.periodRank - b.periodRank;
    if (a.effectiveMinute !== b.effectiveMinute) return a.effectiveMinute - b.effectiveMinute;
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
    const totalDur = Number.isFinite(gs.total_duration_minutes) ? gs.total_duration_minutes : 90;
    const durSuffix =
      totalDur > 90
        ? (isEs ? 'min efectivos' : 'effective mins')
        : (isEs ? 'min reglamentarios' : 'regulation mins');
    const leadMinStr = Number.isFinite(gs.lead_minutes) ? String(gs.lead_minutes).padStart(2, ' ') : '—';
    const drawMinStr = Number.isFinite(gs.draw_minutes) ? String(gs.draw_minutes).padStart(2, ' ') : '—';
    const trailMinStr = Number.isFinite(gs.trail_minutes) ? String(gs.trail_minutes).padStart(2, ' ') : '—';
    const leadPctStr = Number.isFinite(gs.lead_pct) ? `${gs.lead_pct.toFixed(1)}%` : '—';
    const drawPctStr = Number.isFinite(gs.draw_pct) ? `${gs.draw_pct.toFixed(1)}%` : '—';
    const trailPctStr = Number.isFinite(gs.trail_pct) ? `${gs.trail_pct.toFixed(1)}%` : '—';
    incidentsLines.push(
      sep52Dash,
      `${isEs ? 'ESTADO DE JUEGO' : 'GAME STATE'} (${totalDur} ${durSuffix}):`,
      `  ${(isEs ? 'Ventaja Local:' : 'Home Lead:').padEnd(20, ' ')} ${leadMinStr} min  (${leadPctStr})`,
      `  ${(isEs ? 'Empate:' : 'Draw:').padEnd(20, ' ')} ${drawMinStr} min  (${drawPctStr})`,
      `  ${(isEs ? 'Ventaja Visitante:' : 'Away Lead:').padEnd(20, ' ')} ${trailMinStr} min  (${trailPctStr})`
    );
  }
  incidentsLines.push(sep52);

  // 4. DESGLOSE TEMPORAL (1T / 2T) AGRUPADO POR PERIODO Y PRESERVANDO NULL -> '—'
  const halvesLines: string[] = [];
  if (data.half_period_stats && data.half_period_stats.length > 0) {
    halvesLines.push(isEs ? 'DESGLOSE POR PERIODOS (1T / 2T)' : 'HALF-BY-HALF BREAKDOWN (1H / 2H)', sep52);

    for (const h of data.half_period_stats) {
      const is1T = h.period === '1ST' || h.period === '1T';
      const pLabel = is1T
        ? (isEs ? 'PRIMER TIEMPO' : 'FIRST HALF')
        : (isEs ? 'SEGUNDO TIEMPO' : 'SECOND HALF');

      const hGoals = h.home_goals != null && Number.isFinite(h.home_goals) ? h.home_goals : '—';
      const aGoals = h.away_goals != null && Number.isFinite(h.away_goals) ? h.away_goals : '—';

      const hHalfXg = h.home_xg != null && Number.isFinite(h.home_xg) ? h.home_xg.toFixed(2) : '—';
      const aHalfXg = h.away_xg != null && Number.isFinite(h.away_xg) ? h.away_xg.toFixed(2) : '—';

      const hHalfShots = h.home_shots != null && Number.isFinite(h.home_shots) ? h.home_shots : '—';
      const aHalfShots = h.away_shots != null && Number.isFinite(h.away_shots) ? h.away_shots : '—';
      const hHalfSot = h.home_shots_on_target != null && Number.isFinite(h.home_shots_on_target) ? h.home_shots_on_target : '—';
      const aHalfSot = h.away_shots_on_target != null && Number.isFinite(h.away_shots_on_target) ? h.away_shots_on_target : '—';

      const hHalfFouls = h.home_fouls != null && Number.isFinite(h.home_fouls) ? h.home_fouls : '—';
      const aHalfFouls = h.away_fouls != null && Number.isFinite(h.away_fouls) ? h.away_fouls : '—';

      const hHalfPoss = fmtPct1(h.home_possession);
      const aHalfPoss = fmtPct1(h.away_possession);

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
        hac.left_pct != null && Number.isFinite(hac.left_pct) ? `${hac.left_passes_completed} (${hac.left_pct.toFixed(1)}%)` : '—',
        isEs ? 'Banda Izquierda' : 'Left Wing',
        aac.left_pct != null && Number.isFinite(aac.left_pct) ? `${aac.left_passes_completed} (${aac.left_pct.toFixed(1)}%)` : '—'
      ),
      rFmt(
        hac.center_pct != null && Number.isFinite(hac.center_pct) ? `${hac.center_passes_completed} (${hac.center_pct.toFixed(1)}%)` : '—',
        isEs ? 'Pasillo Central' : 'Central Lane',
        aac.center_pct != null && Number.isFinite(aac.center_pct) ? `${aac.center_passes_completed} (${aac.center_pct.toFixed(1)}%)` : '—'
      ),
      rFmt(
        hac.right_pct != null && Number.isFinite(hac.right_pct) ? `${hac.right_passes_completed} (${hac.right_pct.toFixed(1)}%)` : '—',
        isEs ? 'Banda Derecha' : 'Right Wing',
        aac.right_pct != null && Number.isFinite(aac.right_pct) ? `${aac.right_passes_completed} (${aac.right_pct.toFixed(1)}%)` : '—'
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
        rFmt(hst.penalty, isEs ? 'Penalti' : 'Penalty', ast.penalty)
      );
      if (hst.other > 0 || ast.other > 0) {
        tacticsLines.push(
          rFmt(hst.other, isEs ? 'Otros' : 'Other', ast.other)
        );
      }
      tacticsLines.push(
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
