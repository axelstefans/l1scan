import React, { useMemo } from 'react';
import type { ScoutingLang, ScoutingTranslations } from '../../../i18n/scoutingReport';
import { AttackingHalfPitchMarkings } from '../floor02/scoutingFloor02Utils';
import type { GoalkeeperSweeperActions, GoalkeeperSweeperEvent } from './gkTypes';

export interface GkSweeperCardProps {
  playerName: string;
  sweeperActions: GoalkeeperSweeperActions | null | undefined;
  isLoading: boolean;
  clubPrimaryColor?: string;
  lang?: ScoutingLang;
  t: ScoutingTranslations;
}

const formatActionType = (actionType: string | null | undefined, fallback: string): string => {
  if (!actionType) return fallback;
  return actionType.replace(/[-_]/g, ' ');
};

export const GkSweeperCard: React.FC<GkSweeperCardProps> = ({
  playerName,
  sweeperActions,
  isLoading,
  t,
}) => {
  const t2 = t.floor2;

  const { boxControlEvents, sweeperEvents } = useMemo<{
    boxControlEvents: GoalkeeperSweeperEvent[];
    sweeperEvents: GoalkeeperSweeperEvent[];
  }>(() => {
    const raw = sweeperActions?.events ?? [];
    const boxControl: GoalkeeperSweeperEvent[] = [];
    const sweeper: GoalkeeperSweeperEvent[] = [];
    raw.forEach((ev) => {
      if (ev.is_outside_box) {
        sweeper.push(ev);
      } else {
        boxControl.push(ev);
      }
    });
    return { boxControlEvents: boxControl, sweeperEvents: sweeper };
  }, [sweeperActions]);

  if (isLoading) {
    return (
      <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
        <div className="flex flex-col items-center justify-center text-center mb-2 gap-1">
          <div className="h-3.5 w-36 bg-slate-200 rounded animate-pulse" />
          <div className="h-2.5 w-44 bg-slate-200 rounded animate-pulse mt-0.5" />
          <div className="h-2.5 w-28 bg-slate-200 rounded animate-pulse mt-1" />
        </div>
        <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto rounded bg-slate-100 animate-pulse" />
      </div>
    );
  }

  const summary = sweeperActions?.summary;
  const totalFiltered = summary?.total_filtered ?? 0;
  const outsideBoxSweeper = summary?.outside_box_sweeper ?? 0;
  const sweeperP90 =
    typeof summary?.sweeper_p90 === 'number' && Number.isFinite(summary.sweeper_p90)
      ? summary.sweeper_p90
      : null;

  const hasEvents = boxControlEvents.length + sweeperEvents.length > 0;

  // True 180° rotation placing own goal at top (y_svg = 0), matching Shots Faced
  // and Goal Mouth (shooter's view: GK right flank -> left of canvas, GK left flank -> right).
  // 18-yard box line sits at y_svg = 16.5m (ev.x = 15.714% of 105m), matching backend EIGHTEEN_YARD_MAX_X.
  const projectGoalTopHalfPoint = (ev: GoalkeeperSweeperEvent) => ({
    cx: Math.max(1.2, Math.min(66.8, (ev.y / 100) * 68)),
    cy: Math.max(0.8, Math.min(52.0, (ev.x / 100) * 105)),
  });

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      <div className="flex flex-col items-center justify-center text-center mb-2 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t2.gkSweeperTitle}
        </div>
        <p className="text-[10.5px] font-medium text-[#64748B] font-sans mt-0.5 tabular-nums">
          {t2.gkSweeperSubtitle(totalFiltered, outsideBoxSweeper, sweeperP90)}
        </p>
        <div className="flex items-center justify-center flex-nowrap whitespace-nowrap gap-3.5 mt-1 text-[10px] leading-none text-[#64748B] font-medium">
          <span className="inline-flex items-center shrink-0">
            <span
              className="inline-block w-2 h-2 rounded-full mr-1.5"
              style={{
                backgroundColor: 'rgba(37, 99, 235, 0.22)',
              }}
            />
            {t2.gkBoxControlLegend}
          </span>
          <span className="inline-flex items-center shrink-0">
            <span
              className="inline-block w-2 h-2 rounded-full mr-1.5 border border-white shadow-[0_0_0_1px_rgba(37,99,235,0.35)]"
              style={{ backgroundColor: '#2563EB' }}
            />
            {t2.gkSweeperLegend}
          </span>
        </div>
      </div>

      <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto overflow-visible">
        <svg viewBox="-1 -2.5 70 56" className="w-full h-full block pointer-events-auto overflow-visible">
          <AttackingHalfPitchMarkings />

          {!hasEvents && (
            <text
              x="34"
              y="28"
              textAnchor="middle"
              dominantBaseline="central"
              fill="#94a3b8"
              fontSize="3.2"
              fontWeight="500"
            >
              {t2.gkNoSweeperData}
            </text>
          )}

          {/* Layer 1: Box Control (outside 6-yd, inside 18-yd) as soft translucent blue cloud */}
          {boxControlEvents.map((ev, idx) => {
            const { cx, cy } = projectGoalTopHalfPoint(ev);
            const actionLabel = formatActionType(ev.action_type, t2.gkDefensiveActionFallback);
            return (
              <circle
                key={`gk-box-${idx}`}
                cx={cx}
                cy={cy}
                r={1.1}
                fill="#2563EB"
                fillOpacity={0.20}
                stroke="none"
              >
                <title className="export-ignore">{`${actionLabel} · ${t2.gkBoxControlLegend}`}</title>
              </circle>
            );
          })}

          {/* Layer 2: Pure Sweeper actions (outside 18-yd box) in solid blue with crisp white halo */}
          {sweeperEvents.map((ev, idx) => {
            const { cx, cy } = projectGoalTopHalfPoint(ev);
            const actionLabel = formatActionType(ev.action_type, t2.gkDefensiveActionFallback);
            return (
              <circle
                key={`gk-swp-${idx}`}
                cx={cx}
                cy={cy}
                r={1.85}
                fill="#2563EB"
                fillOpacity={0.96}
                stroke="#ffffff"
                strokeWidth={0.42}
              >
                <title className="export-ignore">{`${actionLabel} · ${t2.gkSweeperLegend}`}</title>
              </circle>
            );
          })}
        </svg>
      </div>
    </div>
  );
};

export default GkSweeperCard;
