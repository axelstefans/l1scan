import React, { useState, useMemo, useRef } from 'react';
import { Download, Loader2, ArrowUpDown } from 'lucide-react';
import { toPng } from 'html-to-image';
import type { TeamMetricEntry } from '../../../services/api';
import { getTeamCrestUrl, getTeamThemeColor, getTeamTricode } from '../../../utils/teams';

export interface XtTeamOverviewPanelProps {
  teams: TeamMetricEntry[];
  tournamentLabel: string;
}

type YAxisMode = 'xt_against_pg' | 'npxg_pg';
type TeamSortKey =
  | 'xt_total_pg'
  | 'xt_pass_pg'
  | 'xt_carry_pg'
  | 'xt_net_pg'
  | 'xt_against_pg'
  | 'npxg_pg';

interface EnrichedTeamXt {
  team_id: number;
  name: string;
  logo_url: string | null;
  primary_color: string | null;
  matches_played: number;
  xt_total_pos: number;
  xt_total_pg: number;
  xt_pass_pg: number;
  xt_carry_pg: number;
  xt_net_pg: number;
  xt_against_pg: number;
  npxg_pg: number;
}

function computeMedian(values: number[]): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export const XtTeamOverviewPanel: React.FC<XtTeamOverviewPanelProps> = ({
  teams,
  tournamentLabel,
}) => {
  const panelRef = useRef<HTMLDivElement>(null);
  const [yAxisMode, setYAxisMode] = useState<YAxisMode>('xt_against_pg');
  const [sortKey, setSortKey] = useState<TeamSortKey>('xt_total_pg');
  const [sortDesc, setSortDesc] = useState<boolean>(true);
  const [hoveredTeam, setHoveredTeam] = useState<EnrichedTeamXt | null>(null);
  const [isExporting, setIsExporting] = useState<boolean>(false);

  const enrichedTeams = useMemo<EnrichedTeamXt[]>(() => {
    return teams.map((t) => {
      const mp = Math.max(t.matches_played || 1, 1);
      const totPos = t.xt_total_pos ?? 0;
      const passPos = t.xt_pass_pos ?? 0;
      const carryPos = t.xt_carry_pos ?? 0;
      const totNet = t.xt_total_net ?? 0;
      const agPos = t.xt_against_pos ?? 0;
      return {
        team_id: t.team_id,
        name: t.name,
        logo_url: t.logo_url,
        primary_color: t.primary_color,
        matches_played: t.matches_played,
        xt_total_pos: totPos,
        xt_total_pg: t.xt_total_pos_pg ?? totPos / mp,
        xt_pass_pg: passPos / mp,
        xt_carry_pg: carryPos / mp,
        xt_net_pg: totNet / mp,
        xt_against_pg: t.xt_against_pos_pg ?? agPos / mp,
        npxg_pg: (t.npxg ?? 0) / mp,
      };
    });
  }, [teams]);

  const sortedTableTeams = useMemo(() => {
    const copy = [...enrichedTeams];
    copy.sort((a, b) => {
      const diff = a[sortKey] - b[sortKey];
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
  const SVG_H = 380;
  const PAD_L = 52;
  const PAD_R = 26;
  const PAD_T = 28;
  const PAD_B = 42;
  const PLOT_W = SVG_W - PAD_L - PAD_R;
  const PLOT_H = SVG_H - PAD_T - PAD_B;

  const { xMin, xMax, yMin, yMax, xMed, yMed } = useMemo(() => {
    if (enrichedTeams.length === 0) {
      return { xMin: 1, xMax: 2, yMin: 1, yMax: 2, xMed: 1.5, yMed: 1.5 };
    }
    const xs = enrichedTeams.map((t) => t.xt_total_pg);
    const ys = enrichedTeams.map((t) =>
      yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_pg
    );
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const spanX = Math.max(maxX - minX, 0.2);
    const spanY = Math.max(maxY - minY, 0.2);
    return {
      xMin: minX - spanX * 0.12,
      xMax: maxX + spanX * 0.12,
      yMin: minY - spanY * 0.12,
      yMax: maxY + spanY * 0.12,
      xMed: computeMedian(xs),
      yMed: computeMedian(ys),
    };
  }, [enrichedTeams, yAxisMode]);

  const toSvgX = (val: number) => PAD_L + ((val - xMin) / (xMax - xMin || 1)) * PLOT_W;
  const toSvgY = (val: number) => {
    const norm = (val - yMin) / (yMax - yMin || 1);
    // Invert when plotting xt_against_pg so lower threat conceded is at the top
    return yAxisMode === 'xt_against_pg'
      ? PAD_T + norm * PLOT_H
      : PAD_T + (1 - norm) * PLOT_H;
  };

  return (
    <div
      ref={panelRef}
      className="bg-white rounded-2xl border border-slate-200/90 shadow-xs p-4 sm:p-6 space-y-4"
    >
      {/* Header Bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-slate-900">
            Balance Colectivo de Expected Threat (xT) • {tournamentLabel}
          </h2>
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
              Eje Y: xT Concedido / PJ (Inv.)
            </button>
            <button
              type="button"
              onClick={() => setYAxisMode('npxg_pg')}
              className={`px-2.5 py-1 rounded-md font-semibold transition-all ${
                yAxisMode === 'npxg_pg'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Eje Y: npxG / PJ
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

      {/* 2-Column Content: Quadrant Chart (Left) + Club Table (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left: SVG Quadrant Scatter */}
        <div className="lg:col-span-6 bg-slate-50/60 rounded-xl border border-slate-200/80 p-3">
          <svg viewBox={`0 0 ${SVG_W} ${SVG_H}`} className="w-full h-auto block">
            <rect
              x={PAD_L}
              y={PAD_T}
              width={PLOT_W}
              height={PLOT_H}
              fill="#ffffff"
              stroke="#e2e8f0"
            />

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

            {/* Quadrant Watermarks */}
            <text x={PAD_L + PLOT_W - 6} y={PAD_T + 14} textAnchor="end" fontSize="9" fontWeight="700" fill="#059669">
              {yAxisMode === 'xt_against_pg' ? 'DOMINIO TERRITORIAL (+xT / -xT Contra)' : 'ALTO xT + ALTO npxG'}
            </text>
            <text x={PAD_L + 6} y={PAD_T + PLOT_H - 8} textAnchor="start" fontSize="9" fontWeight="600" fill="#94a3b8">
              {yAxisMode === 'xt_against_pg' ? 'BAJA PROGRESIÓN / FRÁGIL' : 'BAJO xT / BAJO npxG'}
            </text>

            {/* Club Nodes */}
            {enrichedTeams.map((t) => {
              const cx = toSvgX(t.xt_total_pg);
              const yVal = yAxisMode === 'xt_against_pg' ? t.xt_against_pg : t.npxg_pg;
              const cy = toSvgY(yVal);
              const color = getTeamThemeColor(t.name, t.primary_color, t.team_id);
              const isHovered = hoveredTeam?.team_id === t.team_id;

              return (
                <g
                  key={`xt-club-node-${t.team_id}`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredTeam(t)}
                  onMouseLeave={() => setHoveredTeam(null)}
                >
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isHovered ? 12 : 9.5}
                    fill="#ffffff"
                    stroke={color}
                    strokeWidth={isHovered ? 2.2 : 1.5}
                  />
                  <image
                    href={getTeamCrestUrl(t.team_id, t.logo_url)}
                    x={cx - 7}
                    y={cy - 7}
                    width="14"
                    height="14"
                  />
                  <text
                    x={cx}
                    y={cy + 16}
                    textAnchor="middle"
                    fontSize="8.5"
                    fontWeight="700"
                    fill="#1e293b"
                  >
                    {getTeamTricode(t.team_id, t.name)}
                  </text>
                </g>
              );
            })}

            {/* Axis Labels */}
            <text
              x={PAD_L + PLOT_W / 2}
              y={SVG_H - 10}
              textAnchor="middle"
              fontSize="10.5"
              fontWeight="700"
              fill="#334155"
            >
              xT Generado por Partido (xT Total / PJ) →
            </text>
            <text
              x={15}
              y={PAD_T + PLOT_H / 2}
              textAnchor="middle"
              fontSize="10.5"
              fontWeight="700"
              fill="#334155"
              transform={`rotate(-90 15 ${PAD_T + PLOT_H / 2})`}
            >
              {yAxisMode === 'xt_against_pg'
                ? '← Menos xT Concedido / PJ (Mejor Defensa)'
                : 'npxG por Partido →'}
            </text>
          </svg>

          <div className="mt-2 px-2 py-1.5 bg-white rounded-lg border border-slate-200/70 text-[11px] text-slate-600 flex items-center justify-between">
            <span>
              Mediana Liga: <strong>{xMed.toFixed(3)} xT/PJ</strong> ·{' '}
              <strong>
                {yMed.toFixed(3)} {yAxisMode === 'xt_against_pg' ? 'xT Contra/PJ' : 'npxG/PJ'}
              </strong>
            </span>
            {hoveredTeam && (
              <span className="font-mono font-bold text-slate-900">
                {hoveredTeam.name}: {hoveredTeam.xt_total_pg.toFixed(3)} xT/PJ | Contra:{' '}
                {hoveredTeam.xt_against_pg.toFixed(3)}
              </span>
            )}
          </div>
        </div>

        {/* Right: Sortable Club Table */}
        <div className="lg:col-span-6 overflow-x-auto max-h-[420px] overflow-y-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs border-collapse">
            <thead className="bg-slate-50 sticky top-0 z-10 border-b border-slate-200 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="py-2.5 pl-3 pr-1 text-center w-7">#</th>
                <th className="py-2.5 px-2">Club</th>
                <th
                  onClick={() => handleSortClick('xt_total_pg')}
                  className="py-2.5 px-2 text-right cursor-pointer hover:text-slate-900"
                >
                  <span className="inline-flex items-center gap-0.5">
                    xT/PJ <ArrowUpDown className="w-3 h-3" />
                  </span>
                </th>
                <th
                  onClick={() => handleSortClick('xt_pass_pg')}
                  className="py-2.5 px-2 text-right cursor-pointer hover:text-slate-900"
                >
                  Pase/PJ
                </th>
                <th
                  onClick={() => handleSortClick('xt_carry_pg')}
                  className="py-2.5 px-2 text-right cursor-pointer hover:text-slate-900"
                >
                  Cond./PJ
                </th>
                <th
                  onClick={() => handleSortClick('xt_net_pg')}
                  className="py-2.5 px-2 text-right cursor-pointer hover:text-slate-900"
                >
                  Neto/PJ
                </th>
                <th
                  onClick={() => handleSortClick('xt_against_pg')}
                  className="py-2.5 px-2 text-right cursor-pointer hover:text-slate-900"
                >
                  Contra/PJ
                </th>
                <th
                  onClick={() => handleSortClick('npxg_pg')}
                  className="py-2.5 pr-3 pl-2 text-right cursor-pointer hover:text-slate-900"
                >
                  npxG/PJ
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {sortedTableTeams.map((t, idx) => (
                <tr
                  key={`xt-table-row-${t.team_id}`}
                  onMouseEnter={() => setHoveredTeam(t)}
                  onMouseLeave={() => setHoveredTeam(null)}
                  className="hover:bg-slate-50/90 transition-colors"
                >
                  <td className="py-2 pl-3 pr-1 text-center font-mono text-slate-400 font-semibold">
                    {idx + 1}
                  </td>
                  <td className="py-2 px-2 font-semibold text-slate-800 flex items-center gap-2">
                    <img
                      src={getTeamCrestUrl(t.team_id, t.logo_url)}
                      alt={t.name}
                      className="w-4 h-4 object-contain shrink-0"
                    />
                    <span className="truncate max-w-[135px]">{t.name}</span>
                  </td>
                  <td className="py-2 px-2 text-right font-mono font-bold text-emerald-700">
                    {t.xt_total_pg.toFixed(3)}
                  </td>
                  <td className="py-2 px-2 text-right font-mono text-slate-700">
                    {t.xt_pass_pg.toFixed(3)}
                  </td>
                  <td className="py-2 px-2 text-right font-mono text-slate-700">
                    {t.xt_carry_pg.toFixed(3)}
                  </td>
                  <td className="py-2 px-2 text-right font-mono text-slate-700">
                    {t.xt_net_pg.toFixed(3)}
                  </td>
                  <td className="py-2 px-2 text-right font-mono text-rose-700">
                    {t.xt_against_pg.toFixed(3)}
                  </td>
                  <td className="py-2 pr-3 pl-2 text-right font-mono text-slate-600">
                    {t.npxg_pg.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export default XtTeamOverviewPanel;
