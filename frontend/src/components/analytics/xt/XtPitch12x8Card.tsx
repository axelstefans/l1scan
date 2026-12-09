import React, { useState, useMemo, useRef } from 'react';
import { Download, Info, Loader2 } from 'lucide-react';
import { toPng } from 'html-to-image';
import type { PlayerXtZoneCell, PlayerXtZonesResponse, PlayerRankingEntry } from '../../../services/api';
import { getShortClubName } from './xtHelpers';
import XtModelSurfaceModal from './XtModelSurfaceModal';

export interface XtPitch12x8CardProps {
  playerEntry: PlayerRankingEntry | null;
  zonesData: PlayerXtZonesResponse | null;
  isLoading: boolean;
}

const FIXED_CELL_XT_P90_MAX = 0.04;
const CELL_LABEL_MIN_P90 = 0.006;
const SCALE_MID_P90 = FIXED_CELL_XT_P90_MAX * 0.25;

const getCellXtP90 = (cell: PlayerXtZoneCell): number | null =>
  typeof cell.xt_total_pos_p90 === 'number' && Number.isFinite(cell.xt_total_pos_p90)
    ? cell.xt_total_pos_p90
    : null;

const fmtNum = (val: number | null | undefined, decimals: number): string =>
  typeof val === 'number' && Number.isFinite(val) ? val.toFixed(decimals) : '—';

const fmtSignedNum = (val: number | null | undefined, decimals: number): string => {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '—';
  return `${val >= 0 ? '+' : ''}${val.toFixed(decimals)}`;
};

export const XtPitch12x8Card: React.FC<XtPitch12x8CardProps> = ({
  playerEntry,
  zonesData,
  isLoading,
}) => {
  const cardRef = useRef<HTMLDivElement>(null);
  const [hoveredCell, setHoveredCell] = useState<PlayerXtZoneCell | null>(null);
  const [isExporting, setIsExporting] = useState(false);
  const [isModelModalOpen, setIsModelModalOpen] = useState(false);

  const cells = zonesData?.cells ?? [];

  /**
   * Non-linear square-root color scale on a fixed comparable xT/90 cap across players.
   */
  const getCellStyle = (cell: PlayerXtZoneCell): { fill: string; isDark: boolean } => {
    const val = getCellXtP90(cell);
    if (val === null || val <= 0) {
      return { fill: 'rgba(245, 247, 244, 0.0)', isDark: false };
    }
    const ratio = Math.min(1, Math.max(0, val / FIXED_CELL_XT_P90_MAX));
    const norm = Math.sqrt(ratio);
    const alpha = 0.12 + norm * 0.82;
    return {
      fill: `rgba(5, 150, 105, ${alpha.toFixed(3)})`,
      isDark: alpha >= 0.54,
    };
  };

  const handleExportPng = async () => {
    if (!cardRef.current || isExporting) return;
    setIsExporting(true);
    try {
      const dataUrl = await toPng(cardRef.current, {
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
      const cleanName = (playerEntry?.name || 'Jugador').replace(/\s+/g, '_');
      link.download = `xT_12x8_${cleanName}.png`;
      link.href = dataUrl;
      link.click();
    } catch (err) {
      console.error('Failed to export xT pitch PNG:', err);
    } finally {
      setIsExporting(false);
    }
  };

  const passSharePct = useMemo<number | null>(() => {
    if (
      !zonesData ||
      !Number.isFinite(zonesData.xt_total_pos) ||
      !Number.isFinite(zonesData.xt_pass_pos) ||
      zonesData.xt_total_pos <= 0
    ) {
      return null;
    }
    return Math.round((zonesData.xt_pass_pos / zonesData.xt_total_pos) * 100);
  }, [zonesData]);
  const carrySharePct = passSharePct !== null ? 100 - passSharePct : null;

  const shortClub = playerEntry ? getShortClubName(undefined, playerEntry.team_name) : '';
  const modelVersion = zonesData?.model_version || 'v1.0-xt';
  const displayedMinutes = zonesData?.minutes_played ?? playerEntry?.minutes_played ?? null;
  const hoveredP90 = hoveredCell ? getCellXtP90(hoveredCell) : null;

  return (
    <>
      <div
        ref={cardRef}
        className="bg-white rounded-xl border border-slate-200/90 shadow-xs p-4 sm:p-5 flex flex-col gap-3.5"
      >
        {/* Header (Always Player Mode + Discreet Model Modal Trigger) */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pb-3 border-b border-slate-100">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="text-sm sm:text-base font-bold text-slate-900">
                {playerEntry ? playerEntry.name : 'Mapa Zonal Expected Threat (12×8)'}
              </h3>
              {playerEntry?.role_group && (
                <span className="text-xs font-medium text-slate-400">
                  · {playerEntry.role_group}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              {playerEntry
                ? `${shortClub} · ${displayedMinutes !== null ? `${displayedMinutes} min` : '—'} · Celdas: xT / 90 en juego abierto`
                : 'Selecciona un jugador del ranking para inspeccionar su xT / 90 por zona'}
            </p>
          </div>

          <div className="export-ignore flex items-center gap-1.5 self-start sm:self-auto">
            <button
              type="button"
              onClick={() => setIsModelModalOpen(true)}
              disabled={cells.length === 0}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11.5px] font-medium text-slate-600 hover:text-slate-900 hover:bg-slate-100 border border-slate-200/90 transition disabled:opacity-40"
              title={`Ver superficie base del modelo Markoviano 12×8 (${modelVersion})`}
            >
              <Info className="w-3.5 h-3.5 text-slate-400" />
              <span>Cómo se calcula</span>
            </button>

            <button
              type="button"
              onClick={handleExportPng}
              disabled={isExporting || isLoading}
              title="Descargar PNG"
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 border border-slate-200 transition disabled:opacity-50"
            >
              {isExporting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>

        {/* 4 Clean KPI Cards (Pase vs Cond. split across 2 compact lines to never overflow at 1366px) */}
        {zonesData && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2 min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                xT Total / 90
              </div>
              <div className="text-base font-mono font-bold text-emerald-600 mt-0.5">
                {fmtNum(zonesData.xt_total_pos_p90, 3)}
              </div>
              <div className="text-[10.5px] text-slate-500">
                Acum.: {fmtNum(zonesData.xt_total_pos, 2)} xT
              </div>
            </div>

            <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2 min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Pase vs Cond. / 90
              </div>
              <div className="mt-0.5 space-y-0.5 font-mono text-[10.5px] leading-tight font-semibold text-slate-800">
                <div>Pase {fmtNum(zonesData.xt_pass_pos_p90, 3)}</div>
                <div className="text-slate-600">Cond. {fmtNum(zonesData.xt_carry_pos_p90, 3)}</div>
              </div>
              <div className="w-full h-1.5 bg-slate-200 rounded-full overflow-hidden mt-1 flex">
                {passSharePct !== null && carrySharePct !== null && (
                  <>
                    <div
                      className="bg-emerald-500 h-full"
                      style={{ width: `${passSharePct}%` }}
                      title={`Pases: ${passSharePct}%`}
                    />
                    <div
                      className="bg-teal-700 h-full"
                      style={{ width: `${carrySharePct}%` }}
                      title={`Conducciones: ${carrySharePct}%`}
                    />
                  </>
                )}
              </div>
            </div>

            <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2 min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                xT Neto / 90
              </div>
              <div className="text-base font-mono font-bold text-slate-900 mt-0.5">
                {fmtSignedNum(zonesData.xt_total_net_p90, 3)}
              </div>
              <div className="text-[10.5px] text-slate-500">
                Neto acum.: {fmtNum(zonesData.xt_total_net, 2)}
              </div>
            </div>

            <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2 min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Acciones Progresivas
              </div>
              <div className="text-base font-mono font-bold text-slate-900 mt-0.5">
                {zonesData.prog_xt_passes + zonesData.prog_xt_carries}
              </div>
              <div className="text-[10.5px] text-slate-500">
                {zonesData.prog_xt_passes} pases · {zonesData.prog_xt_carries} cond.
              </div>
            </div>
          </div>
        )}

        {/* 12x8 Pitch SVG (Scouting Aesthetic) + Vertical Color Scale Bar */}
        <div className="relative w-full space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400 px-0.5">
            <span>Ataque →</span>
            <span>Valores por celda: xT / 90 (zona de origen)</span>
          </div>

          {isLoading ? (
            <div className="aspect-[105/68] w-full bg-slate-50 rounded-lg border border-dashed border-slate-200 flex flex-col items-center justify-center">
              <Loader2 className="w-7 h-7 text-slate-400 animate-spin mb-2" />
              <span className="text-xs text-slate-500 font-medium">Cargando malla xT (12×8)...</span>
            </div>
          ) : (
            <div className="flex items-stretch gap-3">
              {/* Clean Borderless Scouting Pitch SVG */}
              <div className="flex-1 min-w-0">
                <svg
                  viewBox="-2.6 -1.4 110.2 70.8"
                  className="w-full h-auto block overflow-visible select-none"
                >
                  <rect x="0" y="0" width="105" height="68" fill="#f5f7f4" />

                  {/* Layer 1: 96 Grid Cell Fills */}
                  {cells.map((cell) => {
                    const xSvg = (cell.x_min / 100) * 105;
                    const ySvg = ((100 - cell.y_max) / 100) * 68;
                    const wSvg = ((cell.x_max - cell.x_min) / 100) * 105;
                    const hSvg = ((cell.y_max - cell.y_min) / 100) * 68;
                    const { fill } = getCellStyle(cell);
                    const cellP90 = getCellXtP90(cell);
                    const isHovered =
                      hoveredCell?.col_idx === cell.col_idx && hoveredCell?.row_idx === cell.row_idx;

                    return (
                      <rect
                        key={`xt-cell-rect-${cell.col_idx}-${cell.row_idx}`}
                        x={xSvg}
                        y={ySvg}
                        width={wSvg}
                        height={hSvg}
                        fill={fill}
                        stroke={isHovered ? '#0f172a' : 'rgba(54, 56, 53, 0.12)'}
                        strokeWidth={isHovered ? 0.52 : 0.12}
                        className="cursor-pointer"
                        onMouseEnter={() => setHoveredCell(cell)}
                        onMouseLeave={() => setHoveredCell(null)}
                      >
                        <title>
                          {`Celda (${cell.col_idx},${cell.row_idx}) · xT/90 (zona de origen): ${
                            cellP90 !== null ? cellP90.toFixed(3) : '—'
                          } · Acum.: ${fmtNum(cell.xt_total_pos, 3)} · Acc.: ${cell.actions_count}`}
                        </title>
                      </rect>
                    );
                  })}

                  {/* Layer 2: Crisp FIFA Pitch Markings Drawn ON TOP of Grid Cells */}
                  <g stroke="#363835" strokeWidth="0.28" fill="none" pointerEvents="none">
                    <rect x="0" y="0" width="105" height="68" />
                    <rect x="-1.8" y="30.34" width="1.8" height="7.32" />
                    <rect x="105" y="30.34" width="1.8" height="7.32" />
                    <line x1="52.5" y1="0" x2="52.5" y2="68" />
                    <circle cx="52.5" cy="34" r="9.15" />
                    <circle cx="52.5" cy="34" r="0.42" fill="#363835" />
                    <rect x="0" y="13.84" width="16.5" height="40.32" />
                    <rect x="0" y="24.84" width="5.5" height="18.32" />
                    <circle cx="11" cy="34" r="0.4" fill="#363835" />
                    <path d="M 16.5 26.69 A 9.15 9.15 0 0 1 16.5 41.31" />
                    <rect x="88.5" y="13.84" width="16.5" height="40.32" />
                    <rect x="99.5" y="24.84" width="5.5" height="18.32" />
                    <circle cx="94" cy="34" r="0.4" fill="#363835" />
                    <path d="M 88.5 26.69 A 9.15 9.15 0 0 0 88.5 41.31" />
                    <path d="M 0 2 A 2 2 0 0 0 2 0" />
                    <path d="M 103 0 A 2 2 0 0 0 105 2" />
                    <path d="M 105 66 A 2 2 0 0 0 103 68" />
                    <path d="M 2 68 A 2 2 0 0 0 0 66" />
                  </g>

                  {/* Layer 3: Salient Player xT/90 Cell Labels */}
                  <g pointerEvents="none">
                    {cells.map((cell) => {
                      const cellP90 = getCellXtP90(cell);
                      const showLabel = cellP90 !== null && cellP90 >= CELL_LABEL_MIN_P90;
                      if (!showLabel) return null;

                      const xSvg = (cell.x_min / 100) * 105;
                      const ySvg = ((100 - cell.y_max) / 100) * 68;
                      const wSvg = ((cell.x_max - cell.x_min) / 100) * 105;
                      const hSvg = ((cell.y_max - cell.y_min) / 100) * 68;
                      const { isDark } = getCellStyle(cell);

                      return (
                        <text
                          key={`xt-cell-lbl-${cell.col_idx}-${cell.row_idx}`}
                          x={xSvg + wSvg / 2}
                          y={ySvg + hSvg / 2 + 0.65}
                          textAnchor="middle"
                          fontSize="1.85"
                          fontWeight="700"
                          fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                          fill={isDark ? '#ffffff' : '#0f172a'}
                        >
                          {cellP90.toFixed(3)}
                        </text>
                      );
                    })}
                  </g>
                </svg>
              </div>

              {/* Discreet Vertical Graduated Color Scale Bar (Fixed xT/90) */}
              <div className="flex flex-col items-center justify-between py-1.5 shrink-0 w-12 select-none">
                <span className="text-[9px] font-semibold leading-tight text-center text-slate-400">
                  xT
                  <br />
                  / 90
                </span>
                <div className="flex items-stretch gap-1.5 flex-1 my-1.5">
                  <div
                    className="w-2.5 rounded-full border border-slate-200/90"
                    style={{
                      background:
                        'linear-gradient(to top, rgba(245,247,244,0.8) 0%, rgba(5,150,105,0.53) 50%, rgba(5,150,105,0.94) 100%)',
                    }}
                  />
                  <div className="flex flex-col justify-between text-[9px] font-mono text-slate-500 leading-none py-0.5">
                    <span>{FIXED_CELL_XT_P90_MAX.toFixed(3)}+</span>
                    <span>{SCALE_MID_P90.toFixed(3)}</span>
                    <span>0.000</span>
                  </div>
                </div>
                <span className="text-[8.5px] text-slate-400 whitespace-nowrap">escala √</span>
              </div>
            </div>
          )}

          {/* Clean Micro-Spatial Cell Inspector */}
          <div className="pt-1 text-[11px] text-slate-500 min-h-[22px] flex items-center justify-between gap-2">
            {hoveredCell ? (
              <span className="font-mono text-slate-800 text-[10.5px]">
                Celda ({hoveredCell.col_idx},{hoveredCell.row_idx}) · xT/90 (zona de origen):{' '}
                <strong>{hoveredP90 !== null ? hoveredP90.toFixed(3) : '—'}</strong> · Acum.:{' '}
                {fmtNum(hoveredCell.xt_total_pos, 3)} (Pase {fmtNum(hoveredCell.xt_pass_pos, 3)} · Cond.{' '}
                {fmtNum(hoveredCell.xt_carry_pos, 3)}) · Acc.: {hoveredCell.actions_count} · Base:{' '}
                {fmtNum(hoveredCell.grid_xt_value, 3)}
              </span>
            ) : (
              <span className="text-slate-400">
                Pasa el cursor sobre cualquier celda para inspeccionar su xT/90 micro-espacial
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Compact Centered Model Surface Modal */}
      <XtModelSurfaceModal
        isOpen={isModelModalOpen}
        onClose={() => setIsModelModalOpen(false)}
        cells={cells}
        modelVersion={modelVersion}
        shrinkageM={zonesData?.shrinkage_m}
      />
    </>
  );
};

export default XtPitch12x8Card;
