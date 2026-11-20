import React, { useMemo } from 'react';
import { PlayerMatchStats } from '../services/api';
import { ScoutingLang, TRANSLATIONS } from '../i18n/scoutingReport';

interface TimeInPositionProps {
  matchStats: PlayerMatchStats[] | undefined;
  isLoading?: boolean;
  themeColor?: string;
  title?: string;
  titleClassName?: string;
  className?: string;
  orientation?: 'horizontal' | 'vertical';
  playerName?: string;
  minPctThreshold?: number;
  lang?: ScoutingLang;
}

interface PositionStat {
  pos: string;
  mins: number;
  pct: number;
}

const VERTICAL_POSITION_COORDS: Record<string, { x: number; y: number }> = {
  // Goalkeeper
  GK: { x: 100, y: 285 },
  G: { x: 100, y: 285 },

  // Defenders (defending at bottom: Y = 242)
  LB: { x: 36, y: 242 },
  LCB: { x: 68, y: 242 },
  CB: { x: 100, y: 242 },
  RCB: { x: 132, y: 242 },
  RB: { x: 164, y: 242 },
  D: { x: 100, y: 242 },
  CD: { x: 100, y: 242 },

  // Wingbacks & Defensive Midfielders
  LWB: { x: 36, y: 168 },
  RWB: { x: 164, y: 168 },
  LDM: { x: 68, y: 205 },
  CDM: { x: 100, y: 205 },
  RDM: { x: 132, y: 205 },
  DM: { x: 100, y: 205 },

  // Central Midfielders & Wide Midfielders
  LM: { x: 36, y: 115 },
  LCM: { x: 68, y: 155 },
  CM: { x: 100, y: 155 },
  M: { x: 100, y: 155 },
  RCM: { x: 132, y: 155 },
  RM: { x: 164, y: 115 },

  // Attacking Midfielders
  LAM: { x: 68, y: 105 },
  CAM: { x: 100, y: 105 },
  RAM: { x: 132, y: 105 },
  AM: { x: 100, y: 105 },

  // Forwards & Wingers (attacking at top: Y = 50 - 60)
  LW: { x: 36, y: 60 },
  LS: { x: 68, y: 55 },
  CF: { x: 100, y: 50 },
  ST: { x: 100, y: 50 },
  F: { x: 100, y: 50 },
  RS: { x: 132, y: 55 },
  RW: { x: 164, y: 60 },
};

const POSITION_ALIASES: Record<string, string> = {
  CD: 'CB',
  CF: 'ST',
};

const GENERIC_POSITIONS = new Set(['D', 'M', 'F', 'G', 'UNKNOWN']);

const MIN_TACTICAL_MINS = 15;
const MIN_TACTICAL_SHARE = 0.01;
const MIN_SUB_ONLY_SHARE = 0.05;
const MAX_TABLE_POSITIONS = 5;

const allocateHareNiemeyerPercentages = (
  entries: Array<{ pos: string; totalMins: number }>
): PositionStat[] => {
  const totalDisplayedMins = entries.reduce((sum, item) => sum + item.totalMins, 0);
  if (totalDisplayedMins <= 0 || entries.length === 0) return [];
  if (entries.length === 1) {
    return [{ pos: entries[0].pos, mins: entries[0].totalMins, pct: 100 }];
  }

  const rawShares = entries.map((item) => (item.totalMins / totalDisplayedMins) * 100);
  const floors = rawShares.map(Math.floor);
  const remainder = 100 - floors.reduce((a, b) => a + b, 0);

  const remaindersWithMeta = rawShares
    .map((share, idx) => ({
      rem: share - floors[idx],
      mins: entries[idx].totalMins,
      idx,
    }))
    .sort((a, b) => {
      if (Math.abs(b.rem - a.rem) > 1e-9) {
        return b.rem - a.rem;
      }
      if (b.mins !== a.mins) {
        return b.mins - a.mins;
      }
      return a.idx - b.idx;
    });

  const adjustedPcts = [...floors];
  for (let i = 0; i < remainder; i++) {
    adjustedPcts[remaindersWithMeta[i].idx] += 1;
  }

  return entries.map((item, idx) => ({
    pos: item.pos,
    mins: item.totalMins,
    pct: adjustedPcts[idx],
  }));
};

const getSphereRadius = (pct: number) => {
  const clamped = Math.max(1, Math.min(100, pct));
  return 10.2 + Math.sqrt(clamped / 100) * 5.0; // Rango: 11.2px (4%) hasta 14.2px (65%) y 15.2px (100%)
};

const getSphereOpacity = (pct: number, isPrimary: boolean) => {
  if (isPrimary || pct >= 50) return 0.95;
  return Math.max(0.30, Math.min(0.85, 0.25 + (pct / 100) * 0.65));
};

const TimeInPosition: React.FC<TimeInPositionProps> = ({
  matchStats,
  isLoading = false,
  themeColor,
  title,
  className,
  playerName,
  lang = 'en',
}) => {
  const t1 = TRANSLATIONS[lang].floor1;
  const resolvedTitle = title ?? t1.timeInPositionTitle;
  const formatPos = (pos: string) => t1.posAbbr[pos] || pos;

  const { positionStats, pitchStats, totalMinutes } = useMemo(() => {
    if (!matchStats || matchStats.length === 0) {
      return {
        positionStats: [] as PositionStat[],
        pitchStats: [] as PositionStat[],
        totalMinutes: 0,
      };
    }

    let totalSeasonMins = 0;
    const accByPos: Record<string, { totalMins: number; startingMins: number; subMins: number }> = {};

    matchStats.forEach((m) => {
      const mins = m.minutes_played ?? 0;
      if (mins <= 0) return;

      totalSeasonMins += mins;

      if (!m.position) return;
      let pos = m.position.toUpperCase().trim();
      if (POSITION_ALIASES[pos]) {
        pos = POSITION_ALIASES[pos];
      }
      if (GENERIC_POSITIONS.has(pos) || !VERTICAL_POSITION_COORDS[pos]) {
        return;
      }

      if (!accByPos[pos]) {
        accByPos[pos] = { totalMins: 0, startingMins: 0, subMins: 0 };
      }
      accByPos[pos].totalMins += mins;
      if (m.position_source === 'sub_incident') {
        accByPos[pos].subMins += mins;
      } else {
        accByPos[pos].startingMins += mins;
      }
    });

    const rawEntries = Object.entries(accByPos)
      .map(([pos, acc]) => ({
        pos,
        totalMins: acc.totalMins,
        startingMins: acc.startingMins,
        subMins: acc.subMins,
      }))
      .sort((a, b) => b.totalMins - a.totalMins);

    const rawTacticalMins = rawEntries.reduce((sum, item) => sum + item.totalMins, 0);
    if (rawTacticalMins === 0) {
      return {
        positionStats: [] as PositionStat[],
        pitchStats: [] as PositionStat[],
        totalMinutes: totalSeasonMins,
      };
    }

    const hasAnyStart = rawEntries.some((item) => item.startingMins > 0);

    let filteredEntries = rawEntries.filter((item) => {
      const rawShare = item.totalMins / rawTacticalMins;
      if (item.totalMins < MIN_TACTICAL_MINS || rawShare < MIN_TACTICAL_SHARE) {
        return false;
      }
      if (hasAnyStart && item.startingMins === 0 && rawShare < MIN_SUB_ONLY_SHARE) {
        return false;
      }
      return true;
    });

    if (filteredEntries.length === 0 && rawEntries.length > 0) {
      filteredEntries = [rawEntries[0]];
    }

    const unifiedPitchStats = allocateHareNiemeyerPercentages(filteredEntries);
    const unifiedTableStats = unifiedPitchStats.slice(0, MAX_TABLE_POSITIONS);

    return {
      positionStats: unifiedTableStats,
      pitchStats: unifiedPitchStats,
      totalMinutes: totalSeasonMins,
    };
  }, [matchStats]);

  const topStats = positionStats;
  const primaryColor = themeColor || '#1e3a8a';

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
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-4 flex-[1] flex flex-col justify-start gap-2.5 min-h-0 overflow-hidden">
          {[0, 1, 2].map((idx) => (
            <div key={idx} className="grid grid-cols-[auto_1fr_auto] gap-3 items-center py-[2px]">
              <div className="w-[36px] h-[22px] rounded-full bg-slate-200 animate-pulse" />
              <div className="h-3 w-12 mx-auto bg-slate-200 rounded animate-pulse" />
              <div className="h-3 w-8 bg-slate-200 rounded animate-pulse" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className={className || 'w-full h-full flex-1 flex flex-col gap-[8px] min-h-0'}>
      {/* Top Card (Pitch - 3/4 vertical proportion) */}
      <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-2 flex-[3] flex flex-col justify-between min-h-0">
        {/* Header */}
        <div className="px-1">
          <div className="text-xs font-bold text-slate-900 text-center">
            {playerName ? `${playerName} — ${t1.timeInPositionTitle}` : resolvedTitle}
          </div>
          <div className="text-[10px] text-slate-500 text-center mb-1">
            {t1.minutesAcrossPositions(totalMinutes.toLocaleString(), pitchStats.length)}
          </div>
        </div>

        {pitchStats.length === 0 ? (
          <div className="h-48 flex items-center justify-center">
            <p className="text-xs text-slate-400">{t1.noPositionalData}</p>
          </div>
        ) : (
          /* Pitch SVG (viewBox="0 0 200 310") */
          <svg viewBox="0 0 200 310" className="w-full h-full flex-1 min-h-0 object-contain select-none">
            {/* Outer boundary with tactical turf fill #F5F7F4 */}
            <rect x="6" y="6" width="188" height="298" rx="3" fill="#F5F7F4" stroke="#1e293b" strokeWidth="1.1" />

            {/* Pitch Halfway Line, Center Circle & Center Spot */}
            <line x1="6" y1="155" x2="194" y2="155" stroke="#1e293b" strokeWidth="1.1" />
            <circle cx="100" cy="155" r="26" stroke="#1e293b" strokeWidth="1.1" fill="none" />
            <circle cx="100" cy="155" r="1.5" fill="#1e293b" />

            {/* Attacking Penalty Area & Goal Area (Top: Y = 6 to 54) */}
            <rect x="45" y="6" width="110" height="48" fill="none" stroke="#1e293b" strokeWidth="1.1" />
            <rect x="73" y="6" width="54" height="18" fill="none" stroke="#1e293b" strokeWidth="1.1" />
            <path d="M 82 54 A 20 20 0 0 0 118 54" stroke="#1e293b" strokeWidth="1.1" fill="none" />

            {/* Defending Penalty Area & Goal Area (Bottom: Y = 250 to 304, Upward Facing D-Arc) */}
            <rect x="45" y="250" width="110" height="54" fill="none" stroke="#1e293b" strokeWidth="1.1" />
            <rect x="73" y="286" width="54" height="18" fill="none" stroke="#1e293b" strokeWidth="1.1" />
            <path d="M 82 250 A 20 20 0 0 1 118 250" stroke="#1e293b" strokeWidth="1.1" fill="none" />

            {/* Corner Arcs */}
            <path d="M 6 11 A 5 5 0 0 0 11 6" stroke="#1e293b" strokeWidth="1.1" fill="none" />
            <path d="M 189 6 A 5 5 0 0 0 194 11" stroke="#1e293b" strokeWidth="1.1" fill="none" />
            <path d="M 6 299 A 5 5 0 0 1 11 304" stroke="#1e293b" strokeWidth="1.1" fill="none" />
            <path d="M 189 304 A 5 5 0 0 1 194 299" stroke="#1e293b" strokeWidth="1.1" fill="none" />

            {/* Pitch Position Nodes (Concentric 3-Layer Elastic Markers) */}
            {[...pitchStats].reverse().map((stat) => {
              const isPrimary = stat.pos === pitchStats[0]?.pos;
              const coords = VERTICAL_POSITION_COORDS[stat.pos];
              if (!coords) return null;

              const radius = getSphereRadius(stat.pct);
              const secondaryOpacity = getSphereOpacity(stat.pct, isPrimary);
              const displayPos = formatPos(stat.pos);

              return (
                <g key={stat.pos}>
                  {/* Capa 1: Borde exterior fino con color del club */}
                  <circle
                    cx={coords.x}
                    cy={coords.y}
                    r={radius}
                    fill="none"
                    stroke={primaryColor}
                    strokeWidth="0.85"
                    strokeOpacity={isPrimary ? 1.0 : Math.min(0.9, secondaryOpacity + 0.25)}
                  />

                  {/* Capa 2: Aro blanco intermedio separador contiguo */}
                  <circle
                    cx={coords.x}
                    cy={coords.y}
                    r={radius - 0.6}
                    fill="none"
                    stroke="#FFFFFF"
                    strokeWidth="0.65"
                  />

                  {/* Capa 3: Núcleo interior con color y opacidad del club */}
                  <circle
                    cx={coords.x}
                    cy={coords.y}
                    r={radius - 1.05}
                    fill={primaryColor}
                    fillOpacity={secondaryOpacity}
                  />

                  {/* Capa 4: Porcentaje con tipografía uniforme fija y contorno negro definido */}
                  <text
                    x={coords.x}
                    y={coords.y}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill="#FFFFFF"
                    stroke="#000000"
                    strokeWidth={0.85}
                    strokeLinejoin="round"
                    style={{ paintOrder: 'stroke fill' }}
                    fontSize="7.5"
                    fontWeight="bold"
                    className="select-none pointer-events-none"
                  >
                    {Math.round(stat.pct)}%
                  </text>

                  {/* Capa 5: Código de posición debajo de la esfera */}
                  <text
                    x={coords.x}
                    y={coords.y + radius + 8.2}
                    textAnchor="middle"
                    fill="#1a1d1c"
                    fontWeight="bold"
                    fontSize="7.2"
                    className="select-none pointer-events-none"
                  >
                    {displayPos}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
      </div>

      {/* Bottom Card (Top 5 Positions - exact unified integer % from pitch) */}
      {topStats.length > 0 && (
        <div className="bg-[#fafafa] border border-[#e0e0e0] rounded-[6px] p-4 flex-[1] flex flex-col justify-start min-h-0 overflow-hidden">
          {topStats.map((stat) => {
            const displayPos = formatPos(stat.pos);
            return (
              <div
                key={stat.pos}
                className="grid grid-cols-[auto_1fr_auto] gap-3 items-center py-[4px] text-[11px]"
              >
                <span
                  className="min-w-[36px] px-1.5 h-[22px] rounded-full text-[8.5px] font-bold flex items-center justify-center font-sans text-white shrink-0 whitespace-nowrap"
                  style={{ backgroundColor: primaryColor }}
                >
                  {displayPos}
                </span>
                <span className="tabular-nums font-semibold text-[#1a1d1c] text-center">
                  {stat.mins.toLocaleString()}
                </span>
                <span className="tabular-nums text-[#888888] text-right font-medium">
                  {stat.pct}%
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default TimeInPosition;
