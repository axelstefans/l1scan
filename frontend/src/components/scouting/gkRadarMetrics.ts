import type { PlayerSeasonStats } from '../../services/api';
import type { RadarMetricCategory, RadarMetricDef } from './scoutingTypes';

export interface RadarCategoryLegendItem {
  category: RadarMetricCategory;
  color: string;
}

export const GK_RADAR_METRICS: RadarMetricDef[] = [
  // Shot-Stopping / Bajo Palos (Crimson Red palette)
  {
    key: 'saves',
    pctKey: 'saves_pct',
    label: 'Saves',
    shortLabel: 'Saves /90',
    category: 'ShotStopping',
    color: '#DC2626',
    hoverColor: '#EF4444',
    decimals: 2,
    rankingStatKey: 'saves',
  },
  {
    key: 'save_pct',
    pctKey: 'save_pct_pct',
    label: 'Save %',
    shortLabel: 'Save %',
    category: 'ShotStopping',
    color: '#EF4444',
    hoverColor: '#F87171',
    isPercentage: true,
    decimals: 1,
    rankingStatKey: 'save_pct',
  },
  {
    key: 'goals_conceded_p90',
    pctKey: 'goals_conceded_p90_pct',
    label: 'Goals Conceded /90',
    shortLabel: 'GC /90',
    category: 'ShotStopping',
    color: '#F43F5E',
    hoverColor: '#FB7185',
    isAlreadyPer90: true,
    decimals: 2,
    isInverted: true,
    rankingStatKey: 'goals_conceded_p90',
  },
  {
    key: 'clean_sheets_rate',
    pctKey: 'clean_sheets_pct',
    label: 'Clean Sheets %',
    shortLabel: 'Clean Sheets %',
    category: 'ShotStopping',
    color: '#E11D48',
    hoverColor: '#FB7185',
    isPercentage: true,
    decimals: 1,
    rankingStatKey: 'clean_sheets_rate',
  },

  // Sweeping & Aerial / Área y Juego Aéreo (Emerald / Teal palette)
  {
    key: 'high_claims',
    pctKey: 'high_claims_pct',
    label: 'High Claims',
    shortLabel: 'High Claims /90',
    category: 'SweepingAerial',
    color: '#059669',
    hoverColor: '#10B981',
    decimals: 2,
    rankingStatKey: 'high_claims',
  },
  {
    key: 'successful_runs_out',
    pctKey: 'successful_runs_out_pct',
    label: 'Successful Runs Out',
    shortLabel: 'Runs Out /90',
    category: 'SweepingAerial',
    color: '#10B981',
    hoverColor: '#34D399',
    decimals: 2,
    rankingStatKey: 'successful_runs_out',
  },
  {
    key: 'punches',
    pctKey: 'punches_pct',
    label: 'Punches',
    shortLabel: 'Punches /90',
    category: 'SweepingAerial',
    color: '#0F766E',
    hoverColor: '#0D9488',
    decimals: 2,
    rankingStatKey: 'punches',
  },

  // Distribution / Juego con los Pies (Deep Sky Blue palette)
  {
    key: 'accurate_passes_percentage',
    pctKey: 'accurate_passes_percentage_pct',
    label: 'Pass Accuracy',
    shortLabel: 'Pass Acc %',
    category: 'Distribution',
    color: '#1D4ED8',
    hoverColor: '#2563EB',
    isPercentage: true,
    decimals: 1,
    rankingStatKey: 'accurate_passes_percentage',
  },
  {
    key: 'accurate_long_balls_percentage',
    pctKey: 'accurate_long_balls_percentage_pct',
    label: 'Long Ball Accuracy %',
    shortLabel: 'Long Balls %',
    category: 'Distribution',
    color: '#2563EB',
    hoverColor: '#3B82F6',
    isPercentage: true,
    decimals: 1,
    rankingStatKey: 'accurate_long_balls_percentage',
  },
  {
    key: 'xt_pass_pos_p90',
    pctKey: 'xt_pass_pos_pct',
    label: 'Pass xT /90',
    shortLabel: 'xT Pass /90',
    category: 'Distribution',
    color: '#0284C7',
    hoverColor: '#38BDF8',
    isAlreadyPer90: true,
    decimals: 3,
    rankingStatKey: 'xt_pass_pos_p90',
  },
];

export const GK_RADAR_SLICE_OPTIONS: string[] = GK_RADAR_METRICS.map((m) => m.key);

export const OPTIONAL_OUTFIELD_XT_RADAR_METRICS: RadarMetricDef[] = [
  {
    key: 'xt_total_pos_p90',
    pctKey: 'xt_total_pos_pct',
    label: 'Total xT /90',
    shortLabel: 'xT Total /90',
    category: 'Passing',
    color: '#0284C7',
    hoverColor: '#38BDF8',
    isAlreadyPer90: true,
    decimals: 3,
    rankingStatKey: 'xt_total_pos_p90',
  },
  {
    key: 'xt_pass_pos_p90',
    pctKey: 'xt_pass_pos_pct',
    label: 'Pass xT /90',
    shortLabel: 'xT Pass /90',
    category: 'Passing',
    color: '#0369A1',
    hoverColor: '#0EA5E9',
    isAlreadyPer90: true,
    decimals: 3,
    rankingStatKey: 'xt_pass_pos_p90',
  },
  {
    key: 'xt_carry_pos_p90',
    pctKey: 'xt_carry_pos_pct',
    label: 'Carry xT /90',
    shortLabel: 'xT Carry /90',
    category: 'Passing',
    color: '#0EA5E9',
    hoverColor: '#7DD3FC',
    isAlreadyPer90: true,
    decimals: 3,
    rankingStatKey: 'xt_carry_pos_p90',
  },
];

export const METRIC_PCT_KEY_OVERRIDES: Record<string, keyof PlayerSeasonStats> = {
  xt_total_pos_p90: 'xt_total_pos_pct',
  xt_pass_pos_p90: 'xt_pass_pos_pct',
  xt_carry_pos_p90: 'xt_carry_pos_pct',
  clean_sheets_rate: 'clean_sheets_pct',
};

export function resolveSelectableRadarMetrics(
  isGoalkeeper: boolean,
  defaultRoleMetrics: RadarMetricDef[]
): RadarMetricDef[] {
  if (isGoalkeeper) {
    return defaultRoleMetrics;
  }
  const existing = new Set(defaultRoleMetrics.map((m) => m.key));
  return [
    ...defaultRoleMetrics,
    ...OPTIONAL_OUTFIELD_XT_RADAR_METRICS.filter((m) => !existing.has(m.key)),
  ];
}

export const GK_RADAR_CATEGORIES: RadarCategoryLegendItem[] = [
  { category: 'ShotStopping', color: '#DC2626' },
  { category: 'SweepingAerial', color: '#059669' },
  { category: 'Distribution', color: '#2563EB' },
];

export const OUTFIELD_RADAR_CATEGORIES: RadarCategoryLegendItem[] = [
  { category: 'Attacking', color: '#DC2626' },
  { category: 'Passing', color: '#2563EB' },
  { category: 'Defending', color: '#059669' },
];

export function isGoalkeeperPosition(positionGroup?: string | null): boolean {
  return positionGroup === 'Goalkeeper';
}

export function resolveRadarMetricsForPlayer(
  isGoalkeeper: boolean,
  cohortRoleGroup: string | null | undefined,
  outfieldMetrics: RadarMetricDef[],
  roleRadarKeys: Record<string, string[]>
): RadarMetricDef[] {
  if (isGoalkeeper) {
    return GK_RADAR_METRICS;
  }
  if (cohortRoleGroup && roleRadarKeys[cohortRoleGroup]) {
    const allowedKeys = new Set(roleRadarKeys[cohortRoleGroup]);
    return outfieldMetrics.filter((m) => allowedKeys.has(m.key));
  }
  return outfieldMetrics;
}

export function resolveLeaderboardStat(
  hoveredMetric: string | null,
  isGoalkeeper: boolean,
  metricsCatalog: RadarMetricDef[]
): string {
  if (!isGoalkeeper) {
    return hoveredMetric || 'accurate_passes_percentage';
  }
  if (!hoveredMetric) {
    return 'saves';
  }
  const metricDef = metricsCatalog.find((m) => m.key === hoveredMetric);
  if (metricDef && metricDef.rankingStatKey) {
    return metricDef.rankingStatKey;
  }
  return 'saves';
}

export function computeMetricNumericValue(
  metric: RadarMetricDef,
  seasonStats?: PlayerSeasonStats | null
): number | null {
  if (!seasonStats) return null;
  let rawVal = seasonStats[metric.key as keyof PlayerSeasonStats] as number | undefined | null;
  if ((rawVal === null || rawVal === undefined) && metric.key === 'expected_goals') {
    rawVal = seasonStats.expected_goals ?? null;
  }
  if (typeof rawVal !== 'number' || Number.isNaN(rawVal) || !Number.isFinite(rawVal)) {
    return null;
  }
  if (metric.isPercentage || metric.isAlreadyPer90) {
    return rawVal;
  }
  const minutes = seasonStats.minutes_played ?? 0;
  if (!Number.isFinite(minutes) || minutes <= 0) {
    return null;
  }
  const minutesDenom = Math.max(minutes, 90);
  return (rawVal / minutesDenom) * 90;
}

export function formatRadarMetricValue(
  metric: RadarMetricDef,
  seasonStats?: PlayerSeasonStats | null,
  options?: { signed?: boolean; fallbackZeroForOutfield?: boolean }
): string {
  const numVal = computeMetricNumericValue(metric, seasonStats);
  if (numVal === null || !Number.isFinite(numVal)) {
    return '—';
  }

  const signPrefix = options?.signed && !metric.isInverted && numVal > 0 ? '+' : '';
  if (metric.isPercentage) {
    const decimals = metric.decimals ?? 1;
    return `${signPrefix}${numVal.toFixed(decimals)}%`;
  }
  const decimals = metric.decimals ?? 2;
  return `${signPrefix}${numVal.toFixed(decimals)}`;
}
