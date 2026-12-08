import React, { useState } from 'react';
import { PlayerDribble } from '../../../services/api';
import { ScoutingTranslations } from '../../../i18n/scoutingReport';
import { AttackingHalfPitchMarkings } from './scoutingFloor02Utils';

export interface PitchTakeOnsCardProps {
  playerName: string;
  takeOnsList: PlayerDribble[];
  successfulCount: number;
  totalTakeOns: number;
  successPct: number | null;
  t: ScoutingTranslations;
}

export const PitchTakeOnsCard: React.FC<PitchTakeOnsCardProps> = ({
  playerName,
  takeOnsList,
  successfulCount,
  totalTakeOns,
  successPct,
  t,
}) => {
  const [hoveredDribble, setHoveredDribble] = useState<PlayerDribble | null>(null);

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      <div className="flex flex-col items-center justify-center text-center mb-2 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t.floor2.takeOnsTitle}
        </div>
        <p className="text-[10.5px] font-medium text-slate-500 font-sans mt-0.5">
          {t.floor2.takeOnsSubtitle(successfulCount, totalTakeOns, successPct)}
        </p>
        <div className="flex items-center justify-center gap-4 mt-1 text-[10px] text-slate-600 font-medium">
          <span>
            <span className="inline-block w-2 h-2 rounded-full bg-emerald-500 mr-1.5 align-middle" />
            {t.floor2.successful}
          </span>
          <span>
            <span className="inline-block w-2 h-2 rounded-full bg-rose-500 mr-1.5 align-middle" />
            {t.floor2.unsuccessful}
          </span>
        </div>
      </div>

      <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto overflow-visible">
        <svg viewBox="-1 -2.5 70 56" className="w-full h-full block pointer-events-auto overflow-visible">
          <AttackingHalfPitchMarkings />

          {/* Take-on Point Markers (natural attacking-half projection; no own-half clamping or fabricated vectors) */}
          {[...takeOnsList]
            .filter((d) => {
              if (typeof d.x !== 'number' || typeof d.y !== 'number' || !Number.isFinite(d.x) || !Number.isFinite(d.y)) {
                return false;
              }
              const naturalCy = (1.0 - d.x / 100) * 105;
              return naturalCy >= 0 && naturalCy <= 53.0;
            })
            .sort((a, b) => (a.is_successful === b.is_successful ? 0 : a.is_successful ? 1 : -1))
            .map((d, idx) => {
              const rawX = d.x as number;
              const rawY = d.y as number;

              const cx = Math.max(0.8, Math.min(67.2, (1.0 - rawY / 100) * 68));
              const cy = (1.0 - rawX / 100) * 105;

              const isHovered = (hoveredDribble && hoveredDribble.id === d.id) || hoveredDribble === d;

              if (d.is_successful) {
                return (
                  <g key={`takeon-${d.id || idx}`} className="cursor-pointer">
                    <circle
                      cx={cx}
                      cy={cy}
                      r={3.2}
                      fill="transparent"
                      onMouseEnter={() => setHoveredDribble(d)}
                      onMouseLeave={() => setHoveredDribble(null)}
                    />
                    <circle
                      cx={cx}
                      cy={cy}
                      r={isHovered ? 1.55 : 1.05}
                      fill="#10B981"
                      fillOpacity={isHovered ? 1 : 0.88}
                      stroke="#FFFFFF"
                      strokeWidth={isHovered ? 0.35 : 0.25}
                      pointerEvents="none"
                    />
                  </g>
                );
              }

              return (
                <g key={`takeon-${d.id || idx}`} className="cursor-pointer">
                  <circle
                    cx={cx}
                    cy={cy}
                    r={3.2}
                    fill="transparent"
                    onMouseEnter={() => setHoveredDribble(d)}
                    onMouseLeave={() => setHoveredDribble(null)}
                  />
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isHovered ? 1.5 : 0.95}
                    fill="#F43F5E"
                    fillOpacity={isHovered ? 0.95 : 0.72}
                    stroke="#FFFFFF"
                    strokeWidth={isHovered ? 0.35 : 0.22}
                    pointerEvents="none"
                  />
                </g>
              );
            })}
        </svg>

        {/* Hover Tooltip */}
        {hoveredDribble && (() => {
          if (
            typeof hoveredDribble.x !== 'number' ||
            typeof hoveredDribble.y !== 'number' ||
            !Number.isFinite(hoveredDribble.x) ||
            !Number.isFinite(hoveredDribble.y)
          ) {
            return null;
          }
          const x = Math.max(0.8, Math.min(67.2, (1.0 - hoveredDribble.y / 100) * 68));
          const y = (1.0 - hoveredDribble.x / 100) * 105;
          if (y < 0 || y > 53.0) {
            return null;
          }

          const leftPct = Math.max(12, Math.min(88, (x / 68) * 100));
          const topPct = Math.max(6, Math.min(92, (y / 52.5) * 100));

          const outcomeText = hoveredDribble.is_successful ? t.floor2.successful : t.floor2.unsuccessful;

          return (
            <div
              className="export-ignore absolute z-30 transform -translate-x-1/2 -translate-y-full mb-1 text-[9px] bg-slate-900/90 text-white px-2 py-0.5 rounded shadow pointer-events-none whitespace-nowrap flex items-center gap-1 border border-slate-700/80"
              style={{ left: `${leftPct}%`, top: `${topPct}%` }}
            >
              <span
                className={
                  hoveredDribble.is_successful ? 'text-emerald-400 font-semibold' : 'text-rose-400 font-medium'
                }
              >
                {outcomeText}
              </span>
              <span className="text-slate-500">·</span>
              <span className="text-slate-200">{t.floor2.takeOnFallback}</span>
            </div>
          );
        })()}
      </div>
    </div>
  );
};

export default PitchTakeOnsCard;
