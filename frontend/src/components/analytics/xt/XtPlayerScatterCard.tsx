import React, { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { rankingsApi, PlayerRankingEntry, TournamentFilter } from '../../../services/api';
import { getTeamThemeColor } from '../../../utils/teams';
import {
  computeAntiCollisionLabels,
  computeMedian,
  generateCleanTicks,
  getShortClubName,
  getShortPlayerLabel,
  resolveTeamIdFromName,
} from './xtHelpers';

export interface XtPlayerScatterCardProps {
  tournament: TournamentFilter;
  minMinutes: number;
  roleParam?: string;
  selectedTeamId: number | null;
  selectedPlayerId: number | null;
  onSelectPlayer: (playerId: number) => void;
}

type ScatterAxisPair = 'pass_vs_carry' | 'total_vs_pass_share';

interface PlayerScatterPoint {
  player_id: number;
  name: string;
  shortName: string;
  team_name: string | null;
  shortClub: string;
  teamId: number | null;
  role: string;
  minutes_played: number | null;
  x: number;
  y: number;
  score: number;
}

const parseStrictNumber = (val: number | string | null | undefined): number | null => {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  return Number.isFinite(num) ? num : null;
};

export const XtPlayerScatterCard: React.FC<XtPlayerScatterCardProps> = ({
  tournament,
  minMinutes,
  roleParam,
  selectedTeamId,
  selectedPlayerId,
  onSelectPlayer,
}) => {
  const [axisPair, setAxisPair] = useState<ScatterAxisPair>('pass_vs_carry');
  const [hoveredPoint, setHoveredPoint] = useState<PlayerScatterPoint | null>(null);

  const excludeGoalkeepers = roleParam !== 'Goalkeeper';
  const xStat = axisPair === 'pass_vs_carry' ? 'xt_pass_pos_p90' : 'xt_total_pos_p90';
  const yStat = axisPair === 'pass_vs_carry' ? 'xt_carry_pos_p90' : 'xt_pass_pos_p90';

  const { data: xPool = [], isLoading: loadingX } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['xt-scatter-pool', xStat, roleParam, minMinutes, tournament, excludeGoalkeepers],
    queryFn: () =>
      rankingsApi.getTopPlayers(
        xStat,
        500,
        undefined,
        minMinutes,
        roleParam,
        tournament,
        excludeGoalkeepers
      ),
    staleTime: 5 * 60 * 1000,
  });

  const { data: yPool = [], isLoading: loadingY } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['xt-scatter-pool', yStat, roleParam, minMinutes, tournament, excludeGoalkeepers],
    queryFn: () =>
      rankingsApi.getTopPlayers(
        yStat,
        500,
        undefined,
        minMinutes,
        roleParam,
        tournament,
        excludeGoalkeepers
      ),
    staleTime: 5 * 60 * 1000,
  });

  const points = useMemo<PlayerScatterPoint[]>(() => {
    const yMap = new Map<number, number>();
    for (const row of yPool) {
      const val = parseStrictNumber(row.value);
      if (val !== null) yMap.set(row.player_id, val);
    }

    const merged: PlayerScatterPoint[] = [];
    for (const row of xPool) {
      const xVal = parseStrictNumber(row.value);
      const rawYVal = yMap.get(row.player_id);
      if (xVal === null || rawYVal === undefined) continue;

      let yVal: number | null;
      if (axisPair === 'total_vs_pass_share') {
        yVal = xVal > 0 ? (rawYVal / xVal) * 100 : null;
      } else {
        yVal = rawYVal;
      }
      if (yVal === null || !Number.isFinite(yVal)) continue;

      const safeTeamName = row.team_name?.trim() || null;
      const teamId = resolveTeamIdFromName(safeTeamName);
      const rawShortClub = getShortClubName(teamId, safeTeamName);
      const shortClub = rawShortClub && rawShortClub !== '-' ? rawShortClub : '—';
      merged.push({
        player_id: row.player_id,
        name: row.name,
        shortName: getShortPlayerLabel(row.name),
        team_name: safeTeamName,
        shortClub,
        teamId,
        role: row.role_group || row.position_group || '—',
        minutes_played: row.minutes_played ?? null,
        x: xVal,
        y: yVal,
        score: axisPair === 'pass_vs_carry' ? xVal + Math.max(0, yVal) : xVal,
      });
    }
    return merged;
  }, [xPool, yPool, axisPair]);

  const highlightedIds = useMemo<Set<number>>(() => {
    const set = new Set<number>();
    if (selectedPlayerId) set.add(selectedPlayerId);

    if (selectedTeamId !== null) {
      const clubPlayers = points
        .filter((p) => p.teamId === selectedTeamId)
        .sort((a, b) => b.score - a.score);
      clubPlayers.forEach((p) => set.add(p.player_id));
    } else {
      const leaders = [...points].sort((a, b) => b.score - a.score).slice(0, 7);
      leaders.forEach((p) => set.add(p.player_id));
    }
    return set;
  }, [points, selectedTeamId, selectedPlayerId]);

  // SVG Layout
  const SVG_W = 540;
  const SVG_H = 392;
  const PAD_L = 52;
  const PAD_R = 22;
  const PAD_T = 22;
  const PAD_B = 46;
  const PLOT_W = SVG_W - PAD_L - PAD_R;
  const PLOT_H = SVG_H - PAD_T - PAD_B;

  const { xMin, xMax, yMin, yMax, xMed, yMed, xTicks, yTicks } = useMemo(() => {
    if (points.length === 0) {
      return {
        xMin: 0,
        xMax: 0.25,
        yMin: 0,
        yMax: 0.15,
        xMed: 0.1,
        yMed: 0.05,
        xTicks: [0, 0.1, 0.2],
        yTicks: [0, 0.05, 0.1, 0.15],
      };
    }
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const spanX = Math.max(maxX - minX, 0.04);
    const spanY = axisPair === 'total_vs_pass_share' ? Math.max(maxY - minY, 10) : Math.max(maxY - minY, 0.04);
    const domXMin = Math.max(0, minX - spanX * 0.08);
    const domXMax = maxX + spanX * 0.12;
    const domYMin = Math.max(0, minY - spanY * 0.08);
    const domYMax =
      axisPair === 'total_vs_pass_share'
        ? Math.min(106, maxY + Math.max(spanY * 0.08, 4))
        : maxY + spanY * 0.12;

    const rawYTicks = generateCleanTicks(domYMin, domYMax, 5);
    const cleanYTicks =
      axisPair === 'total_vs_pass_share'
        ? rawYTicks.filter((t) => t <= 100)
        : rawYTicks;

    return {
      xMin: domXMin,
      xMax: domXMax,
      yMin: domYMin,
      yMax: domYMax,
      xMed: computeMedian(xs),
      yMed: computeMedian(ys),
      xTicks: generateCleanTicks(domXMin, domXMax, 5),
      yTicks: cleanYTicks,
    };
  }, [points, axisPair]);

  const toSvgX = (val: number) => PAD_L + ((val - xMin) / (xMax - xMin || 1)) * PLOT_W;
  const toSvgY = (val: number) => PAD_T + (1 - (val - yMin) / (yMax - yMin || 1)) * PLOT_H;

  // Label only selected player + top highlighted subset (max 8 labels to preserve minimalism).
  // When a club is selected, prioritize players from that club first.
  const labeledPoints = useMemo(() => {
    const candidates = points.filter((p) => highlightedIds.has(p.player_id));
    candidates.sort((a, b) => {
      if (selectedTeamId !== null) {
        const aInClub = a.teamId === selectedTeamId;
        const bInClub = b.teamId === selectedTeamId;
        if (aInClub !== bInClub) return aInClub ? -1 : 1;
      }
      if (a.player_id === selectedPlayerId) return -1;
      if (b.player_id === selectedPlayerId) return 1;
      return b.score - a.score;
    });
    return candidates.slice(0, 8);
  }, [points, highlightedIds, selectedPlayerId, selectedTeamId]);

  const placedLabels = useMemo(() => {
    return computeAntiCollisionLabels(
      labeledPoints.map((p) => ({
        id: p.player_id,
        cx: toSvgX(p.x),
        cy: toSvgY(p.y),
        label: p.shortName,
        priority:
          p.player_id === selectedPlayerId
            ? 1000
            : selectedTeamId !== null && p.teamId === selectedTeamId
            ? 500 + p.score * 100
            : p.score * 100,
      })),
      {
        xMin: PAD_L + 4,
        xMax: PAD_L + PLOT_W - 4,
        yMin: PAD_T + 14,
        yMax: PAD_T + PLOT_H - 12,
      },
      {
        charWidth: 4.9,
        labelHeight: 10,
        dotRadius: 6,
        obstacles: points.map((p) => ({
          id: p.player_id,
          cx: toSvgX(p.x),
          cy: toSvgY(p.y),
          radius: highlightedIds.has(p.player_id) ? 6 : selectedTeamId !== null ? 2.5 : 3.0,
        })),
      }
    );
  }, [labeledPoints, points, highlightedIds, xMin, xMax, yMin, yMax, selectedPlayerId, selectedTeamId]);

  const clubPointsCount = useMemo(
    () =>
      selectedTeamId === null
        ? 0
        : points.filter((p) => p.teamId === selectedTeamId).length,
    [points, selectedTeamId]
  );

  const isLoading = loadingX || loadingY;
  const xAxisLabel =
    axisPair === 'pass_vs_carry' ? 'xT por Pase / 90 →' : 'xT Total Positivo / 90 →';
  const yAxisLabel =
    axisPair === 'pass_vs_carry' ? 'xT por Conducción / 90 →' : '% xT vía Pase →';

  const activePoint =
    hoveredPoint ?? points.find((p) => p.player_id === selectedPlayerId) ?? null;

  return (
    <div className="p-3.5 space-y-2.5">
      {/* Compact Axis Preset Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200">
          <button
            type="button"
            onClick={() => setAxisPair('pass_vs_carry')}
            className={`px-2 py-0.5 rounded-md font-semibold transition ${
              axisPair === 'pass_vs_carry'
                ? 'bg-white text-slate-900 shadow-2xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Pase vs Conducción / 90
          </button>
          <button
            type="button"
            onClick={() => setAxisPair('total_vs_pass_share')}
            className={`px-2 py-0.5 rounded-md font-semibold transition ${
              axisPair === 'total_vs_pass_share'
                ? 'bg-white text-slate-900 shadow-2xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            xT Total vs % Pase
          </button>
        </div>

        <span className="text-slate-500 font-mono text-[10.5px]">
          {selectedTeamId !== null
            ? `${clubPointsCount} del club · Pool: ${points.length}`
            : `Pool: ${points.length} jugadores`}
        </span>
      </div>

      {isLoading ? (
        <div className="h-[360px] flex flex-col items-center justify-center bg-slate-50/70 rounded-lg border border-dashed border-slate-200">
          <Loader2 className="w-6 h-6 text-slate-400 animate-spin mb-1.5" />
          <span className="text-xs text-slate-500">Cargando dispersión de jugadores...</span>
        </div>
      ) : points.length === 0 ? (
        <div className="h-[360px] flex items-center justify-center bg-slate-50/70 rounded-lg border border-slate-200 text-xs text-slate-400 italic">
          No hay jugadores calificados para este filtro.
        </div>
      ) : (
        <svg viewBox={`0 0 ${SVG_W} ${SVG_H}`} className="w-full h-auto block select-none">
          <rect
            x={PAD_L}
            y={PAD_T}
            width={PLOT_W}
            height={PLOT_H}
            fill="#ffffff"
            stroke="#cbd5e1"
            strokeWidth="0.9"
          />

          {/* X Gridlines & Ticks */}
          {xTicks.map((tick) => {
            const tx = toSvgX(tick);
            return (
              <g key={`p-xt-x-${tick}`}>
                <line x1={tx} y1={PAD_T} x2={tx} y2={PAD_T + PLOT_H} stroke="#f1f5f9" strokeWidth="0.9" />
                <line x1={tx} y1={PAD_T + PLOT_H} x2={tx} y2={PAD_T + PLOT_H + 4} stroke="#94a3b8" strokeWidth="0.9" />
                <text
                  x={tx}
                  y={PAD_T + PLOT_H + 14}
                  textAnchor="middle"
                  fontSize="8.8"
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                  fill="#64748b"
                >
                  {tick.toFixed(2)}
                </text>
              </g>
            );
          })}

          {/* Y Gridlines & Ticks */}
          {yTicks.map((tick) => {
            const ty = toSvgY(tick);
            return (
              <g key={`p-xt-y-${tick}`}>
                <line x1={PAD_L} y1={ty} x2={PAD_L + PLOT_W} y2={ty} stroke="#f1f5f9" strokeWidth="0.9" />
                <line x1={PAD_L - 4} y1={ty} x2={PAD_L} y2={ty} stroke="#94a3b8" strokeWidth="0.9" />
                <text
                  x={PAD_L - 7}
                  y={ty + 3}
                  textAnchor="end"
                  fontSize="8.8"
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                  fill="#64748b"
                >
                  {axisPair === 'total_vs_pass_share' ? `${Math.round(tick)}%` : tick.toFixed(2)}
                </text>
              </g>
            );
          })}

          {/* Median Reference Lines */}
          <line
            x1={toSvgX(xMed)}
            y1={PAD_T}
            x2={toSvgX(xMed)}
            y2={PAD_T + PLOT_H}
            stroke="#94a3b8"
            strokeDasharray="4 3"
            strokeWidth="1"
          />
          <line
            x1={PAD_L}
            y1={toSvgY(yMed)}
            x2={PAD_L + PLOT_W}
            y2={toSvgY(yMed)}
            stroke="#94a3b8"
            strokeDasharray="4 3"
            strokeWidth="1"
          />

          <text
            x={toSvgX(xMed)}
            y={PAD_T - 5}
            textAnchor="middle"
            fontSize="7.8"
            fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
            fill="#64748b"
          >
            Med {xMed.toFixed(3)}
          </text>
          <text
            x={PAD_L + PLOT_W - 4}
            y={toSvgY(yMed) - 4}
            textAnchor="end"
            fontSize="7.8"
            fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
            fill="#64748b"
          >
            {axisPair === 'total_vs_pass_share' ? `Med ${yMed.toFixed(1)}%` : `Med ${yMed.toFixed(3)}`}
          </text>

          {/* Background Neutral Pool Points */}
          {points
            .filter((p) => !highlightedIds.has(p.player_id))
            .map((p) => {
              const isHov = hoveredPoint?.player_id === p.player_id;
              const isClubFiltered = selectedTeamId !== null;
              return (
                <circle
                  key={`xt-bg-pt-${p.player_id}`}
                  cx={toSvgX(p.x)}
                  cy={toSvgY(p.y)}
                  r={isHov ? (isClubFiltered ? 4.5 : 4.8) : isClubFiltered ? 2.0 : 2.5}
                  fill={isHov ? (isClubFiltered ? '#475569' : '#334155') : isClubFiltered ? '#cbd5e1' : '#94a3b8'}
                  fillOpacity={isHov ? (isClubFiltered ? 0.85 : 0.95) : isClubFiltered ? 0.11 : 0.28}
                  stroke={isHov ? '#ffffff' : 'none'}
                  strokeWidth={isHov ? 1.2 : 0}
                  className="cursor-pointer transition-all"
                  onMouseEnter={() => setHoveredPoint(p)}
                  onMouseLeave={() => setHoveredPoint(null)}
                  onClick={() => onSelectPlayer(p.player_id)}
                />
              );
            })}

          {/* Leader Lines for Highlighted Labels */}
          {labeledPoints.map((p) => {
            const placed = placedLabels[String(p.player_id)];
            if (!placed || !placed.needsLeader) return null;
            return (
              <line
                key={`xt-p-leader-${p.player_id}`}
                x1={toSvgX(p.x)}
                y1={toSvgY(p.y)}
                x2={placed.x}
                y2={placed.y - 3}
                stroke="#cbd5e1"
                strokeWidth="0.75"
                pointerEvents="none"
              />
            );
          })}

          {/* Highlighted Points (Selected Player + Leaders or Club Players) */}
          {points
            .filter((p) => highlightedIds.has(p.player_id))
            .map((p) => {
              const cx = toSvgX(p.x);
              const cy = toSvgY(p.y);
              const isSelected = p.player_id === selectedPlayerId;
              const isHov = hoveredPoint?.player_id === p.player_id;
              const fillColor = getTeamThemeColor(p.team_name, null, p.teamId);

              return (
                <g
                  key={`xt-hi-pt-${p.player_id}`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredPoint(p)}
                  onMouseLeave={() => setHoveredPoint(null)}
                  onClick={() => onSelectPlayer(p.player_id)}
                >
                  {isSelected && (
                    <circle
                      cx={cx}
                      cy={cy}
                      r={9}
                      fill="none"
                      stroke="#059669"
                      strokeWidth="1.4"
                      strokeOpacity="0.45"
                    />
                  )}
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isSelected ? 6.2 : isHov ? 5.8 : selectedTeamId !== null ? 5.0 : 4.8}
                    fill={fillColor}
                    stroke={isSelected ? '#0f172a' : '#ffffff'}
                    strokeWidth={isSelected ? 1.8 : 1.3}
                  />
                </g>
              );
            })}

          {/* Highlighted Text Labels */}
          {labeledPoints.map((p) => {
            const placed = placedLabels[String(p.player_id)];
            if (!placed) return null;
            const isSelected = p.player_id === selectedPlayerId;
            return (
              <text
                key={`xt-p-lbl-${p.player_id}`}
                x={placed.x}
                y={placed.y}
                textAnchor={placed.anchor}
                fontSize={isSelected ? '9' : '8.2'}
                fontWeight={isSelected ? '800' : '600'}
                fill={isSelected ? '#0f172a' : '#334155'}
                pointerEvents="none"
                style={{
                  paintOrder: 'stroke',
                  stroke: '#ffffff',
                  strokeWidth: 2.5,
                  strokeLinejoin: 'round',
                }}
              >
                {p.shortName}
              </text>
            );
          })}

          {/* Axis Labels */}
          <text
            x={PAD_L + PLOT_W / 2}
            y={SVG_H - 9}
            textAnchor="middle"
            fontSize="9.8"
            fontWeight="700"
            fill="#334155"
          >
            {xAxisLabel}
          </text>
          <text
            x={14}
            y={PAD_T + PLOT_H / 2}
            textAnchor="middle"
            fontSize="9.8"
            fontWeight="700"
            fill="#334155"
            transform={`rotate(-90 14 ${PAD_T + PLOT_H / 2})`}
          >
            {yAxisLabel}
          </text>
        </svg>
      )}

      {/* Active Point Readout Bar */}
      <div className="px-2.5 py-1.5 rounded-lg bg-slate-50 border border-slate-200/80 text-[11px] text-slate-600 flex flex-wrap items-center justify-between gap-1.5 min-h-[30px]">
        {activePoint ? (
          <>
            <span className="font-semibold text-slate-900">
              {activePoint.name}{' '}
              <span className="font-normal text-slate-500">
                ({activePoint.shortClub} · {activePoint.role} ·{' '}
                {activePoint.minutes_played !== null ? `${activePoint.minutes_played} min` : '—'})
              </span>
            </span>
            <span className="font-mono text-[10.5px] text-slate-800">
              {axisPair === 'pass_vs_carry' ? (
                <>
                  Pase: <strong className="text-emerald-700">{activePoint.x.toFixed(3)}</strong> · Cond.:{' '}
                  <strong className="text-teal-700">{activePoint.y.toFixed(3)}</strong>
                </>
              ) : (
                <>
                  Total: <strong className="text-emerald-700">{activePoint.x.toFixed(3)}</strong> · Vía Pase:{' '}
                  <strong className="text-teal-700">{activePoint.y.toFixed(1)}%</strong>
                </>
              )}
            </span>
          </>
        ) : (
          <span className="text-slate-400">
            Haz clic en cualquier punto para inspeccionar su mapa micro-espacial 12×8
          </span>
        )}
      </div>
    </div>
  );
};

export default XtPlayerScatterCard;
