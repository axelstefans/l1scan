import React, { useMemo } from 'react';
import type { ScoutingLang, ScoutingTranslations } from '../../../i18n/scoutingReport';
import { AttackingHalfPitchMarkings } from '../floor02/scoutingFloor02Utils';
import type { GoalkeeperShotFaced, GoalkeeperShotsFaced } from './gkTypes';
import {
  GOAL_FILL,
  GOAL_FILL_OPACITY,
  GOAL_HALO_STROKE_WIDTH,
  GOAL_STROKE,
  GkShotLegend,
  SAVED_FILL,
  SAVED_FILL_OPACITY,
  SAVED_STROKE,
  SAVED_STROKE_OPACITY,
  SAVED_STROKE_WIDTH,
  SHOTS_FACED_SCALE,
  computeShotRadius,
  getShotMetricValue,
  orderShotsForRendering,
} from './gkShotVisuals';

export interface GkShotsFacedCardProps {
  playerName: string;
  shotsFaced: GoalkeeperShotsFaced | null | undefined;
  isLoading: boolean;
  clubPrimaryColor: string;
  lang?: ScoutingLang;
  t: ScoutingTranslations;
}

const formatMetaToken = (val: string | null | undefined): string | null => {
  if (!val) return null;
  return val.replace(/[-_]/g, ' ');
};

export const GkShotsFacedCard: React.FC<GkShotsFacedCardProps> = ({
  playerName,
  shotsFaced,
  isLoading,
  lang,
  t,
}) => {
  const t2 = t.floor2;
  const isEn = lang === 'en' || t2.gkSavedLabel === 'Saved';

  const { savedShots, goalShots } = useMemo(() => {
    const raw = shotsFaced?.shots ?? [];
    const valid = raw.filter((s) => s.coord_x !== null && s.coord_y !== null);
    return orderShotsForRendering(valid);
  }, [shotsFaced]);

  if (isLoading) {
    return (
      <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
        <div className="flex flex-col items-center justify-center text-center mb-2 gap-1">
          <div className="h-3.5 w-36 bg-slate-200 rounded animate-pulse" />
          <div className="h-2.5 w-32 bg-slate-200 rounded animate-pulse mt-0.5" />
          <div className="h-2.5 w-24 bg-slate-200 rounded animate-pulse mt-1" />
        </div>
        <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto rounded bg-slate-100 animate-pulse" />
      </div>
    );
  }

  const summary = shotsFaced?.summary;
  const totalSot = summary?.total_sot ?? 0;
  const goalsConceded = summary?.goals_conceded ?? 0;
  const subtitleText = isEn
    ? `${totalSot} SOT · ${goalsConceded} Goals`
    : `${totalSot} rem. arco · ${goalsConceded} goles`;

  const hasShots = savedShots.length + goalShots.length > 0;

  const renderShotCircle = (shot: GoalkeeperShotFaced, idx: number, isGoal: boolean) => {
    const rawX = shot.coord_x ?? 0;
    const rawY = shot.coord_y ?? 50;
    // Align 18-yard box at 16.5m (15.714% of 105m pitch length), matching backend EIGHTEEN_YARD_MAX_X
    const xSvg = Math.max(1.2, Math.min(66.8, (rawY / 100) * 68));
    const ySvg = Math.max(0.8, Math.min(52.0, (rawX / 100) * 105));

    const metricVal = getShotMetricValue(shot);
    const r = computeShotRadius(metricVal, SHOTS_FACED_SCALE.rMin, SHOTS_FACED_SCALE.rMax);
    const outcomeLabel = isGoal ? t2.gkGoalLabel : t2.gkSavedLabel;
    const tooltipText = [
      outcomeLabel,
      formatMetaToken(shot.situation),
      formatMetaToken(shot.body_part),
      formatMetaToken(shot.goal_mouth_location),
    ]
      .filter(Boolean)
      .join(' · ');

    if (isGoal) {
      return (
        <circle
          key={`gk-sot-goal-${shot.match_id}-${idx}`}
          cx={xSvg}
          cy={ySvg}
          r={r}
          fill={GOAL_FILL}
          fillOpacity={GOAL_FILL_OPACITY}
          stroke={GOAL_STROKE}
          strokeWidth={GOAL_HALO_STROKE_WIDTH}
        >
          <title>{tooltipText}</title>
        </circle>
      );
    }

    return (
      <circle
        key={`gk-sot-save-${shot.match_id}-${idx}`}
        cx={xSvg}
        cy={ySvg}
        r={r}
        fill={SAVED_FILL}
        fillOpacity={SAVED_FILL_OPACITY}
        stroke={SAVED_STROKE}
        strokeWidth={SAVED_STROKE_WIDTH}
        strokeOpacity={SAVED_STROKE_OPACITY}
      >
        <title>{tooltipText}</title>
      </circle>
    );
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      <div className="flex flex-col items-center justify-center text-center mb-2 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t2.gkShotsFacedTitle}
        </div>
        <p className="text-[10.5px] font-medium text-[#64748B] font-sans mt-0.5 tabular-nums">
          {subtitleText}
        </p>
        <GkShotLegend savedLabel={t2.gkSavedLabel} goalLabel={t2.gkGoalLabel} />
      </div>

      <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto overflow-visible">
        <svg viewBox="-1 -2.5 70 56" className="w-full h-full block pointer-events-auto overflow-visible">
          <AttackingHalfPitchMarkings />

          {!hasShots && (
            <text
              x="34"
              y="28"
              textAnchor="middle"
              dominantBaseline="central"
              fill="#94a3b8"
              fontSize="3.2"
              fontWeight="500"
            >
              {t2.gkNoShotsFaced}
            </text>
          )}

          {/* Layer 1: Saves ordered largest -> smallest xG */}
          {savedShots.map((shot, idx) => renderShotCircle(shot, idx, false))}

          {/* Layer 2: Goals always on top with crisp white halo */}
          {goalShots.map((shot, idx) => renderShotCircle(shot, idx, true))}
        </svg>
      </div>
    </div>
  );
};

export default GkShotsFacedCard;
