import React, { useMemo } from 'react';
import type { PlayerPass } from '../../../services/api';
import type { ScoutingLang, ScoutingTranslations } from '../../../i18n/scoutingReport';
import { FullPitchMarkings } from '../floor02/scoutingFloor02Utils';

export interface GkPassingMapCardProps {
  playerName: string;
  passesData?: PlayerPass[];
  isLoading?: boolean;
  lang?: ScoutingLang;
  t: ScoutingTranslations;
}

interface ProjectedPass {
  id: number;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  isAccurate: boolean;
}

const LONG_PASS_MIN_METERS = 32;

const toPitchX = (y: number): number => Math.max(0.8, Math.min(67.2, (1.0 - y / 100) * 68));
const toPitchY = (x: number): number => Math.max(0.8, Math.min(104.2, (1.0 - x / 100) * 105));

export const GkPassingMapCard: React.FC<GkPassingMapCardProps> = ({
  playerName,
  passesData,
  isLoading = false,
  t,
}) => {
  const t2 = t.floor2;

  const { inaccuratePasses, accuratePasses, totalCount, accuracyPctStr } = useMemo(() => {
    const raw = passesData ?? [];
    const inaccurate: ProjectedPass[] = [];
    const accurate: ProjectedPass[] = [];

    raw.forEach((p, idx) => {
      if (p.x_start == null || p.y_start == null || p.x_end == null || p.y_end == null) {
        return;
      }
      const distM = Math.hypot((p.x_end - p.x_start) * 1.05, (p.y_end - p.y_start) * 0.68);
      if (distM < LONG_PASS_MIN_METERS) {
        return;
      }
      const item: ProjectedPass = {
        id: p.id ?? idx,
        x1: toPitchX(p.y_start),
        y1: toPitchY(p.x_start),
        x2: toPitchX(p.y_end),
        y2: toPitchY(p.x_end),
        isAccurate: Boolean(p.is_successful),
      };
      if (item.isAccurate) {
        accurate.push(item);
      } else {
        inaccurate.push(item);
      }
    });

    const total = accurate.length + inaccurate.length;
    const pctStr = total > 0 ? ((accurate.length / total) * 100).toFixed(1) : 'N/A';
    return {
      inaccuratePasses: inaccurate,
      accuratePasses: accurate,
      totalCount: total,
      accuracyPctStr: pctStr,
    };
  }, [passesData]);

  if (isLoading) {
    return (
      <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
        <div className="flex flex-col items-center justify-center text-center mb-2 gap-1">
          <div className="h-3.5 w-36 bg-slate-200 rounded animate-pulse" />
          <div className="h-2.5 w-40 bg-slate-200 rounded animate-pulse mt-0.5" />
          <div className="h-2.5 w-28 bg-slate-200 rounded animate-pulse mt-1" />
        </div>
        <div className="relative w-full aspect-[70/107] max-w-[215px] mx-auto rounded bg-slate-100 animate-pulse" />
      </div>
    );
  }

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      <div className="flex flex-col items-center justify-center text-center mb-2 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t2.gkPassingTitle}
        </div>
        <p className="text-[10.5px] font-medium text-[#64748B] font-sans mt-0.5 tabular-nums">
          {t2.gkPassingSubtitle(totalCount, accuracyPctStr)}
        </p>
        <div className="flex items-center justify-center flex-nowrap whitespace-nowrap gap-3.5 mt-1 text-[10px] leading-none text-[#64748B] font-medium">
          <span className="inline-flex items-center shrink-0">
            <span
              className="inline-block w-3 h-[2px] rounded-full mr-1.5"
              style={{ backgroundColor: '#10B981' }}
            />
            {t2.gkPassAccurateLegend}
          </span>
          <span className="inline-flex items-center shrink-0">
            <span
              className="inline-block w-1.5 h-1.5 rounded-full mr-1.5"
              style={{ backgroundColor: '#E5484D' }}
            />
            {t2.gkPassInaccurateLegend}
          </span>
        </div>
      </div>

      <div className="relative w-full aspect-[70/107] max-w-[215px] mx-auto overflow-visible">
        <svg viewBox="-1 -1 70 107" className="w-full h-full block pointer-events-auto overflow-visible">
          {/* Pitch turf base */}
          <rect x="0" y="0" width="68" height="105" fill="#f5f7f4" stroke="#363835" strokeWidth="0.28" />

          {totalCount === 0 && (
            <text
              x="34"
              y="52.5"
              textAnchor="middle"
              dominantBaseline="central"
              fill="#94a3b8"
              fontSize="3.4"
              fontWeight="500"
            >
              {t2.gkNoPassesData}
            </text>
          )}

          {/* Layer 1 (bottom): Accurate long passes (>= 32 m) — thin green line only */}
          <g pointerEvents="none">
            {accuratePasses.map((p) => (
              <line
                key={`gk-lpass-acc-${p.id}`}
                x1={p.x1}
                y1={p.y1}
                x2={p.x2}
                y2={p.y2}
                stroke="#10B981"
                strokeWidth={0.23}
                strokeOpacity={0.35}
                strokeLinecap="round"
              />
            ))}
          </g>

          {/* Layer 2 (top): Inaccurate long passes (>= 32 m) — destination landing dot only */}
          <g pointerEvents="none">
            {inaccuratePasses.map((p) => (
              <circle
                key={`gk-lpass-inacc-${p.id}`}
                cx={p.x2}
                cy={p.y2}
                r={0.65}
                fill="#E5484D"
                fillOpacity={0.48}
                stroke="none"
              />
            ))}
          </g>

          {/* Crisp Full Pitch Markings above pass layers (own goal at bottom y = 105) */}
          <FullPitchMarkings />
        </svg>
      </div>
    </div>
  );
};

export default GkPassingMapCard;
