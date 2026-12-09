import type { TeamMetricEntry } from '../../api';
import { formatGoalDiffSign, formatMarkdownTable } from '../reportFormatters';
import type {
  ClubReportData,
  RadarDimDef,
  TacticalRadarAxisReport,
} from '../reportTypes';

/** Six core Liga 1 tactical radar dimensions aligned 1:1 with TeamTacticalRadar (strict NULL preservation). */
export const TACTICAL_RADAR_DIMS: RadarDimDef[] = [
  {
    key: 'field_tilt',
    name: 'Posesión Campo Rival (Field Tilt)',
    shortName: 'Field Tilt',
    extractor: (t) => t.field_tilt ?? t.field_tilt_pct ?? null,
    format: (v) => `${v.toFixed(1)}%`,
    higherIsBetter: true,
  },
  {
    key: 'verticality',
    name: 'Verticalidad',
    shortName: 'Verticalidad',
    extractor: (t) => t.verticality_ratio_pct ?? null,
    format: (v) => `${v.toFixed(1)}%`,
    higherIsBetter: true,
  },
  {
    key: 'progressive_passes',
    name: 'Pases al Último Tercio / PJ',
    shortName: 'Pases Últ. 3ro / PJ',
    extractor: (t) =>
      t.final_third_passes_per_match ??
      t.final_third_passes_p90 ??
      (t.matches_played > 0 && t.passes_into_final_third != null
        ? t.passes_into_final_third / t.matches_played
        : null),
    format: (v) => `${v.toFixed(1)} / pj`,
    higherIsBetter: true,
  },
  {
    key: 'shot_quality',
    name: 'Calidad de Remate (np-xG/tiro)',
    shortName: 'np-xG / Tiro',
    extractor: (t) => t.npxg_per_shot ?? null,
    format: (v) => `${v.toFixed(2)} xG`,
    higherIsBetter: true,
  },
  {
    key: 'set_piece_xg',
    name: 'xG a Balón Parado',
    shortName: 'xG Balón Parado',
    extractor: (t) =>
      t.set_piece_xg_per_match ??
      t.set_piece_xg_p90 ??
      (t.matches_played > 0 && t.set_piece_xg != null ? t.set_piece_xg / t.matches_played : null),
    format: (v) => `${v.toFixed(2)} xG / pj`,
    higherIsBetter: true,
  },
  {
    key: 'high_recoveries',
    name: 'Recuperaciones Altas / PJ',
    shortName: 'Recup. Altas / PJ',
    extractor: (t) =>
      t.high_recoveries_per_match ??
      (t.matches_played > 0 ? t.high_recoveries / t.matches_played : null),
    format: (v) => `${v.toFixed(1)} / pj`,
    higherIsBetter: true,
  },
];

/**
 * Computes Liga 1 cohort rankings and mid-rank percentiles across `TACTICAL_RADAR_DIMS`
 * for the selected club, preserving null values cleanly.
 */
export function calculateTacticalRadarCohort(
  activeTeam: TeamMetricEntry,
  teams?: TeamMetricEntry[]
): TacticalRadarAxisReport[] {
  if (!teams || teams.length === 0) {
    return [];
  }

  return TACTICAL_RADAR_DIMS.map((dim) => {
    const validCohort: { team_id: number; val: number }[] = [];
    for (const t of teams) {
      if (t.matches_played <= 0) continue;
      const v = dim.extractor(t);
      if (v != null && Number.isFinite(v)) {
        validCohort.push({ team_id: t.team_id, val: v });
      }
    }

    const activeRaw = activeTeam.matches_played > 0 ? dim.extractor(activeTeam) : null;
    const activeVal = activeRaw != null && Number.isFinite(activeRaw) ? activeRaw : null;
    const n = validCohort.length;

    if (activeVal === null || n === 0) {
      return {
        name: dim.name,
        valueFormatted: '—',
        percentile: null,
        rank: null,
        cohortSize: n,
      };
    }

    let betterCount = 0;
    let equalCount = 0;
    for (const entry of validCohort) {
      if (entry.val === activeVal) {
        equalCount++;
      } else if (dim.higherIsBetter ? entry.val > activeVal : entry.val < activeVal) {
        betterCount++;
      }
    }

    const rank = betterCount + 1;
    const midRank = betterCount + (equalCount + 1) / 2;
    const percentile = n > 1 ? Math.round(((n - midRank) / (n - 1)) * 100) : 50;

    return {
      name: dim.name,
      valueFormatted: dim.format(activeVal),
      percentile,
      rank,
      cohortSize: n,
    };
  });
}

/** Builds institutional report header lines including sample record and active filters. */
export function buildInstitutionalHeaderLines(data: ClubReportData): string[] {
  const teamNameUpper = (data.teamName || 'CLUB').toUpperCase();
  const gdStr = formatGoalDiffSign(data.record.goalDifference);

  const activeFilters: string[] = [];
  if (data.isNonDefaultVenue) {
    activeFilters.push(`Sede: ${data.venueLabel}`);
  }
  if (data.isNonDefaultContext) {
    activeFilters.push(`Contexto: ${data.contextLabel}`);
  }
  if (data.isNonDefaultPerspective) {
    activeFilters.push(`Perspectiva: ${data.perspectiveLabel}`);
  }

  return [
    `# REPORTE DE RENDIMIENTO TÁCTICO: ${teamNameUpper}`,
    `Competición: Liga 1 2026 (${data.tournamentLabel}) | Fecha: ${data.dateStr}`,
    `Muestra: ${data.record.matchesPlayed} PJ (${data.record.wins}V - ${data.record.draws}E - ${data.record.losses}D) | Puntos: ${data.record.points} | Goles: ${data.record.goalsScored} GF : ${data.record.goalsConceded} GC (${gdStr})`,
    ...(activeFilters.length > 0 ? [`Filtros activos: ${activeFilters.join(' | ')}`] : []),
    ...(data.matchContextLines && data.matchContextLines.length > 0
      ? data.matchContextLines
      : []),
  ];
}

/** Builds Section 1 Markdown lines: Liga 1 style profile percentile table. */
export function buildTacticalStyleSectionLines(data: ClubReportData): string[] {
  const rows =
    data.tacticalRadarAxes && data.tacticalRadarAxes.length > 0
      ? data.tacticalRadarAxes.map((axis) => [
          axis.name,
          axis.valueFormatted,
          axis.percentile != null ? `Pctl ${axis.percentile}` : '—',
          axis.rank != null && axis.cohortSize > 0 ? `#${axis.rank} de ${axis.cohortSize}` : '—',
        ])
      : [['Sin datos de radar para la cohorte activa', '—', '—', '—']];

  return [
    '### 1. PERFIL DE ESTILO (PERCENTILES LIGA 1)',
    ...formatMarkdownTable(
      ['Dimensión Táctica', 'Valor Equipo', 'Percentil Liga', 'Rango Liga'],
      [':---', ':---:', ':---:', ':---:'],
      rows
    ),
  ];
}
