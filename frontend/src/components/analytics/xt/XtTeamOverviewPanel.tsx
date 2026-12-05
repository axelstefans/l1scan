import React, { useState, useMemo, useRef } from 'react';
import { Download, Loader2, Info, X } from 'lucide-react';
import { toPng } from 'html-to-image';
import type { TeamMetricEntry } from '../../../services/api';
import { getTeamThemeColor } from '../../../utils/teams';
import {
  computeAntiCollisionLabels,
  computeMedian,
  generateCleanTicks,
  getShortClubName,
  getTeamTricode,
} from './xtHelpers';
import XtTeamTable, { EnrichedTeamXt, TeamSortKey } from './XtTeamTable';

const finiteOrNull = (val: number | null | undefined): number | null =>
  typeof val === 'number' && Number.isFinite(val) ? val : null;

const fmtNullable = (val: number | null | undefined, decimals: number): string =>
  typeof val === 'number' && Number.isFinite(val) ? val.toFixed(decimals) : '—';

export interface XtTeamOverviewPanelProps {
  teams: TeamMetricEntry[];
  tournamentLabel: string;
  selectedTeamId?: number | null;
  onSelectTeamId?: (teamId: number | null) => void;
}

type YAxisMode = 'xt_against_pg' | 'npxg_xt_pg';

export const XtTeamOverviewPanel: React.FC<XtTeamOverviewPanelProps> = ({
  teams,
  tournamentLabel,
  selectedTeamId = null,
  onSelectTeamId,
}) => {
  const panelRef = useRef<HTMLDivElement>(null);
  const [yAxisMode, setYAxisMode] = useState<YAxisMode>('xt_against_pg');
  const [sortKey, setSortKey] = useState<TeamSortKey>('xt_total_pg');
  const [sortDesc, setSortDesc] = useState<boolean>(true);
  const [hoveredTeam, setHoveredTeam] = useState<EnrichedTeamXt | null>(null);
  const [isExporting, setIsExporting] = useState<boolean>(false);

  const enrichedTeams = useMemo<EnrichedTeamXt[]>(() => {
    return teams.map((t) => {
      const xtMp = finiteOrNull(t.xt_matches_played);
      const validXtMp = xtMp !== null && xtMp > 0 ? xtMp : null;
      const totPos = finiteOrNull(t.xt_total_pos);
      const passPos = finiteOrNull(t.xt_pass_pos);
      const carryPos = finiteOrNull(t.xt_carry_pos);
      const totNet = finiteOrNull(t.xt_total_net);
      const agPos = finiteOrNull(t.xt_against_pos);

      const perXtMatch = (
        pgVal: number | null | undefined,
        rawVal: number | null
      ): number | null => {
        const direct = finiteOrNull(pgVal);
        if (direct !== null) return direct;
        if (rawVal !== null && validXtMp !== null) return rawVal / validXtMp;
        return null;
      };

      return {
        team_id: t.team_id,
        name: t.name,
        short_name: getShortClubName(t.team_id, t.name),
        tricode: getTeamTricode(t.team_id, t.name),
        primary_color: t.primary_color,
        matches_played: t.matches_played,
        xt_matches_played: xtMp,
        xt_total_pos: totPos,
        xt_total_pg: perXtMatch(t.xt_total_pos_pg, totPos),
        xt_pass_pg: perXtMatch(t.xt_pass_pos_pg, passPos),
        xt_carry_pg: perXtMatch(t.xt_carry_pos_pg, carryPos),
        xt_net_pg: perXtMatch(t.xt_total_net_pg, totNet),
        xt_against_pg: perXtMatch(t.xt_against_pos_pg, agPos),
        npxg_xt_pg: finiteOrNull(t.npxg_xt_pg),
      };
    });
  }, [teams]);

  const sortedTableTeams = useMemo(() => {
    const copy = [...enrichedTeams];
    copy.sort((a, b) => {
      const va = a[sortKey];
      const vb = b[sortKey];
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      const diff = va - vb;
      return sortDesc ? -diff : diff;
    });
    return copy;
  }, [enrichedTeams, sortKey, sortDesc]);

  const handleSortClick = (key: TeamSortKey) => {
    if (sortKey === key) {
      setSortDesc((prev) => !prev);
    } else {
      setSortKey(key);
      setSortDesc(key !== 'xt_against_pg');
    }
  };

  const handleToggleTeam = (teamId: number) => {
    if (!onSelectTeamId) return;
    onSelectTeamId(selectedTeamId === teamId ? null : teamId);
  };

  const handleExportPng = async () => {
    if (!panelRef.current || isExporting) return;
    setIsExporting(true);
    try {
      const dataUrl = await toPng(panelRef.current, {
        quality: 0.98,
        pixelRatio: 2,
        backgroundColor: '#ffffff',
        filter: (node) => {
          if (node instanceof HTMLElement && node.classList.contains('export-ignore')) {
            return false;
          }
          return true;
        },
      });
      const link = document.createElement('a');
      link.download = `Liga1_xT_Clubes_${tournamentLabel.replace(/\s+/g, '_')}.png`;
      link.href = dataUrl;
      link.click();
    } catch (err) {
      console.error('Failed to export team xT overview PNG:', err);
    } finally {
      setIsExporting(false);
    }
  };

  // Scatter Geometry & Scales
  const SVG_W = 540;
  const SVG_H = 408;
  const PAD_L = 54;
  const PAD_R = 20;
  const PAD_T = 22;
  const PAD_B = 46;
  const PLOT_W = SVG_W - PAD_L - PAD_R;
  const PLOT_H = SVG_H - PAD_T - PAD_B;

  const validScatterTeams = useMemo(() => {
    return enrichedTeams.filter((t) => {
      const yVal = yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_xt_pg;
      return t.xt_total_pg !== null && yVal !== null;
    });
  }, [enrichedTeams, yAxisMode]);

  const { xMin, xMax, yMin, yMax, xMed, yMed, xTicks, yTicks } = useMemo(() => {
    if (validScatterTeams.length === 0) {
      return {
        xMin: 1,
        xMax: 2,
        yMin: 1,
        yMax: 2,
        xMed: null as number | null,
        yMed: null as number | null,
        xTicks: [1.0, 1.5, 2.0],
        yTicks: [1.0, 1.5, 2.0],
      };
    }
    const xs = validScatterTeams.map((t) => t.xt_total_pg as number);
    const ys = validScatterTeams.map((t) =>
      (yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_xt_pg) as number
    );
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const spanX = Math.max(maxX - minX, 0.2);
    const spanY = Math.max(maxY - minY, 0.2);
    const domXMin = Math.max(0, minX - spanX * 0.14);
    const domXMax = maxX + spanX * 0.14;
    const domYMin = Math.max(0, minY - spanY * 0.14);
    const domYMax = maxY + spanY * 0.14;

    return {
      xMin: domXMin,
      xMax: domXMax,
      yMin: domYMin,
      yMax: domYMax,
      xMed: computeMedian(xs) as number | null,
      yMed: computeMedian(ys) as number | null,
      xTicks: generateCleanTicks(domXMin, domXMax, 5),
      yTicks: generateCleanTicks(domYMin, domYMax, 5),
    };
  }, [validScatterTeams, yAxisMode]);

  const toSvgX = (val: number) => PAD_L + ((val - xMin) / (xMax - xMin || 1)) * PLOT_W;
  const toSvgY = (val: number) => {
    const norm = (val - yMin) / (yMax - yMin || 1);
    return yAxisMode === 'xt_against_pg'
      ? PAD_T + norm * PLOT_H
      : PAD_T + (1 - norm) * PLOT_H;
  };

  const placedLabels = useMemo(() => {
    const nodes = validScatterTeams.map((t) => {
      const xVal = t.xt_total_pg as number;
      const yVal = (yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_xt_pg) as number;
      const isSelected = selectedTeamId === t.team_id;
      return {
        id: t.team_id,
        cx: toSvgX(xVal),
        cy: toSvgY(yVal),
        label: t.tricode,
        priority: isSelected ? 100 : xVal * 10,
      };
    });
    return computeAntiCollisionLabels(
      nodes,
      {
        xMin: PAD_L + 4,
        xMax: PAD_L + PLOT_W - 4,
        yMin: PAD_T + 14,
        yMax: PAD_T + PLOT_H - 14,
      },
      { charWidth: 5.4, labelHeight: 10, dotRadius: 6.5 }
    );
  }, [validScatterTeams, yAxisMode, xMin, xMax, yMin, yMax, selectedTeamId]);

  const activeTeam =
    hoveredTeam ?? (selectedTeamId ? enrichedTeams.find((t) => t.team_id === selectedTeamId) ?? null : null);

  const selectedTeamObj = selectedTeamId
    ? enrichedTeams.find((t) => t.team_id === selectedTeamId) ?? null
    : null;

  const quadrants =
    yAxisMode === 'xt_against_pg'
      ? {
          topRight: 'DOMINIO TERRITORIAL',
          topLeft: 'SÓLIDO SIN PROGRESIÓN',
          bottomRight: 'OFENSIVO / EXPUESTO',
          bottomLeft: 'BAJA PROGRESIÓN / FRÁGIL',
        }
      : {
          topRight: 'ALTO xT + ALTO npxG',
          topLeft: 'EFICAZ CON POCO xT',
          bottomRight: 'ALTO xT / BAJO npxG',
          bottomLeft: 'BAJO xT / BAJO npxG',
        };

  const axisHelpX =
    'Eje X (xT/PJ): amenaza de gol creada al progresar el balón con pases y conducciones en juego abierto (derecha = mayor progresión).';
  const axisHelpY =
    yAxisMode === 'xt_against_pg'
      ? 'Eje Y (xT concedido/PJ Inv.): amenaza territorial permitida al rival por partido (arriba = menor concesión y mejor solidez defensiva).'
      : 'Eje Y (npxG/PJ): goles esperados sin penales generados por partido (arriba = mayor calidad real de remates).';

  return (
    <div
      ref={panelRef}
      className="bg-white rounded-2xl border border-slate-200/90 shadow-xs p-4 sm:p-5 space-y-4"
    >
      {/* Header Bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-base sm:text-lg font-bold text-slate-900">
              Balance Colectivo de Expected Threat (xT) · {tournamentLabel}
            </h2>
            {selectedTeamObj && onSelectTeamId && (
              <button
                type="button"
                onClick={() => onSelectTeamId(null)}
                className="export-ignore inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-900 text-white hover:bg-slate-700 transition"
                title="Quitar filtro de club"
              >
                <span>{selectedTeamObj.short_name}</span>
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-0.5">
            Progresión territorial en juego abierto (pases y conducciones sobre grilla Markoviana 12×8, excluyendo córners G1)
          </p>
        </div>

        <div className="export-ignore flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-xs">
            <button
              type="button"
              onClick={() => setYAxisMode('xt_against_pg')}
              className={`px-2.5 py-1 rounded-md font-semibold transition-all ${
                yAxisMode === 'xt_against_pg'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              xT concedido
            </button>
            <button
              type="button"
              onClick={() => setYAxisMode('npxg_xt_pg')}
              className={`px-2.5 py-1 rounded-md font-semibold transition-all ${
                yAxisMode === 'npxg_xt_pg'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              npxG
            </button>
          </div>

          <button
            type="button"
            onClick={handleExportPng}
            disabled={isExporting}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 border border-slate-200 transition disabled:opacity-50"
          >
            {isExporting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
            <span>Descargar PNG</span>
          </button>
        </div>
      </div>

      {/* 2-Column Borderless Content: Scatter (Left) + 18-Club Compact Table (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        {/* Left: Borderless Minimalist SVG ScatterPlot */}
        <div className="lg:col-span-6 flex flex-col justify-between gap-2">
          <svg viewBox={`0 0 ${SVG_W} ${SVG_H}`} className="w-full h-auto block select-none">
            <rect
              x={PAD_L}
              y={PAD_T}
              width={PLOT_W}
              height={PLOT_H}
              fill="#ffffff"
              stroke="#e2e8f0"
              strokeWidth="0.9"
            />

            {/* X Gridlines & Numeric Ticks */}
            {xTicks.map((tick) => {
              const tx = toSvgX(tick);
              return (
                <g key={`xt-x-tick-${tick}`}>
                  <line x1={tx} y1={PAD_T} x2={tx} y2={PAD_T + PLOT_H} stroke="#f1f5f9" strokeWidth="0.9" />
                  <line x1={tx} y1={PAD_T + PLOT_H} x2={tx} y2={PAD_T + PLOT_H + 4} stroke="#94a3b8" strokeWidth="0.9" />
                  <text
                    x={tx}
                    y={PAD_T + PLOT_H + 15}
                    textAnchor="middle"
                    fontSize="9"
                    fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                    fill="#64748b"
                  >
                    {tick.toFixed(2)}
                  </text>
                </g>
              );
            })}

            {/* Y Gridlines & Numeric Ticks */}
            {yTicks.map((tick) => {
              const ty = toSvgY(tick);
              return (
                <g key={`xt-y-tick-${tick}`}>
                  <line x1={PAD_L} y1={ty} x2={PAD_L + PLOT_W} y2={ty} stroke="#f1f5f9" strokeWidth="0.9" />
                  <line x1={PAD_L - 4} y1={ty} x2={PAD_L} y2={ty} stroke="#94a3b8" strokeWidth="0.9" />
                  <text
                    x={PAD_L - 7}
                    y={ty + 3}
                    textAnchor="end"
                    fontSize="9"
                    fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                    fill="#64748b"
                  >
                    {tick.toFixed(2)}
                  </text>
                </g>
              );
            })}

            {/* Median Reference Lines */}
            {xMed !== null && (
              <>
                <line
                  x1={toSvgX(xMed)}
                  y1={PAD_T}
                  x2={toSvgX(xMed)}
                  y2={PAD_T + PLOT_H}
                  stroke="#cbd5e1"
                  strokeDasharray="4 3"
                  strokeWidth="1"
                />
                <text
                  x={toSvgX(xMed)}
                  y={PAD_T - 5}
                  textAnchor="middle"
                  fontSize="8"
                  fontWeight="600"
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                  fill="#94a3b8"
                >
                  Med {xMed.toFixed(2)}
                </text>
              </>
            )}
            {yMed !== null && (
              <>
                <line
                  x1={PAD_L}
                  y1={toSvgY(yMed)}
                  x2={PAD_L + PLOT_W}
                  y2={toSvgY(yMed)}
                  stroke="#cbd5e1"
                  strokeDasharray="4 3"
                  strokeWidth="1"
                />
                <text
                  x={PAD_L + PLOT_W - 4}
                  y={toSvgY(yMed) - 4}
                  textAnchor="end"
                  fontSize="8"
                  fontWeight="600"
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                  fill="#94a3b8"
                >
                  Med {yMed.toFixed(2)}
                </text>
              </>
            )}

            {/* 4 Discreet Corner Quadrant Labels (Uniform Neutral Grey) */}
            <text x={PAD_L + PLOT_W - 7} y={PAD_T + 13} textAnchor="end" fontSize="7.8" fontWeight="600" letterSpacing="0.3" fill="#94a3b8">
              {quadrants.topRight}
            </text>
            <text x={PAD_L + 7} y={PAD_T + 13} textAnchor="start" fontSize="7.8" fontWeight="600" letterSpacing="0.3" fill="#94a3b8">
              {quadrants.topLeft}
            </text>
            <text x={PAD_L + PLOT_W - 7} y={PAD_T + PLOT_H - 7} textAnchor="end" fontSize="7.8" fontWeight="600" letterSpacing="0.3" fill="#94a3b8">
              {quadrants.bottomRight}
            </text>
            <text x={PAD_L + 7} y={PAD_T + PLOT_H - 7} textAnchor="start" fontSize="7.8" fontWeight="600" letterSpacing="0.3" fill="#94a3b8">
              {quadrants.bottomLeft}
            </text>

            {/* Subtle Leader Lines */}
            {validScatterTeams.map((t) => {
              const placed = placedLabels[String(t.team_id)];
              if (!placed || !placed.needsLeader) return null;
              const cx = toSvgX(t.xt_total_pg as number);
              const cy = toSvgY((yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_xt_pg) as number);
              const dimmed = selectedTeamId !== null && selectedTeamId !== t.team_id;
              return (
                <line
                  key={`xt-leader-${t.team_id}`}
                  x1={cx}
                  y1={cy}
                  x2={placed.x}
                  y2={placed.y - 3}
                  stroke="#cbd5e1"
                  strokeWidth="0.75"
                  opacity={dimmed ? 0.35 : 0.85}
                  pointerEvents="none"
                />
              );
            })}

            {/* Club Dots in Club Primary Color (r=5.4, hover=6.5; others dim to ~35% when one is selected) */}
            {validScatterTeams.map((t) => {
              const cx = toSvgX(t.xt_total_pg as number);
              const yVal = (yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_xt_pg) as number;
              const cy = toSvgY(yVal);
              const primaryColor = getTeamThemeColor(t.name, t.primary_color, t.team_id);
              const isHovered = hoveredTeam?.team_id === t.team_id;
              const isSelected = selectedTeamId === t.team_id;
              const isDimmed = selectedTeamId !== null && !isSelected && !isHovered;
              const placed = placedLabels[String(t.team_id)];

              return (
                <g
                  key={`xt-club-node-${t.team_id}`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredTeam(t)}
                  onMouseLeave={() => setHoveredTeam(null)}
                  onClick={() => handleToggleTeam(t.team_id)}
                  opacity={isDimmed ? 0.35 : 1}
                >
                  {isSelected && (
                    <circle
                      cx={cx}
                      cy={cy}
                      r={9.5}
                      fill="none"
                      stroke={primaryColor}
                      strokeWidth="1.4"
                      strokeOpacity="0.45"
                    />
                  )}
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isHovered || isSelected ? 6.5 : 5.4}
                    fill={primaryColor}
                    stroke={isSelected ? '#0f172a' : '#ffffff'}
                    strokeWidth={isSelected ? 1.8 : 1.4}
                  />
                  {placed && (
                    <text
                      x={placed.x}
                      y={placed.y}
                      textAnchor={placed.anchor}
                      fontSize={isHovered || isSelected ? '9' : '8.2'}
                      fontWeight={isHovered || isSelected ? '800' : '600'}
                      fill={isHovered || isSelected ? '#0f172a' : '#64748b'}
                      style={{
                        paintOrder: 'stroke',
                        stroke: '#ffffff',
                        strokeWidth: 2.6,
                        strokeLinejoin: 'round',
                      }}
                    >
                      {t.tricode}
                    </text>
                  )}
                </g>
              );
            })}

            {/* Axis Titles */}
            <text
              x={PAD_L + PLOT_W / 2}
              y={SVG_H - 9}
              textAnchor="middle"
              fontSize="10"
              fontWeight="700"
              fill="#334155"
            >
              xT Generado por Partido (xT Total / PJ) →
            </text>
            <text
              x={14}
              y={PAD_T + PLOT_H / 2}
              textAnchor="middle"
              fontSize="10"
              fontWeight="700"
              fill="#334155"
              transform={`rotate(-90 14 ${PAD_T + PLOT_H / 2})`}
            >
              {yAxisMode === 'xt_against_pg'
                ? 'Menos xT Concedido / PJ (Mejor Defensa) →'
                : 'npxG por Partido →'}
            </text>
          </svg>

          {/* Discreet Single-Line Grey Median Footer + Info Tooltip for Axis Definitions */}
          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-500 min-h-[22px]">
            <div className="flex items-center gap-1.5 flex-wrap">
              {activeTeam ? (
                <span>
                  <strong className="text-slate-800">{activeTeam.short_name}</strong>{' '}
                  (
                  {activeTeam.xt_matches_played !== null &&
                  activeTeam.xt_matches_played < activeTeam.matches_played
                    ? `${activeTeam.xt_matches_played} PJ con datos de tracking`
                    : `${activeTeam.matches_played} PJ`}
                  ) ·{' '}
                  <span className="font-mono text-[10.5px]">
                    xT {fmtNullable(activeTeam.xt_total_pg, 3)} · Contra {fmtNullable(activeTeam.xt_against_pg, 3)} · npxG {fmtNullable(activeTeam.npxg_xt_pg, 2)}
                  </span>
                </span>
              ) : (
                <span>
                  Mediana Liga: <span className="font-mono text-slate-600">{fmtNullable(xMed, 3)}</span> xT/PJ ·{' '}
                  <span className="font-mono text-slate-600">{fmtNullable(yMed, 3)}</span>{' '}
                  {yAxisMode === 'xt_against_pg' ? 'xT concedido/PJ' : 'npxG/PJ'}
                </span>
              )}
            </div>

            <div className="export-ignore relative group inline-flex items-center">
              <button
                type="button"
                aria-label="Explicación de ejes del gráfico"
                className="inline-flex items-center gap-1 text-slate-400 hover:text-slate-700 transition-colors focus:outline-none"
                title={`${axisHelpX} ${axisHelpY}`}
              >
                <Info className="w-3.5 h-3.5" />
                <span className="text-[10.5px]">Ejes</span>
              </button>
              <div
                role="tooltip"
                className="pointer-events-none opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition-opacity duration-150 absolute right-0 bottom-full mb-2 z-30 w-72 p-3 rounded-lg bg-slate-900 text-white text-[10.5px] leading-relaxed shadow-lg space-y-1.5"
              >
                <p>{axisHelpX}</p>
                <p>{axisHelpY}</p>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Borderless 18-Club Typographic Table */}
        <XtTeamTable
          teams={sortedTableTeams}
          sortKey={sortKey}
          onSortClick={handleSortClick}
          selectedTeamId={selectedTeamId}
          hoveredTeamId={hoveredTeam?.team_id ?? null}
          onHoverTeam={setHoveredTeam}
          onToggleTeam={handleToggleTeam}
        />
      </div>
    </div>
  );
};

export default XtTeamOverviewPanel;
