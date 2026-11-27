import React from 'react';
import type { GoalkeeperGoalMouthZone, GoalkeeperShotFaced } from './gkTypes';

// Shared minimalist hierarchy on white across Shots Faced & Goal Mouth
export const SAVED_FILL = '#94a3b8';
export const SAVED_FILL_OPACITY = 0.34;
export const SAVED_STROKE = '#64748b';
export const SAVED_STROKE_WIDTH = 0.12;
export const SAVED_STROKE_OPACITY = 0.22;

export const GOAL_FILL = '#e11d48';
export const GOAL_FILL_OPACITY = 0.96;
export const GOAL_STROKE = '#ffffff';
export const GOAL_HALO_STROKE_WIDTH = 0.35;
export const GOAL_RADIUS_MULTIPLIER = 1.14;

export const SHOTS_FACED_SCALE = { rMin: 0.65, rMax: 1.85 } as const;
export const GOAL_MOUTH_BG_SCALE = { rMin: 0.8, rMax: 1.8 } as const;

export const GOAL_MOUTH_MIN_SAMPLE = 10;
export const GOAL_MOUTH_WEAK_THRESHOLD = 65;

/**
 * Returns the shot quality metric used to scale circle radius by area (r ∝ √metric).
 */
export const getShotMetricValue = (shot: GoalkeeperShotFaced): number | null => {
  const val = shot.xg;
  return typeof val === 'number' && Number.isFinite(val) ? val : null;
};

/** Area-proportional radius scale (~1:3 ratio rMin : rMax). */
export const computeShotRadius = (
  metricValue: number | null,
  rMin: number,
  rMax: number
): number => {
  if (metricValue === null || !Number.isFinite(metricValue)) return rMin;
  const clamped = Math.min(Math.max(metricValue, 0), 1);
  return rMin + Math.sqrt(clamped) * (rMax - rMin);
};

/**
 * Separates saves and goals, sorting each group descending by xG so smaller circles
 * render on top of larger circles within each layer, and goals always render above saves.
 */
export const orderShotsForRendering = (
  shots: GoalkeeperShotFaced[]
): { savedShots: GoalkeeperShotFaced[]; goalShots: GoalkeeperShotFaced[] } => {
  const byXgDesc = (a: GoalkeeperShotFaced, b: GoalkeeperShotFaced) =>
    (getShotMetricValue(b) ?? 0) - (getShotMetricValue(a) ?? 0);
  const savedShots = shots.filter((s) => !s.is_goal).sort(byXgDesc);
  const goalShots = shots.filter((s) => s.is_goal).sort(byXgDesc);
  return { savedShots, goalShots };
};

export interface GoalMouthZoneDiagnosis {
  lowestQualified: GoalkeeperGoalMouthZone | null;
  weakZoneKey: GoalkeeperGoalMouthZone['zone'] | null;
}

/**
 * Identifies the lowest-save-rate zone among qualified zones (>= 10 shots).
 * Flags it as a weak spot only when its save rate is strictly below 65%.
 */
export const evaluateGoalMouthZones = (
  zones: GoalkeeperGoalMouthZone[]
): GoalMouthZoneDiagnosis => {
  const qualified = zones.filter(
    (z) => z.shots >= GOAL_MOUTH_MIN_SAMPLE && z.save_pct !== null && Number.isFinite(z.save_pct)
  );
  if (qualified.length === 0) {
    return { lowestQualified: null, weakZoneKey: null };
  }
  const sorted = [...qualified].sort((a, b) => {
    const pctDiff = (a.save_pct as number) - (b.save_pct as number);
    if (Math.abs(pctDiff) > 1e-6) return pctDiff;
    return b.shots - a.shots;
  });
  const lowestQualified = sorted[0];
  const isWeak = (lowestQualified.save_pct as number) < GOAL_MOUTH_WEAK_THRESHOLD;
  return {
    lowestQualified,
    weakZoneKey: isWeak ? lowestQualified.zone : null,
  };
};

const ZONE_LABELS_EN: Record<GoalkeeperGoalMouthZone['zone'], string> = {
  'high-left': 'Top left',
  'high-centre': 'Top centre',
  'high-right': 'Top right',
  'low-left': 'Low left',
  'low-centre': 'Low centre',
  'low-right': 'Low right',
};

const ZONE_LABELS_ES: Record<GoalkeeperGoalMouthZone['zone'], string> = {
  'high-left': 'Arriba izq.',
  'high-centre': 'Arriba centro',
  'high-right': 'Arriba der.',
  'low-left': 'Abajo izq.',
  'low-centre': 'Abajo centro',
  'low-right': 'Abajo der.',
};

export const formatGoalMouthZoneLabel = (
  zone: GoalkeeperGoalMouthZone['zone'],
  isEn: boolean
): string => (isEn ? ZONE_LABELS_EN[zone] : ZONE_LABELS_ES[zone]);

export interface GkShotLegendProps {
  savedLabel: string;
  goalLabel: string;
}

/** Minimalist 2-item single-row legend on white for Shots Faced. */
export const GkShotLegend: React.FC<GkShotLegendProps> = ({ savedLabel, goalLabel }) => (
  <div className="flex items-center justify-center flex-nowrap whitespace-nowrap gap-3.5 mt-1 text-[10px] leading-none text-[#64748B] font-medium">
    <span className="inline-flex items-center shrink-0">
      <span
        className="inline-block w-2 h-2 rounded-full mr-1.5 border"
        style={{
          backgroundColor: 'rgba(148, 163, 184, 0.36)',
          borderColor: 'rgba(100, 116, 139, 0.24)',
        }}
      />
      {savedLabel}
    </span>

    <span className="inline-flex items-center shrink-0">
      <span
        className="inline-block w-2 h-2 rounded-full mr-1.5 border border-white shadow-[0_0_0_1px_rgba(225,29,72,0.32)]"
        style={{ backgroundColor: GOAL_FILL }}
      />
      {goalLabel}
    </span>
  </div>
);
