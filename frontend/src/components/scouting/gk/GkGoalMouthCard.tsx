import React, { useId, useMemo } from 'react';
import type { ScoutingLang, ScoutingTranslations } from '../../../i18n/scoutingReport';
import type {
  GoalkeeperGoalMouthZone,
  GoalkeeperShotFaced,
  GoalkeeperShotsFaced,
} from './gkTypes';
import {
  GOAL_FILL,
  GOAL_MOUTH_BG_SCALE,
  GOAL_MOUTH_MIN_SAMPLE,
  GOAL_MOUTH_WEAK_THRESHOLD,
  computeShotRadius,
  evaluateGoalMouthZones,
  formatGoalMouthZoneLabel,
  getShotMetricValue,
  orderShotsForRendering,
} from './gkShotVisuals';

export interface GkGoalMouthCardProps {
  playerName: string;
  shotsFaced: GoalkeeperShotsFaced | null | undefined;
  minutesPlayed?: number | null;
  isLoading: boolean;
  clubPrimaryColor: string;
  lang?: ScoutingLang;
  t: ScoutingTranslations;
}

const ZONE_ORDER: GoalkeeperGoalMouthZone['zone'][] = [
  'high-left',
  'high-centre',
  'high-right',
  'low-left',
  'low-centre',
  'low-right',
];

// Calibrated bounds verified against Liga 1 2026 SOT goal_mouth_location zones:
// left: [51.8..54.7], centre: [48.2..51.8], right: [45.3..48.1]
// high: [20.2..36.7], low: [0.6..19.6]
const GM_Y_LEFT = 55.4;
const GM_Y_RIGHT = 44.6;
const GM_Z_MAX = 39.8;
const GOAL_W = 100;
const GOAL_H = 42;
const CELL_W = GOAL_W / 3;
const CELL_H = GOAL_H / 2;

const projectGoalMouthPoint = (gmY: number, gmZ: number): { cx: number; cy: number } => {
  const normX = (GM_Y_LEFT - gmY) / (GM_Y_LEFT - GM_Y_RIGHT);
  const normZ = gmZ / GM_Z_MAX;
  return {
    cx: Math.max(2, Math.min(GOAL_W - 2, normX * GOAL_W)),
    cy: Math.max(2, Math.min(GOAL_H - 1.5, (1 - normZ) * GOAL_H)),
  };
};

export const GkGoalMouthCard: React.FC<GkGoalMouthCardProps> = ({
  playerName,
  shotsFaced,
  minutesPlayed,
  isLoading,
  lang,
  t,
}) => {
  const t2 = t.floor2;
  const isEn = lang === 'en' || t2.gkSavedLabel === 'Saved';
  const clipId = useId();

  const { savedShots, goalShots } = useMemo(() => {
    const raw = shotsFaced?.shots ?? [];
    const valid = raw.filter((s) => s.goal_mouth_y !== null && s.goal_mouth_z !== null);
    return orderShotsForRendering(valid);
  }, [shotsFaced]);

  const orderedZones = useMemo<GoalkeeperGoalMouthZone[]>(() => {
    const byZone = new Map<string, GoalkeeperGoalMouthZone>();
    (shotsFaced?.goal_mouth_zones ?? []).forEach((z) => {
      byZone.set(z.zone, z);
    });
    return ZONE_ORDER.map(
      (zKey) =>
        byZone.get(zKey) ?? {
          zone: zKey,
          shots: 0,
          saved: 0,
          goals: 0,
          save_pct: null,
        }
    );
  }, [shotsFaced]);

  const { lowestQualified, weakZoneKey } = useMemo(
    () => evaluateGoalMouthZones(orderedZones),
    [orderedZones]
  );

  if (isLoading) {
    return (
      <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
        <div className="flex flex-col items-center justify-center text-center mb-2 gap-1">
          <div className="h-3.5 w-36 bg-slate-200 rounded animate-pulse" />
          <div className="h-2.5 w-36 bg-slate-200 rounded animate-pulse mt-0.5" />
        </div>
        <div className="w-full max-w-[235px] mx-auto flex-1 flex flex-col justify-center gap-2.5">
          <div className="w-full aspect-[106/48] rounded bg-slate-100 animate-pulse" />
          <div className="h-2.5 w-40 mx-auto bg-slate-100 rounded animate-pulse" />
          <div className="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-9 bg-slate-100 rounded animate-pulse" />
            ))}
          </div>
        </div>
      </div>
    );
  }

  const summary = shotsFaced?.summary;
  const totalSot = summary?.total_sot ?? 0;
  const savedTotal = summary?.saved ?? 0;
  const goalsConcededRaw = summary?.goals_conceded ?? 0;
  const savePctStr =
    typeof summary?.save_pct === 'number' && Number.isFinite(summary.save_pct)
      ? `${summary.save_pct.toFixed(1)}%`
      : '—';

  const subtitleText = isEn
    ? `${savedTotal}/${totalSot} saved · ${savePctStr}`
    : `${savedTotal}/${totalSot} atajados · ${savePctStr}`;

  // Post-shot Flashscore xGOT 3-KPI strip (exact arithmetic: Expected - Conceded = Prevented)
  const hasXgot =
    summary?.xgot_faced !== undefined &&
    summary?.xgot_faced !== null &&
    Number.isFinite(summary.xgot_faced) &&
    summary?.goals_prevented !== undefined &&
    summary?.goals_prevented !== null &&
    Number.isFinite(summary.goals_prevented);

  const xgotFaced = hasXgot ? (summary!.xgot_faced as number) : null;
  const goalsPrevented = hasXgot ? (summary!.goals_prevented as number) : null;
  const kpiConceded: number | null =
    hasXgot && xgotFaced !== null && goalsPrevented !== null
      ? Math.round(xgotFaced - goalsPrevented)
      : totalSot > 0
      ? goalsConcededRaw
      : null;
  const hasConcededDiff = hasXgot && kpiConceded !== null && kpiConceded !== goalsConcededRaw;
  const xgotMinutes = summary?.xgot_minutes ?? 0;
  const isPartialXgotSample =
    typeof minutesPlayed === 'number' &&
    minutesPlayed > 0 &&
    xgotMinutes > 0 &&
    xgotMinutes < minutesPlayed;

  const preventedFormatted =
    goalsPrevented === null
      ? '—'
      : goalsPrevented > 0
      ? `+${goalsPrevented.toFixed(1)}`
      : goalsPrevented < 0
      ? `−${Math.abs(goalsPrevented).toFixed(1)}`
      : '0.0';

  const preventedBadgeClass =
    goalsPrevented === null || goalsPrevented === 0
      ? 'bg-slate-50 border border-slate-200 text-slate-600'
      : goalsPrevented > 0
      ? 'bg-emerald-50 border border-emerald-200 text-emerald-700'
      : 'bg-rose-50 border border-rose-200 text-rose-600';

  const renderBackgroundShot = (shot: GoalkeeperShotFaced, idx: number, isGoal: boolean) => {
    const { cx, cy } = projectGoalMouthPoint(shot.goal_mouth_y ?? 50, shot.goal_mouth_z ?? 15);
    const metricVal = getShotMetricValue(shot);
    const r = computeShotRadius(metricVal, GOAL_MOUTH_BG_SCALE.rMin, GOAL_MOUTH_BG_SCALE.rMax);
    return (
      <circle
        key={`gm-bg-${isGoal ? 'g' : 's'}-${shot.match_id}-${idx}`}
        cx={cx}
        cy={cy}
        r={r}
        fill={isGoal ? GOAL_FILL : '#64748b'}
        fillOpacity={isGoal ? 0.16 : 0.13}
        pointerEvents="none"
      />
    );
  };

  // Diagnostic line beneath goal line
  let diagnosticText: string;
  let diagnosticClass: string;
  if (lowestQualified && weakZoneKey) {
    const zLabel = formatGoalMouthZoneLabel(lowestQualified.zone, isEn);
    const zPct = Math.round(lowestQualified.save_pct as number);
    diagnosticText = isEn
      ? `Weak spot: ${zLabel} · ${zPct}% (${lowestQualified.saved}/${lowestQualified.shots})`
      : `Punto débil: ${zLabel} · ${zPct}% (${lowestQualified.saved}/${lowestQualified.shots})`;
    diagnosticClass = 'text-rose-600';
  } else if (lowestQualified) {
    const zLabel = formatGoalMouthZoneLabel(lowestQualified.zone, isEn);
    const zPct = Math.round(lowestQualified.save_pct as number);
    diagnosticText = isEn
      ? `Lowest zone: ${zLabel} · ${zPct}% (${lowestQualified.saved}/${lowestQualified.shots})`
      : `Zona más baja: ${zLabel} · ${zPct}% (${lowestQualified.saved}/${lowestQualified.shots})`;
    diagnosticClass = 'text-slate-500';
  } else {
    diagnosticText = isEn ? '<10 shots per zone' : '<10 tiros por zona';
    diagnosticClass = 'text-slate-400';
  }

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      {/* Header: 1 clean subtitle line, zero toggle */}
      <div className="flex flex-col items-center justify-center text-center mb-1.5 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t2.gkGoalMouthTitle}
        </div>
        <p className="text-[10.5px] font-medium text-[#64748B] font-sans mt-0.5 tabular-nums">
          {subtitleText}
        </p>
      </div>

      {/* Unified Goal Mouth SVG (6 zones + subtle spatial shot texture behind text) */}
      <div className="w-full max-w-[235px] mx-auto flex-1 flex flex-col justify-center">
        <svg viewBox="-5 -3 110 48" className="w-full h-auto block overflow-visible">
          <defs>
            <clipPath id={clipId}>
              <rect x="0" y="0" width={GOAL_W} height={GOAL_H} />
            </clipPath>
          </defs>

          {/* 1. Six Zone Cell Fills (3-tier hierarchy: primary weak, secondary <65%, neutral >=65%) */}
          {orderedZones.map((z, idx) => {
            const col = idx % 3;
            const row = Math.floor(idx / 3);
            const x = col * CELL_W;
            const y = row * CELL_H;
            const isPrimaryWeak = z.zone === weakZoneKey;
            const isQualified = z.shots >= GOAL_MOUTH_MIN_SAMPLE && z.save_pct !== null;
            const isSecondaryWeak =
              !isPrimaryWeak && isQualified && (z.save_pct as number) < GOAL_MOUTH_WEAK_THRESHOLD;
            const isSmall = z.shots < GOAL_MOUTH_MIN_SAMPLE;

            const fill = isPrimaryWeak
              ? '#fee2e2'
              : isSecondaryWeak
              ? '#fef2f2'
              : '#f8fafc';
            const fillOpacity = isPrimaryWeak
              ? 0.80
              : isSecondaryWeak
              ? 0.85
              : isSmall
              ? 0.55
              : 0.72;
            const zLabel = formatGoalMouthZoneLabel(z.zone, isEn);
            const pctStr =
              z.shots === 0 || typeof z.save_pct !== 'number' || !Number.isFinite(z.save_pct)
                ? '—'
                : `${Math.round(z.save_pct)}%`;

            return (
              <rect
                key={`cell-bg-${z.zone}`}
                x={x}
                y={y}
                width={CELL_W}
                height={CELL_H}
                fill={fill}
                fillOpacity={fillOpacity}
              >
                <title className="export-ignore">{`${zLabel}: ${pctStr} (${z.saved}/${z.shots})`}</title>
              </rect>
            );
          })}

          {/* 2. Low-opacity spatial SOT texture behind foreground zone labels */}
          <g clipPath={`url(#${clipId})`}>
            {savedShots.map((shot, idx) => renderBackgroundShot(shot, idx, false))}
            {goalShots.map((shot, idx) => renderBackgroundShot(shot, idx, true))}
          </g>

          {/* 3. Subtle 2x3 internal zone dividers */}
          <g stroke="#cbd5e1" strokeWidth="0.45" strokeOpacity="0.85" pointerEvents="none">
            <line x1={CELL_W} y1="0" x2={CELL_W} y2={GOAL_H} />
            <line x1={CELL_W * 2} y1="0" x2={CELL_W * 2} y2={GOAL_H} />
            <line x1="0" y1={CELL_H} x2={GOAL_W} y2={CELL_H} />
          </g>

          {/* 4. Foreground zone percentages and saved/total fractions with crisp white halo */}
          {totalSot === 0 ? (
            <text
              x={GOAL_W / 2}
              y={GOAL_H / 2}
              textAnchor="middle"
              dominantBaseline="central"
              fill="#94a3b8"
              fontSize="4.6"
              fontWeight="500"
            >
              {t2.gkNoGoalMouthData}
            </text>
          ) : (
            orderedZones.map((z, idx) => {
              const col = idx % 3;
              const row = Math.floor(idx / 3);
              const cx = col * CELL_W + CELL_W / 2;
              const cyBase = row * CELL_H;
              const isPrimaryWeak = z.zone === weakZoneKey;
              const isEmpty =
                z.shots === 0 || typeof z.save_pct !== 'number' || !Number.isFinite(z.save_pct);
              const isSmall = z.shots > 0 && z.shots < GOAL_MOUTH_MIN_SAMPLE;
              const isSecondaryWeak =
                !isPrimaryWeak &&
                !isEmpty &&
                !isSmall &&
                (z.save_pct as number) < GOAL_MOUTH_WEAK_THRESHOLD;
              const pctLabel = isEmpty ? '—' : `${Math.round(z.save_pct as number)}%`;

              const pctFill = isPrimaryWeak
                ? '#dc2626'
                : isSecondaryWeak
                ? '#be123c'
                : isEmpty || isSmall
                ? '#64748b'
                : '#1e293b';
              const fracFill = isPrimaryWeak
                ? '#b91c1c'
                : isSecondaryWeak
                ? '#9f1239'
                : '#64748b';
              const textOpacity = isPrimaryWeak || isSecondaryWeak ? 1 : isEmpty || isSmall ? 0.58 : 1;

              return (
                <g key={`cell-txt-${z.zone}`} pointerEvents="none" opacity={textOpacity}>
                  <text
                    x={cx}
                    y={cyBase + 8.9}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill={pctFill}
                    stroke="#ffffff"
                    strokeWidth="1.35"
                    strokeOpacity="0.9"
                    strokeLinejoin="round"
                    style={{ paintOrder: 'stroke' }}
                    fontSize="6.7"
                    fontWeight="700"
                  >
                    {pctLabel}
                  </text>
                  <text
                    x={cx}
                    y={cyBase + 15.6}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill={fracFill}
                    stroke="#ffffff"
                    strokeWidth="0.95"
                    strokeOpacity="0.9"
                    strokeLinejoin="round"
                    style={{ paintOrder: 'stroke' }}
                    fontSize="4.1"
                    fontWeight="500"
                  >
                    {z.saved}/{z.shots}
                  </text>
                </g>
              );
            })
          )}

          {/* 5. Independent goal line extended slightly past posts + open-bottom real goal frame */}
          <line
            x1="-4"
            y1={GOAL_H}
            x2={GOAL_W + 4}
            y2={GOAL_H}
            stroke="#94a3b8"
            strokeWidth="0.9"
            strokeLinecap="round"
            pointerEvents="none"
          />
          <path
            d={`M 0 ${GOAL_H} L 0 1.8 Q 0 0 1.8 0 L ${GOAL_W - 1.8} 0 Q ${GOAL_W} 0 ${GOAL_W} 1.8 L ${GOAL_W} ${GOAL_H}`}
            fill="none"
            stroke="#475569"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            pointerEvents="none"
          />
        </svg>

        {/* Diagnostic line directly beneath the goal line */}
        <p className={`text-[9.5px] font-medium text-center tabular-nums mt-1 leading-tight ${diagnosticClass}`}>
          {diagnosticText}
        </p>

        {/* Hairline divider + 3-KPI post-shot Flashscore strip */}
        <div className="grid grid-cols-3 gap-1 pt-2 mt-2 border-t border-slate-100 text-center items-center">
          <div className="flex flex-col items-center">
            <span className="text-[14px] font-bold text-slate-800 tabular-nums leading-none inline-flex items-baseline">
              {kpiConceded !== null ? kpiConceded : '—'}
              {hasConcededDiff && (
                <sup className="text-[9px] font-semibold text-slate-400 ml-0.5">*</sup>
              )}
            </span>
            <span className="text-[8.5px] font-medium text-slate-500 mt-1.5 leading-tight">
              {isEn ? 'Goals conceded' : 'Goles encaj.'}
            </span>
          </div>

          <div className="flex flex-col items-center">
            <span className="text-[14px] font-bold text-slate-800 tabular-nums leading-none">
              {xgotFaced !== null ? xgotFaced.toFixed(1) : '—'}
            </span>
            <span className="text-[8.5px] font-medium text-slate-500 mt-1.5 leading-tight">
              {isEn ? 'Expected (xGOT)' : 'Esperados (xGOT)'}
            </span>
          </div>

          <div className="flex flex-col items-center">
            <span
              className={`inline-flex items-center px-2 py-0.5 rounded-full text-[13px] font-bold tabular-nums leading-none ${preventedBadgeClass}`}
            >
              {preventedFormatted}
            </span>
            <span className="text-[8.5px] font-medium text-slate-500 mt-1 leading-tight">
              {isEn ? 'Goals prevented' : 'Goles evitados'}
            </span>
          </div>
        </div>

        {/* Micro-footer + optional arithmetic transparency footnote */}
        <p className="text-[8.5px] text-slate-400 text-center mt-1.5 leading-tight">
          {isEn
            ? "Shooter's view · faded = <10 shots"
            : 'Vista del rematador · atenuado = <10 tiros'}
        </p>
        {hasConcededDiff && (
          <p className="text-[8px] text-slate-400 text-center mt-0.5 leading-tight tabular-nums">
            {isPartialXgotSample
              ? isEn
                ? `*xGOT sample (${xgotMinutes} min, excl. OG)`
                : `*Muestra xGOT (${xgotMinutes} min, sin autogoles)`
              : isEn
              ? '*Excludes own goals'
              : '*Excluye autogoles'}
          </p>
        )}
      </div>
    </div>
  );
};

export default GkGoalMouthCard;
