import React, { useState, useMemo, useEffect } from 'react';
import { X } from 'lucide-react';
import type { PlayerXtZoneCell } from '../../../services/api';

export interface XtModelSurfaceModalProps {
  isOpen: boolean;
  onClose: () => void;
  cells: PlayerXtZoneCell[];
  modelVersion: string;
  shrinkageM?: number | null;
}

const fmtNum = (val: number | null | undefined, decimals: number): string =>
  typeof val === 'number' && Number.isFinite(val) ? val.toFixed(decimals) : '—';

export const XtModelSurfaceModal: React.FC<XtModelSurfaceModalProps> = ({
  isOpen,
  onClose,
  cells,
  modelVersion,
  shrinkageM,
}) => {
  const [hoveredCell, setHoveredCell] = useState<PlayerXtZoneCell | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  const { minGridXt, maxGridXt } = useMemo(() => {
    if (cells.length === 0) return { minGridXt: 0, maxGridXt: 0.25 };
    const vals = cells.map((c) => c.grid_xt_value);
    return {
      minGridXt: Math.min(...vals),
      maxGridXt: Math.max(...vals, 0.05),
    };
  }, [cells]);

  if (!isOpen) return null;

  const scaleMid = minGridXt + (maxGridXt - minGridXt) * 0.25;

  const getCellStyle = (cell: PlayerXtZoneCell): { fill: string; isDark: boolean } => {
    const span = Math.max(maxGridXt - minGridXt, 0.001);
    const ratio = Math.min(1, Math.max(0, (cell.grid_xt_value - minGridXt) / span));
    const norm = Math.sqrt(ratio);
    const alpha = 0.02 + norm * 0.88;
    return {
      fill: `rgba(15, 23, 42, ${alpha.toFixed(3)})`,
      isDark: alpha >= 0.48,
    };
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/45 backdrop-blur-[1px] flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="xt-model-modal-title"
    >
      <div
        className="bg-white rounded-2xl border border-slate-200 shadow-xl w-full max-w-2xl p-5 space-y-3.5"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 pb-2.5 border-b border-slate-100">
          <div>
            <div className="flex items-center gap-2">
              <h3 id="xt-model-modal-title" className="text-sm sm:text-base font-bold text-slate-900">
                Superficie base del modelo Expected Threat (12×8)
              </h3>
              <span className="font-mono text-[10.5px] text-slate-400">{modelVersion}</span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5 leading-relaxed">
              Valor esperado de amenaza por zona (común para todos los jugadores de la Liga 1
              {typeof shrinkageM === 'number' && Number.isFinite(shrinkageM)
                ? `, suavizado m=${Number.isInteger(shrinkageM) ? shrinkageM : shrinkageM.toFixed(1)}`
                : ''}
              ). Cada acción en juego abierto suma{' '}
              <span className="font-mono text-slate-700">ΔxT+ = máx(0, xT_destino − xT_origen)</span>, excluyendo córners.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar modal"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Pitch Surface + Vertical Color Scale */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400 px-0.5">
            <span>Ataque →</span>
            <span>Etiquetas dentro del área grande · resto en hover</span>
          </div>

          <div className="flex items-stretch gap-3">
            <div className="flex-1 min-w-0">
              <svg
                viewBox="-2.6 -1.4 110.2 70.8"
                className="w-full h-auto block overflow-visible select-none"
              >
                <rect x="0" y="0" width="105" height="68" fill="#f5f7f4" />

                {/* 96 Surface Cells */}
                {cells.map((cell) => {
                  const xSvg = (cell.x_min / 100) * 105;
                  const ySvg = ((100 - cell.y_max) / 100) * 68;
                  const wSvg = ((cell.x_max - cell.x_min) / 100) * 105;
                  const hSvg = ((cell.y_max - cell.y_min) / 100) * 68;
                  const { fill } = getCellStyle(cell);
                  const isHovered =
                    hoveredCell?.col_idx === cell.col_idx && hoveredCell?.row_idx === cell.row_idx;

                  const totalActionsStr =
                    cell.total_actions !== undefined && cell.total_actions !== null
                      ? cell.total_actions.toLocaleString('es-PE')
                      : '—';
                  const shotsCountStr =
                    cell.shots_count !== undefined && cell.shots_count !== null
                      ? cell.shots_count.toLocaleString('es-PE')
                      : '—';

                  return (
                    <rect
                      key={`modal-xt-cell-${cell.col_idx}-${cell.row_idx}`}
                      x={xSvg}
                      y={ySvg}
                      width={wSvg}
                      height={hSvg}
                      fill={fill}
                      stroke={isHovered ? '#0f172a' : 'rgba(54, 56, 53, 0.10)'}
                      strokeWidth={isHovered ? 0.52 : 0.12}
                      className="cursor-pointer"
                      onMouseEnter={() => setHoveredCell(cell)}
                      onMouseLeave={() => setHoveredCell(null)}
                    >
                      <title>
                        {`Celda (${cell.col_idx},${cell.row_idx}) · Valor base xT: ${fmtNum(
                          cell.grid_xt_value,
                          4
                        )} · Acciones: ${totalActionsStr} · Remates: ${shotsCountStr}`}
                      </title>
                    </rect>
                  );
                })}

                {/* FIFA Pitch Markings ON TOP of Grid Cells */}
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

                {/* Clean Penalty-Box-Only Labels (omits col 9 under the penalty arc; centers 6-yard cells inside [99.5..105]) */}
                <g pointerEvents="none">
                  {cells
                    .filter((c) => c.col_idx >= 10 && c.row_idx >= 2 && c.row_idx <= 5)
                    .map((cell) => {
                      const xSvg = (cell.x_min / 100) * 105;
                      const ySvg = ((100 - cell.y_max) / 100) * 68;
                      const wSvg = ((cell.x_max - cell.x_min) / 100) * 105;
                      const hSvg = ((cell.y_max - cell.y_min) / 100) * 68;
                      const { isDark } = getCellStyle(cell);
                      const isSixYardCenter =
                        cell.col_idx === 11 && (cell.row_idx === 3 || cell.row_idx === 4);
                      const textX = isSixYardCenter ? 102.25 : xSvg + wSvg / 2;

                      return (
                        <text
                          key={`modal-xt-lbl-${cell.col_idx}-${cell.row_idx}`}
                          x={textX}
                          y={ySvg + hSvg / 2 + 0.65}
                          textAnchor="middle"
                          fontSize="1.85"
                          fontWeight="700"
                          fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                          fill={isDark ? '#ffffff' : '#0f172a'}
                        >
                          {fmtNum(cell.grid_xt_value, 3)}
                        </text>
                      );
                    })}
                </g>
              </svg>
            </div>

            {/* Vertical Color Scale Bar */}
            <div className="flex flex-col items-center justify-between py-2 shrink-0 w-12 select-none">
              <span className="text-[9px] font-semibold leading-tight text-center text-slate-400">
                xT
                <br />
                base
              </span>
              <div className="flex items-stretch gap-1.5 flex-1 my-1.5">
                <div
                  className="w-2.5 rounded-full border border-slate-200/90"
                  style={{
                    background:
                      'linear-gradient(to top, rgba(15,23,42,0.02) 0%, rgba(15,23,42,0.46) 50%, rgba(15,23,42,0.90) 100%)',
                  }}
                />
                <div className="flex flex-col justify-between text-[9px] font-mono text-slate-500 leading-none py-0.5">
                  <span>{maxGridXt.toFixed(3)}</span>
                  <span>{scaleMid.toFixed(3)}</span>
                  <span>{minGridXt.toFixed(3)}</span>
                </div>
              </div>
              <span className="text-[8.5px] text-slate-400 whitespace-nowrap">escala √</span>
            </div>
          </div>
        </div>

        {/* Hover Cell Readout */}
        <div className="pt-1 text-[11px] text-slate-500 min-h-[20px]">
          {hoveredCell ? (
            <span className="font-mono text-slate-800 text-[10.5px]">
              Celda ({hoveredCell.col_idx},{hoveredCell.row_idx}) · Valor base xT:{' '}
              <strong>{fmtNum(hoveredCell.grid_xt_value, 4)}</strong> · Acciones:{' '}
              <strong>
                {hoveredCell.total_actions !== undefined && hoveredCell.total_actions !== null
                  ? hoveredCell.total_actions.toLocaleString('es-PE')
                  : '—'}
              </strong>{' '}
              · Remates:{' '}
              <strong>
                {hoveredCell.shots_count !== undefined && hoveredCell.shots_count !== null
                  ? hoveredCell.shots_count.toLocaleString('es-PE')
                  : '—'}
              </strong>
            </span>
          ) : (
            <span className="text-slate-400">
              Pasa el cursor sobre cualquier celda para consultar su probabilidad base de amenaza
            </span>
          )}
        </div>
      </div>
    </div>
  );
};

export default XtModelSurfaceModal;
