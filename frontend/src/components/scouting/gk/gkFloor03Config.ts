import type { RoleMetricPreset } from '../scoutingTypes';
import { AVAILABLE_METRICS, DEFAULT_METRIC_PRESET, ROLE_METRIC_PRESETS } from '../scoutingConstants';

export interface Floor03MetricOption {
  key: string;
  label: string;
  category: string;
}

export const GK_FLOOR03_MIN_MINUTES = 450;

export const INVERTED_FLOOR03_METRICS = new Set<string>(['goals_conceded_p90']);

export const GK_VOLUME_STAT_KEYS = new Set<string>([
  'saves',
  'high_claims',
  'punches',
  'runs_out',
  'successful_runs_out',
  'clean_sheets',
]);

export const GK_AVAILABLE_METRICS: Floor03MetricOption[] = [
  { key: 'save_pct', label: 'Save %', category: 'Shot Stopping' },
  { key: 'saves', label: 'Saves /90', category: 'Shot Stopping' },
  { key: 'goals_prevented_p90', label: 'Goals Prevented /90', category: 'Shot Stopping' },
  { key: 'xgot_faced_p90', label: 'xGOT Faced /90', category: 'Shot Stopping' },
  { key: 'goals_conceded_p90', label: 'Goals Conc. /90', category: 'Shot Stopping' },
  { key: 'clean_sheets_rate', label: 'Clean Sheets %', category: 'Shot Stopping' },
  { key: 'high_claims', label: 'High Claims /90', category: 'Area & Sweeping' },
  { key: 'punches', label: 'Punches /90', category: 'Area & Sweeping' },
  { key: 'runs_out', label: 'Runs Out /90', category: 'Area & Sweeping' },
  { key: 'accurate_passes_percentage', label: 'Pass Accuracy %', category: 'Distribution' },
  { key: 'accurate_long_balls_percentage', label: 'Long Balls %', category: 'Distribution' },
  { key: 'xt_pass_pos_p90', label: 'xT Pass /90', category: 'Distribution' },
];

export const GK_METRIC_PRESET: RoleMetricPreset = {
  xAxis: 'saves',
  yAxis: 'save_pct',
  beeswarm1: 'goals_prevented_p90',
  beeswarm2: 'high_claims',
  beeswarm3: 'accurate_long_balls_percentage',
};

export const GK_METRIC_KEYS = new Set<string>(GK_AVAILABLE_METRICS.map((m) => m.key));
export const OUTFIELD_METRIC_KEYS = new Set<string>(AVAILABLE_METRICS.map((m) => m.key));

export function isInvertedFloor03Metric(metricKey: string): boolean {
  return INVERTED_FLOOR03_METRICS.has(metricKey);
}

export function resolveAvailableFloor03Metrics(isGkMode: boolean): Floor03MetricOption[] {
  return isGkMode ? GK_AVAILABLE_METRICS : AVAILABLE_METRICS;
}

export function findFloor03MetricOption(metricKey: string): Floor03MetricOption | undefined {
  return (
    GK_AVAILABLE_METRICS.find((m) => m.key === metricKey) ||
    AVAILABLE_METRICS.find((m) => m.key === metricKey)
  );
}

export function resolveFloor03Preset(isGkMode: boolean, role?: string | null): RoleMetricPreset {
  if (isGkMode || role === 'Goalkeeper') {
    return GK_METRIC_PRESET;
  }
  return (role && ROLE_METRIC_PRESETS[role]) || DEFAULT_METRIC_PRESET;
}

export function isGkFloor03Active(
  isGoalkeeper: boolean,
  selectedPositionGroup: string
): boolean {
  if (selectedPositionGroup === 'Goalkeeper') return true;
  if (isGoalkeeper && selectedPositionGroup === 'All Positions') return true;
  return false;
}
