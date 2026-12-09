import type { RefereeSummary, RefereeMatchItem } from '../types/referee';

export interface RefereeReportData {
  referee: RefereeSummary;
  recentMatches: RefereeMatchItem[];
  tournament?: 'all' | 'Apertura' | 'Clausura';
}

const fmtNum = (val: number | null | undefined, decimals: number): string =>
  typeof val === 'number' && Number.isFinite(val) ? val.toFixed(decimals) : '—';

/**
 * Builds a clean, quantitative markdown report for a referee matching the refined specification.
 */
export function buildRefereeReport(data: RefereeReportData): string {
  const { referee, recentMatches, tournament = 'all' } = data;

  const statsMatches = referee.stats_matches_count ?? referee.matches_count;
  const stats1tMatches = referee.stats_1t_matches_count ?? statsMatches;
  const hasOver45Pct =
    typeof referee.over_4_5_cards_pct === 'number' &&
    Number.isFinite(referee.over_4_5_cards_pct);
  const over45Count =
    hasOver45Pct && statsMatches > 0
      ? Math.round((referee.over_4_5_cards_pct! / 100) * statsMatches)
      : null;

  const hasHomeCardsPct =
    typeof referee.home_cards_pct === 'number' && Number.isFinite(referee.home_cards_pct);
  const homeCardsStr = hasHomeCardsPct ? `${referee.home_cards_pct!.toFixed(0)}%` : '—';
  const awayCardsStr = hasHomeCardsPct ? `${(100 - referee.home_cards_pct!).toFixed(0)}%` : '—';

  // Format up to 5 recent matches
  const matchesToFormat = recentMatches.slice(0, 5);
  const matchesList = matchesToFormat
    .map((m, idx) => {
      const lineTag =
        m.over_4_5_cards === null ? '—' : m.over_4_5_cards ? 'OVER 4.5' : 'UNDER 4.5';
      const matchDate = m.date ? m.date.slice(0, 10) : '—';
      const roundStr = m.round ? ` F${m.round}` : '';
      const homeName = m.home_team.name;
      const awayName = m.away_team.name;
      const totalCards =
        m.yellow_cards !== null && m.red_cards !== null ? m.yellow_cards + m.red_cards : '—';
      const yellowStr = m.yellow_cards !== null ? String(m.yellow_cards) : '—';
      const redStr = m.red_cards !== null ? String(m.red_cards) : '—';
      const y1t =
        m.yellow_cards_split?.first_half !== null && m.yellow_cards_split?.first_half !== undefined
          ? String(m.yellow_cards_split.first_half)
          : '—';
      const y2t =
        m.yellow_cards_split?.second_half !== null && m.yellow_cards_split?.second_half !== undefined
          ? String(m.yellow_cards_split.second_half)
          : '—';
      const scoreStr = `${m.home_score ?? '—'}-${m.away_score ?? '—'}`;
      const foulsStr = m.fouls !== null ? String(m.fouls) : '—';

      return `${idx + 1}. [${lineTag}] [${matchDate} - ${m.tournament}${roundStr}] ${homeName} ${scoreStr} ${awayName}\n   Tarjetas: ${totalCards} (${yellowStr} 🟨 [1T: ${y1t} | 2T: ${y2t}] + ${redStr} 🟥) | Penales: ${m.penalties} | Faltas: ${foulsStr}`;
    })
    .join('\n');

  const over45PctStr = hasOver45Pct ? `${fmtNum(referee.over_4_5_cards_pct, 1)}%` : '—';
  const over45Detail =
    over45Count !== null ? ` (${over45Count} de ${statsMatches} PJ)` : '';

  const hasOver15Pct =
    typeof referee.over_1_5_cards_1t_pct === 'number' &&
    Number.isFinite(referee.over_1_5_cards_1t_pct);
  const over15PctStr = hasOver15Pct ? `${fmtNum(referee.over_1_5_cards_1t_pct, 1)}%` : '—';
  const over15Detail =
    hasOver15Pct && stats1tMatches > 0
      ? ` (${referee.over_1_5_cards_1t_count} de ${stats1tMatches} PJ)`
      : '';

  const competitionLabel =
    tournament && tournament !== 'all' ? `Liga 1 2026 (${tournament})` : 'Liga 1 2026';
  const sampleNote =
    referee.is_sample_sufficient === false && referee.sample_label
      ? ` (${referee.sample_label})`
      : '';
  const recentHeader =
    matchesToFormat.length === 1
      ? 'ÚLTIMO 1 PARTIDO DIRIGIDO'
      : `ÚLTIMOS ${matchesToFormat.length} PARTIDOS DIRIGIDOS`;

  return `# REPORTE ARBITRAL: ${referee.name.toUpperCase()}
Competición: ${competitionLabel} | Partidos Dirigidos: ${referee.matches_count}${sampleNote} | Rango: ${referee.category || 'FIFA / CONAR'}

---

### 1. MÉTRICAS CONSOLIDADAS
- Tarjetas / PJ: ${fmtNum(referee.cards_avg, 2)} (${fmtNum(referee.yellow_cards_avg, 2)} 🟨 + ${fmtNum(referee.red_cards_avg, 2)} 🟥) | Rojas Totales: ${referee.red_cards_total} (${fmtNum(referee.red_cards_avg, 2)} / pj)
- Faltas Cobradas: ${fmtNum(referee.fouls_avg, 1)} / pj | Penales Sancionados: ${referee.penalties_total} en ${referee.matches_count} PJ (${fmtNum(referee.penalties_avg, 2)} / pj)
- Cumplimiento Línea +4.5 Tarjetas: ${over45PctStr}${over45Detail}
- Tarjetas 1T vs 2T: ${fmtNum(referee.cards_1t_avg, 1)} en 1T vs ${fmtNum(referee.cards_2t_avg, 1)} en 2T | Línea +1.5 Tarjetas 1T: ${over15PctStr}${over15Detail}
- Sesgo Disciplinario: ${homeCardsStr} Local | ${awayCardsStr} Visita

---

### 2. ${recentHeader}
${matchesList || 'No hay partidos registrados en la muestra actual.'}`;
}
