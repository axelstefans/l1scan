import React, { useMemo } from 'react';
import type { HeatmapPoint } from '../../../services/api';
import type { ScoutingLang, ScoutingTranslations } from '../../../i18n/scoutingReport';
import { FullPitchMarkings } from '../floor02/scoutingFloor02Utils';
import type { GoalkeeperProfile } from './gkTypes';

export interface GkFloor01RightPanelProps {
  gkProfile: GoalkeeperProfile | null | undefined;
  heatmapData?: HeatmapPoint[];
  isLoading: boolean;
  playerName: string;
  clubPrimaryColor: string;
  lang: ScoutingLang;
  t: ScoutingTranslations;
  className?: string;
}

const MAX_HEATMAP_RENDER_POINTS = 240;

const isFiniteNumber = (value: number | null | undefined): value is number =>
  typeof value === 'number' && Number.isFinite(value);

const GkFloor01RightPanel: React.FC<GkFloor01RightPanelProps> = ({
  gkProfile,
  heatmapData,
  isLoading,
  playerName,
  clubPrimaryColor,
  t,
  className,
}) => {
  const primaryColor = clubPrimaryColor || '#1e3a8a';
  const t1 = t.floor1;

  const { sampledHeatmapPoints, heatmapCount } = useMemo(() => {
    if (!heatmapData || heatmapData.length === 0) {
      return { sampledHeatmapPoints: [] as HeatmapPoint[], heatmapCount: 0 };
    }
    const total = heatmapData.reduce((acc, pt) => acc + (pt.count || 1), 0);
    if (heatmapData.length <= MAX_HEATMAP_RENDER_POINTS) {
      return { sampledHeatmapPoints: heatmapData, heatmapCount: total };
    }
    const step = Math.ceil(heatmapData.length / MAX_HEATMAP_RENDER_POINTS);
    return {
      sampledHeatmapPoints: heatmapData.filter((_, idx) => idx % step === 0),
      heatmapCount: total,
    };
  }, [heatmapData]);

  const pillarRows = useMemo(() => {
    if (!gkProfile) return [];
    const hasMinutes =
      isFiniteNumber(gkProfile.meta?.minutes_played) && gkProfile.meta.minutes_played > 0;
    const { shot_stopping, command_aerial, distribution, sweeping } = gkProfile.pillars;
    const exits = gkProfile.exits_aerial;
    const hasShot =
      hasMinutes &&
      isFiniteNumber(shot_stopping.score) &&
      (isFiniteNumber(shot_stopping.save_pct) ||
        isFiniteNumber(shot_stopping.goals_conceded_p90) ||
        isFiniteNumber(shot_stopping.clean_sheets_pct));
    const hasAir =
      hasMinutes &&
      isFiniteNumber(command_aerial.score) &&
      (isFiniteNumber(command_aerial.high_claims_p90) ||
        isFiniteNumber(command_aerial.punches_p90) ||
        isFiniteNumber(exits?.high_claims_pct) ||
        isFiniteNumber(exits?.punches_pct));
    const hasDist =
      hasMinutes &&
      isFiniteNumber(distribution.score) &&
      (isFiniteNumber(distribution.pass_accuracy_pct) ||
        isFiniteNumber(distribution.long_balls_pct) ||
        isFiniteNumber(distribution.xt_pass_p90));
    const hasSwp =
      hasMinutes &&
      isFiniteNumber(sweeping.score) &&
      (isFiniteNumber(sweeping.runs_out_p90) ||
        isFiniteNumber(sweeping.sweeper_actions_p90) ||
        isFiniteNumber(exits?.runs_out_pct));
    return [
      { code: 'SHOT', label: t1.gkPillarShotStopping, score: hasShot ? shot_stopping.score : null },
      { code: 'AIR', label: t1.gkPillarCommandAerial, score: hasAir ? command_aerial.score : null },
      { code: 'DIST', label: t1.gkPillarDistribution, score: hasDist ? distribution.score : null },
      { code: 'SWP', label: t1.gkPillarSweeping, score: hasSwp ? sweeping.score : null },
    ];
  }, [gkProfile, t1]);

  if (isLoading) {
    return (
      <div className={className || 'w-full h-full flex-1 flex flex-col gap-[8px] min-h-0'}>
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-2 flex-[3] flex flex-col justify-between min-h-0">
          <div className="px-1 flex flex-col items-center gap-1.5 py-1">
            <div className="h-3.5 w-36 bg-slate-200 rounded animate-pulse" />
            <div className="h-2.5 w-28 bg-slate-200 rounded animate-pulse" />
          </div>
          <div className="flex-1 w-full min-h-[190px] bg-slate-200/80 rounded animate-pulse mt-1" />
        </div>
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-4 flex-[1] flex flex-col justify-center gap-2.5 min-h-0 overflow-hidden">
          {[0, 1, 2, 3].map((idx) => (
            <div key={idx} className="grid grid-cols-[auto_1fr_auto] gap-3 items-center py-[2px]">
              <div className="w-[38px] h-[22px] rounded-full bg-slate-200 animate-pulse" />
              <div className="h-3 w-24 bg-slate-200 rounded animate-pulse" />
              <div className="h-3 w-16 bg-slate-200 rounded animate-pulse" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  const displayName = gkProfile?.meta.player_name || playerName || '—';
  const minutesStr = isFiniteNumber(gkProfile?.meta.minutes_played)
    ? gkProfile.meta.minutes_played.toLocaleString()
    : '—';
  const subtitle =
    heatmapCount > 0
      ? t1.gkMinutesAndActions(minutesStr, heatmapCount)
      : t1.gkMinutesSinglePosition(minutesStr);
  const gkPosLabel = t1.posAbbr.GK || 'GK';

  return (
    <div className={className || 'w-full h-full flex-1 flex flex-col gap-[8px] min-h-0'}>
      {/* Top Card: Combined Position (100% GK) & Real Heatmap Vertical Pitch */}
      <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-2 flex-[3] flex flex-col justify-between min-h-0 overflow-visible">
        <div className="px-1 shrink-0">
          <div className="text-xs font-bold text-slate-900 text-center truncate">
            {`${displayName} — ${t1.gkPositionHeatmapTitle}`}
          </div>
          <div className="text-[10px] text-slate-500 text-center mb-1">
            {subtitle}
          </div>
        </div>

        <div className="relative flex-1 w-full flex items-center justify-center min-h-0 overflow-visible">
          <svg
            viewBox="-1 -1 70 107"
            preserveAspectRatio="xMidYMid meet"
            className="w-full h-full block select-none overflow-visible"
          >
            <defs>
              <filter id="gk-f1-heatmap-blur" x="-20%" y="-20%" width="140%" height="140%">
                <feGaussianBlur stdDeviation="3.5" />
              </filter>
              <clipPath id="gk-f1-heatmap-clip">
                <rect x="0" y="0" width="68" height="105" />
              </clipPath>
            </defs>

            {/* Pitch turf base */}
            <rect x="0" y="0" width="68" height="105" fill="#f5f7f4" stroke="#363835" strokeWidth="0.28" />

            {/* Layer 1: Real GK Heatmap Density Cloud (clipped strictly inside [0..68, 0..105]) */}
            {sampledHeatmapPoints.length > 0 && (
              <g clipPath="url(#gk-f1-heatmap-clip)">
                <g filter="url(#gk-f1-heatmap-blur)">
                  {sampledHeatmapPoints.map((pt, idx) => {
                    const cx = Math.max(2.0, Math.min(66.0, (1.0 - pt.y / 100) * 68));
                    const cy = Math.max(2.0, Math.min(103.0, (1.0 - pt.x / 100) * 105));
                    const r = 4.0 + Math.min(2.5, (pt.count || 1) * 0.6);
                    const opacity = Math.min(0.22, 0.09 + (pt.count || 1) * 0.03);

                    return (
                      <circle
                        key={`gk-f1-heat-${idx}`}
                        cx={cx}
                        cy={cy}
                        r={r}
                        fill={primaryColor}
                        fillOpacity={opacity}
                      />
                    );
                  })}
                </g>
              </g>
            )}

            {/* Layer 2: Crisp Full Pitch Markings above heatmap blur */}
            <FullPitchMarkings />

            {/* Layer 3: Compact 100% GK Position Sphere (TimeInPosition ring & label proportions) */}
            <g pointerEvents="none">
              {/* Outer subtle club-colored ring (r + 0.75) */}
              <circle
                cx={34}
                cy={94.2}
                r={5.25}
                fill="none"
                stroke={primaryColor}
                strokeOpacity={0.45}
                strokeWidth="0.3"
              />
              {/* Main sphere with fine white border */}
              <circle
                cx={34}
                cy={94.2}
                r={4.5}
                fill={primaryColor}
                fillOpacity={0.96}
                stroke="#ffffff"
                strokeWidth="0.45"
              />
              {/* Centered 100% label matching TimeInPosition contrast */}
              <text
                x={34}
                y={94.2}
                textAnchor="middle"
                dominantBaseline="central"
                fill="#ffffff"
                stroke="#000000"
                strokeWidth={0.28}
                strokeLinejoin="round"
                style={{ paintOrder: 'stroke fill' }}
                fontSize="2.65"
                fontWeight="bold"
                className="select-none"
              >
                100%
              </text>
              {/* Separated GK / POR code below sphere (y = 102.6, above goal line y = 105) */}
              <text
                x={34}
                y={102.6}
                textAnchor="middle"
                fill="#1a1d1c"
                stroke="#ffffff"
                strokeWidth="0.65"
                strokeOpacity={0.85}
                strokeLinejoin="round"
                style={{ paintOrder: 'stroke fill' }}
                fontSize="2.55"
                fontWeight="bold"
                className="select-none"
              >
                {gkPosLabel}
              </text>
            </g>
          </svg>
        </div>
      </div>

      {/* Bottom Card: Fixed 4-Row Goalkeeper Pillars Table */}
      <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] px-3.5 py-3 flex-[1] flex flex-col justify-center min-h-0 overflow-hidden">
        {pillarRows.length === 0 ? (
          <div className="flex items-center justify-center py-4">
            <span className="text-xs text-slate-400">{t1.gkNoProfileData}</span>
          </div>
        ) : (
          <div className="flex flex-col justify-center gap-0.5">
            {pillarRows.map((row) => {
              const scoreVal = isFiniteNumber(row.score) ? row.score : null;
              const hasScore = scoreVal !== null;
              const clamped = hasScore ? Math.max(0, Math.min(100, Math.round(scoreVal))) : 0;
              return (
                <div
                  key={row.code}
                  className="grid grid-cols-[auto_1fr_auto] gap-2.5 items-center py-[3.5px] text-[11px]"
                >
                  <span
                    className="min-w-[38px] px-1.5 h-[21px] rounded-full text-[8.5px] font-bold flex items-center justify-center font-sans text-white shrink-0 whitespace-nowrap"
                    style={{ backgroundColor: primaryColor }}
                  >
                    {row.code}
                  </span>
                  <span className="text-[11px] font-medium text-slate-700 truncate">
                    {row.label}
                  </span>
                  <div className="flex items-center gap-2 shrink-0">
                    <div className="w-14 h-1.5 rounded-full bg-slate-200/80 overflow-hidden">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${clamped}%`, backgroundColor: hasScore ? primaryColor : '#cbd5e1' }}
                      />
                    </div>
                    <span className="tabular-nums font-bold text-[#1a1d1c] text-right min-w-[22px]">
                      {hasScore ? clamped : '—'}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};

export default GkFloor01RightPanel;
