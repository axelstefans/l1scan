import React, { useId, useState } from 'react';
import { ScoutingTranslations } from '../../../i18n/scoutingReport';
import {
  ChanceEvent as BaseChanceEvent,
  AttackingHalfPitchMarkings,
} from './scoutingFloor02Utils';

export interface PitchChanceEvent extends Omit<BaseChanceEvent, 'x_end' | 'y_end'> {
  x_end: number | null;
  y_end: number | null;
  isAssist: boolean;
  isKeyPassVerified: boolean;
  isLongBall: boolean;
  isPointOnly: boolean;
  rawActionType?: string | null;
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
  const hasAssists = chancesList.some(
    (c) =>
      c.isAssist &&
      (c.x_start >= 49.05 || (c.x_end != null && c.x_end >= 49.05))
  );
  const isDenseWithAssists = hasAssists && chancesList.length >= 30;
  const greenStrokeOpacity = isDenseWithAssists ? 0.48 : hasAssists ? 0.65 : 0.78;
  const greenFillOpacity = isDenseWithAssists ? 0.72 : 0.92;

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

          {/* Chance Vectors & Point-Only Markers (green key passes + amber verified assists on top, clipped naturally to SVG viewBox) */}
          <g clipPath={`url(#${pitchClipId})`}>
            {[...chancesList]
              .sort((a, b) => {
                if (a.isAssist !== b.isAssist) {
                  return a.isAssist ? 1 : -1;
                }
                if (a.destination !== b.destination) {
                  return a.destination === 'Box' ? 1 : -1;
                }
                if (a.isPointOnly !== b.isPointOnly) {
                  return a.isPointOnly ? 1 : -1;
                }
                return 0;
              })
              .map((chance) => {
                const xStart = (1.0 - chance.y_start / 100) * 68;
                const yStart = (1.0 - chance.x_start / 100) * 105;
                const isPointOnly =
                  chance.isPointOnly || chance.x_end == null || chance.y_end == null;

                const isHovered = hoveredChance?.id === chance.id;
                const isDimmed = hoveredChance !== null && !isHovered;

                const strokeColor = chance.isAssist ? '#F59E0B' : '#10B981';

                if (isPointOnly) {
                  const pointRadius = chance.isAssist
                    ? isHovered
                      ? 1.8
                      : 1.45
                    : isHovered
                      ? 1.4
                      : 1.05;
                  const haloRadius = chance.isAssist
                    ? isHovered
                      ? 2.85
                      : 2.35
                    : isHovered
                      ? 2.2
                      : 1.75;
                  const pointFillOpacity = isHovered
                    ? 1
                    : chance.isAssist
                      ? 0.98
                      : greenFillOpacity;

                  return (
                    <g
                      key={chance.id}
                      className="cursor-pointer"
                      opacity={isDimmed ? 0.28 : 1}
                    >
                      <circle
                        cx={xStart}
                        cy={yStart}
                        r={2.6}
                        fill="transparent"
                        onMouseEnter={() => setHoveredChance(chance)}
                        onMouseLeave={() => setHoveredChance(null)}
                      />
                      <circle
                        cx={xStart}
                        cy={yStart}
                        r={haloRadius}
                        fill={strokeColor}
                        fillOpacity={isHovered ? 0.24 : chance.isAssist ? 0.2 : 0.16}
                        stroke={strokeColor}
                        strokeWidth={0.28}
                        strokeOpacity={isHovered ? 0.65 : chance.isAssist ? 0.48 : 0.38}
                        pointerEvents="none"
                      />
                      <circle
                        cx={xStart}
                        cy={yStart}
                        r={pointRadius}
                        fill={strokeColor}
                        fillOpacity={pointFillOpacity}
                        stroke="#FFFFFF"
                        strokeWidth={
                          chance.isAssist
                            ? isHovered
                              ? 0.45
                              : 0.38
                            : isHovered
                              ? 0.35
                              : 0.28
                        }
                        pointerEvents="none"
                      />
                    </g>
                  );
                }

                const xEnd = (1.0 - (chance.y_end as number) / 100) * 68;
                const yEnd = (1.0 - (chance.x_end as number) / 100) * 105;

                let strokeDasharray: string | undefined;
                if (chance.type === 'Cross') {
                  strokeDasharray = '1.3,1.3';
                } else if (chance.type === 'Set Play') {
                  strokeDasharray = '3.0,1.2,0.8,1.2';
                }

                const lineStrokeWidth = chance.isAssist
                  ? isHovered
                    ? 1.25
                    : 0.95
                  : isHovered
                    ? 0.8
                    : 0.55;
                const lineStrokeOpacity = isHovered
                  ? 1
                  : chance.isAssist
                    ? 0.98
                    : greenStrokeOpacity;
                const dotRadius = chance.isAssist
                  ? isHovered
                    ? 1.75
                    : 1.35
                  : isHovered
                    ? 1.35
                    : 0.95;
                const dotFillOpacity = isHovered
                  ? 1
                  : chance.isAssist
                    ? 0.98
                    : greenFillOpacity;
                const dotBorderWidth = chance.isAssist
                  ? isHovered
                    ? 0.45
                    : 0.35
                  : isHovered
                    ? 0.35
                    : 0.25;

                return (
                  <g
                    key={chance.id}
                    className="cursor-pointer"
                    opacity={isDimmed ? 0.28 : 1}
                  >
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
                    {chance.isAssist && (
                      <line
                        x1={xStart}
                        y1={yStart}
                        x2={xEnd}
                        y2={yEnd}
                        stroke="#FFFFFF"
                        strokeWidth={isHovered ? 1.95 : 1.55}
                        strokeOpacity={0.72}
                        strokeLinecap="round"
                        pointerEvents="none"
                      />
                    )}
                    <line
                      x1={xStart}
                      y1={yStart}
                      x2={xEnd}
                      y2={yEnd}
                      stroke={strokeColor}
                      strokeWidth={lineStrokeWidth}
                      strokeDasharray={strokeDasharray}
                      strokeOpacity={lineStrokeOpacity}
                      strokeLinecap={chance.isAssist ? 'round' : undefined}
                      pointerEvents="none"
                    />
                    <circle
                      cx={xEnd}
                      cy={yEnd}
                      r={dotRadius}
                      fill={strokeColor}
                      fillOpacity={dotFillOpacity}
                      stroke="#FFFFFF"
                      strokeWidth={dotBorderWidth}
                      pointerEvents="none"
                    />
                  </g>
                );
              })}
          </g>
        </svg>

        {/* Hover Tooltip */}
        {hoveredChance && (() => {
          const isPointOnly =
            hoveredChance.isPointOnly ||
            hoveredChance.x_end == null ||
            hoveredChance.y_end == null;
          const anchorOptaX = isPointOnly ? hoveredChance.x_start : (hoveredChance.x_end as number);
          const anchorOptaY = isPointOnly ? hoveredChance.y_start : (hoveredChance.y_end as number);
          const rawAnchorX = (1.0 - anchorOptaY / 100) * 68;
          const rawAnchorY = (1.0 - anchorOptaX / 100) * 105;
          const xAnchor = Math.max(2.0, Math.min(66.0, rawAnchorX));
          const yAnchor = Math.max(2.0, Math.min(51.0, rawAnchorY));

          const leftPct = Math.max(12, Math.min(88, (xAnchor / 68) * 100));
          const topPct = Math.max(6, Math.min(92, (yAnchor / 52.5) * 100));

          const rawActionKey = hoveredChance.rawActionType ?? null;
          const typeLabel = isPointOnly
            ? rawActionKey === 'ball-touch'
              ? t.floor2.chanceTypes['ball-touch']
              : rawActionKey === 'miss'
                ? t.floor2.chanceTypes['miss']
                : rawActionKey && t.floor2.chanceTypes[rawActionKey]
                  ? t.floor2.chanceTypes[rawActionKey]
                  : null
            : t.floor2.chanceTypes[hoveredChance.type] || hoveredChance.type;

          return (
            <div
              className="export-ignore absolute z-30 transform -translate-x-1/2 -translate-y-full mb-1 text-[9px] bg-slate-900/90 text-white px-2 py-0.5 rounded shadow pointer-events-none whitespace-nowrap flex items-center gap-1 border border-slate-700/80"
              style={{ left: `${leftPct}%`, top: `${topPct}%` }}
            >
              {hoveredChance.isAssist ? (
                <>
                  <span className="text-amber-400 font-semibold">{t.floor2.assist}</span>
                  {typeLabel && (
                    <>
                      <span className="text-slate-500">·</span>
                      <span className="text-amber-200 font-medium">{typeLabel}</span>
                    </>
                  )}
                </>
              ) : hoveredChance.isKeyPassVerified ? (
                <>
                  <span className="text-emerald-400 font-semibold">{t.floor2.keyPass}</span>
                  {typeLabel && (
                    <>
                      <span className="text-slate-500">·</span>
                      <span className="text-emerald-300 font-medium">{typeLabel}</span>
                    </>
                  )}
                </>
              ) : (
                typeLabel && <span className="text-emerald-400 font-medium">{typeLabel}</span>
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
