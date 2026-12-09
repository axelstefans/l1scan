import React, { useId, useState } from 'react';
import { ScoutingTranslations } from '../../../i18n/scoutingReport';
import {
  ChanceEvent as BaseChanceEvent,
  AttackingHalfPitchMarkings,
} from './scoutingFloor02Utils';

export interface PitchChanceEvent extends BaseChanceEvent {
  isAssist: boolean;
  isKeyPassVerified: boolean;
  isLongBall: boolean;
}

export interface PitchChancesCardProps {
  playerName: string;
  chancesList: PitchChanceEvent[];
  bigChancesCount: number | null;
  chancesCount: number | null;
  assistsCount: number | null;
  t: ScoutingTranslations;
}

export const PitchChancesCard: React.FC<PitchChancesCardProps> = ({
  playerName,
  chancesList,
  bigChancesCount,
  chancesCount,
  assistsCount,
  t,
}) => {
  const [hoveredChance, setHoveredChance] = useState<PitchChanceEvent | null>(null);
  const rawClipId = useId();
  const pitchClipId = `pitch-chances-clip-${rawClipId.replace(/:/g, '')}`;
  const hasAssists = chancesList.some((c) => c.isAssist);

  return (
    <div className="bg-white rounded-xl border border-slate-200/80 p-2.5 flex flex-col justify-between shadow-sm h-full">
      <div className="flex flex-col items-center justify-center text-center mb-2 gap-0.5">
        <div className="font-sans font-semibold text-slate-800 text-[12px] tracking-normal normal-case">
          {playerName} — {t.floor2.chancesTitle}
        </div>
        <p className="text-[10.5px] font-medium text-slate-500 font-sans mt-0.5">
          {t.floor2.chancesSubtitle(bigChancesCount, chancesCount, assistsCount)}
        </p>
        <div
          className={`flex flex-nowrap items-center justify-center ${
            hasAssists ? 'gap-1.5 text-[8.5px]' : 'gap-3 text-[9px]'
          } mt-1 min-h-[15px] leading-[15px] text-slate-600 font-medium whitespace-nowrap`}
        >
          <span className="inline-flex items-center whitespace-nowrap shrink-0">
            <span className="inline-block w-2.5 h-0.5 bg-emerald-500 mr-1 shrink-0" />
            {t.floor2.openPlay}
          </span>
          <span className="inline-flex items-center whitespace-nowrap shrink-0">
            <span className="inline-block w-2.5 h-0 border-t-[1.5px] border-dashed border-emerald-500 mr-1 shrink-0" />
            {t.floor2.cross}
          </span>
          <span className="inline-flex items-center whitespace-nowrap shrink-0">
            <svg
              width="12"
              height="4"
              viewBox="0 0 12 4"
              className="inline-block mr-1 shrink-0"
              aria-hidden="true"
            >
              <line
                x1="0"
                y1="2"
                x2="12"
                y2="2"
                stroke="#10B981"
                strokeWidth="1.5"
                strokeDasharray="4,1.5,1.2,1.5"
              />
            </svg>
            {t.floor2.setPlay}
          </span>
          {hasAssists && (
            <span className="inline-flex items-center whitespace-nowrap shrink-0">
              <span className="inline-block w-2 h-2 rounded-full bg-amber-500 mr-1 shrink-0" />
              {t.floor2.assist}
            </span>
          )}
        </div>
      </div>

      <div className="relative w-full aspect-[70/56] max-w-[225px] mx-auto overflow-visible">
        <svg viewBox="-1 -2.5 70 56" className="w-full h-full block pointer-events-auto overflow-visible">
          <defs>
            <clipPath id={pitchClipId}>
              <rect x="-1" y="-2.5" width="70" height="56" />
            </clipPath>
          </defs>

          <AttackingHalfPitchMarkings />

          {/* Chance Vectors (green key passes + amber verified assists on top, clipped naturally to SVG viewBox) */}
          <g clipPath={`url(#${pitchClipId})`}>
            {[...chancesList]
              .sort((a, b) => {
                if (a.isAssist !== b.isAssist) {
                  return a.isAssist ? 1 : -1;
                }
                if (a.destination !== b.destination) {
                  return a.destination === 'Box' ? 1 : -1;
                }
                return 0;
              })
              .map((chance) => {
                const xStart = (1.0 - chance.y_start / 100) * 68;
                const yStart = (1.0 - chance.x_start / 100) * 105;
                const xEnd = (1.0 - chance.y_end / 100) * 68;
                const yEnd = (1.0 - chance.x_end / 100) * 105;

                const isHovered = hoveredChance?.id === chance.id;

                const strokeColor = chance.isAssist ? '#F59E0B' : '#10B981';
                const strokeWidth = 0.55;
                let strokeDasharray: string | undefined;

                if (chance.type === 'Cross') {
                  strokeDasharray = '1.3,1.3';
                } else if (chance.type === 'Set Play') {
                  strokeDasharray = '3.0,1.2,0.8,1.2';
                }

                return (
                  <g key={chance.id} className="cursor-pointer">
                    <line
                      x1={xStart}
                      y1={yStart}
                      x2={xEnd}
                      y2={yEnd}
                      stroke="transparent"
                      strokeWidth="3.5"
                      onMouseEnter={() => setHoveredChance(chance)}
                      onMouseLeave={() => setHoveredChance(null)}
                    />
                    <line
                      x1={xStart}
                      y1={yStart}
                      x2={xEnd}
                      y2={yEnd}
                      stroke={strokeColor}
                      strokeWidth={isHovered ? strokeWidth + 0.25 : strokeWidth}
                      strokeDasharray={strokeDasharray}
                      strokeOpacity={isHovered ? 1 : chance.isAssist ? 0.92 : 0.78}
                      pointerEvents="none"
                    />
                    <circle
                      cx={xEnd}
                      cy={yEnd}
                      r={isHovered ? 1.35 : 0.95}
                      fill={strokeColor}
                      fillOpacity={isHovered ? 1 : chance.isAssist ? 0.96 : 0.92}
                      stroke="#FFFFFF"
                      strokeWidth={isHovered ? 0.35 : 0.25}
                      pointerEvents="none"
                    />
                  </g>
                );
              })}
          </g>
        </svg>

        {/* Hover Tooltip */}
        {hoveredChance && (() => {
          const rawXEnd = (1.0 - hoveredChance.y_end / 100) * 68;
          const rawYEnd = (1.0 - hoveredChance.x_end / 100) * 105;
          const xEnd = Math.max(2.0, Math.min(66.0, rawXEnd));
          const yEnd = Math.max(2.0, Math.min(51.0, rawYEnd));

          const leftPct = Math.max(12, Math.min(88, (xEnd / 68) * 100));
          const topPct = Math.max(6, Math.min(92, (yEnd / 52.5) * 100));

          return (
            <div
              className="export-ignore absolute z-30 transform -translate-x-1/2 -translate-y-full mb-1 text-[9px] bg-slate-900/90 text-white px-2 py-0.5 rounded shadow pointer-events-none whitespace-nowrap flex items-center gap-1 border border-slate-700/80"
              style={{ left: `${leftPct}%`, top: `${topPct}%` }}
            >
              {hoveredChance.isAssist ? (
                <>
                  <span className="text-amber-400 font-semibold">{t.floor2.assist}</span>
                  <span className="text-slate-500">·</span>
                  <span className="text-amber-200 font-medium">
                    {t.floor2.chanceTypes[hoveredChance.type] || hoveredChance.type}
                  </span>
                </>
              ) : hoveredChance.isKeyPassVerified ? (
                <>
                  <span className="text-emerald-400 font-semibold">{t.floor2.keyPass}</span>
                  <span className="text-slate-500">·</span>
                  <span className="text-emerald-300 font-medium">
                    {t.floor2.chanceTypes[hoveredChance.type] || hoveredChance.type}
                  </span>
                </>
              ) : (
                <span className="text-emerald-400 font-medium">
                  {t.floor2.chanceTypes[hoveredChance.type] || hoveredChance.type}
                </span>
              )}
              <span className="text-slate-500">·</span>
              <span className="text-slate-200">
                {t.floor2.chanceDestinations[hoveredChance.destination] || hoveredChance.destination}
              </span>
            </div>
          );
        })()}
      </div>
    </div>
  );
};

export default PitchChancesCard;
