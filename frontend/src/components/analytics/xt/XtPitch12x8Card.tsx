import React, { useState, useMemo, useRef } from 'react';
import { Download, Loader2, Sparkles, UserCheck } from 'lucide-react';
import { toPng } from 'html-to-image';
import type { PlayerXtZoneCell, PlayerXtZonesResponse, PlayerRankingEntry } from '../../../services/api';

export interface XtPitch12x8CardProps {
  playerEntry: PlayerRankingEntry | null;
  zonesData: PlayerXtZonesResponse | null;
  isLoading: boolean;
}

type PitchMode = 'player' | 'surface';

export const XtPitch12x8Card: React.FC<XtPitch12x8CardProps> = ({
  playerEntry,
  zonesData,
  isLoading,
}) => {
  const cardRef = useRef<HTMLDivElement>(null);
  const [pitchMode, setPitchMode] = useState<PitchMode>('player');
  const [hoveredCell, setHoveredCell] = useState<PlayerXtZoneCell | null>(null);
  const [isExporting, setIsExporting] = useState(false);

  const cells = zonesData?.cells ?? [];

  const maxPlayerXt = useMemo(() => {
    if (cells.length === 0) return 0.1;
    return Math.max(...cells.map((c) => c.xt_total_pos), 0.01);
  }, [cells]);

  const maxGridXt = useMemo(() => {
    if (cells.length === 0) return 0.25;
    return Math.max(...cells.map((c) => c.grid_xt_value), 0.05);
  }, [cells]);

  const getCellFill = (cell: PlayerXtZoneCell): string => {
    if (pitchMode === 'surface') {
      const ratio = Math.min(1, Math.max(0, cell.grid_xt_value / maxGridXt));
      const alpha = 0.08 + Math.pow(ratio, 0.75) * 0.84;
      return `rgba(15, 23, 42, ${alpha.toFixed(3)})`;
    }
    if (cell.xt_total_pos <= 0) {
      return 'rgba(241, 245, 249, 0.35)';
    }
    const ratio = Math.min(1, Math.max(0, cell.xt_total_pos / maxPlayerXt));
    const alpha = 0.14 + Math.pow(ratio, 0.8) * 0.82;
    return `rgba(16, 185, 129, ${alpha.toFixed(3)})`;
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
      link.download = `xT_12x8_${cleanName}_${pitchMode}.png`;
      link.href = dataUrl;
      link.click();
    } catch (err) {
      console.error('Failed to export xT pitch PNG:', err);
    } finally {
      setIsExporting(false);
    }
  };

  const passSharePct = useMemo(() => {
    if (!zonesData || zonesData.xt_total_pos <= 0) return 50;
    return Math.round((zonesData.xt_pass_pos / zonesData.xt_total_pos) * 100);
  }, [zonesData]);
  const carrySharePct = 100 - passSharePct;

  return (
    <div
      ref={cardRef}
      className="bg-white rounded-xl border border-slate-200/90 shadow-xs p-4 sm:p-5 flex flex-col gap-3.5"
    >
      {/* Header & Mode Switcher */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pb-3 border-b border-slate-100">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="text-sm sm:text-base font-bold text-slate-900">
              {playerEntry ? playerEntry.name : 'Mapa Zonal Expected Threat (12×8)'}
            </h3>
            {playerEntry?.role_group && (
              <span className="px-2 py-0.5 text-[10.5px] font-semibold rounded-md bg-slate-100 text-slate-700 border border-slate-200">
                {playerEntry.role_group}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 mt-0.5">
            {playerEntry
              ? `${playerEntry.team_name} • ${zonesData?.minutes_played ?? playerEntry.minutes_played ?? 0} min jugados • Origen de amenaza en juego abierto`
              : 'Selecciona un jugador del ranking para inspeccionar su huella espacial de xT'}
          </p>
        </div>

        <div className="export-ignore flex items-center gap-1.5 self-start sm:self-auto">
          <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-[11px]">
            <button
              type="button"
              onClick={() => setPitchMode('player')}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md font-semibold transition-all ${
                pitchMode === 'player'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <UserCheck className="w-3 h-3 text-emerald-600" />
              <span>Amenaza del Jugador (ΔxT+)</span>
            </button>
            <button
              type="button"
              onClick={() => setPitchMode('surface')}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md font-semibold transition-all ${
                pitchMode === 'surface'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Sparkles className="w-3 h-3 text-slate-700" />
              <span>Superficie Modelo (v1.0-xt)</span>
            </button>
          </div>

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

      {/* KPI Strip */}
      {zonesData && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2">
            <div className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-400">
              xT Total / 90
            </div>
            <div className="text-base font-mono font-bold text-emerald-600 mt-0.5">
              {zonesData.xt_total_pos_p90.toFixed(3)}
            </div>
            <div className="text-[10.5px] text-slate-500">
              Total: {zonesData.xt_total_pos.toFixed(2)} xT
            </div>
          </div>

          <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2">
            <div className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-400">
              Pase vs Conducción / 90
            </div>
            <div className="text-xs font-mono font-bold text-slate-800 mt-0.5 flex items-center justify-between">
              <span>P: {zonesData.xt_pass_pos_p90.toFixed(3)}</span>
              <span>C: {zonesData.xt_carry_pos_p90.toFixed(3)}</span>
            </div>
            <div className="w-full h-1.5 bg-amber-200 rounded-full overflow-hidden mt-1 flex">
              <div
                className="bg-emerald-500 h-full"
                style={{ width: `${passSharePct}%` }}
                title={`Pases: ${passSharePct}%`}
              />
              <div
                className="bg-teal-600 h-full"
                style={{ width: `${carrySharePct}%` }}
                title={`Conducciones: ${carrySharePct}%`}
              />
            </div>
          </div>

          <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2">
            <div className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-400">
              xT Neto / 90
            </div>
            <div className="text-base font-mono font-bold text-slate-900 mt-0.5">
              {zonesData.xt_total_net_p90 >= 0 ? '+' : ''}
              {zonesData.xt_total_net_p90.toFixed(3)}
            </div>
            <div className="text-[10.5px] text-slate-500">
              Neto temp.: {zonesData.xt_total_net.toFixed(2)}
            </div>
          </div>

          <div className="bg-slate-50/90 border border-slate-200/80 rounded-lg px-3 py-2">
            <div className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-400">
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

      {/* 12x8 Pitch SVG */}
      <div className="relative w-full">
        {isLoading ? (
          <div className="aspect-[105/68] w-full bg-slate-50 rounded-xl border border-dashed border-slate-200 flex flex-col items-center justify-center">
            <Loader2 className="w-7 h-7 text-slate-400 animate-spin mb-2" />
            <span className="text-xs text-slate-500 font-medium">Cargando malla xT (12×8)...</span>
          </div>
        ) : (
          <div className="relative w-full aspect-[105/68] bg-[#f8faf7] rounded-xl border border-slate-200 overflow-hidden">
            <svg viewBox="0 0 105 68" className="w-full h-full block">
              <rect x="0" y="0" width="105" height="68" fill="#f8faf7" />

              {/* 96 Grid Cells (X: 0->100 left-to-right; Y: 100 is left flank [top], 0 is right flank [bottom]) */}
              {cells.map((cell) => {
                const xSvg = (cell.x_min / 100) * 105;
                const ySvg = ((100 - cell.y_max) / 100) * 68;
                const wSvg = ((cell.x_max - cell.x_min) / 100) * 105;
                const hSvg = ((cell.y_max - cell.y_min) / 100) * 68;
                const isHovered =
                  hoveredCell?.col_idx === cell.col_idx && hoveredCell?.row_idx === cell.row_idx;
                const valToShow =
                  pitchMode === 'surface' ? cell.grid_xt_value : cell.xt_total_pos;
                const showLabel =
                  pitchMode === 'surface'
                    ? cell.col_idx >= 8 || cell.grid_xt_value >= 0.025
                    : cell.xt_total_pos >= maxPlayerXt * 0.18 && cell.xt_total_pos > 0.01;
                const highContrast =
                  pitchMode === 'surface'
                    ? cell.grid_xt_value >= maxGridXt * 0.45
                    : cell.xt_total_pos >= maxPlayerXt * 0.55;

                return (
                  <g
                    key={`xt-cell-${cell.col_idx}-${cell.row_idx}`}
                    onMouseEnter={() => setHoveredCell(cell)}
                    onMouseLeave={() => setHoveredCell(null)}
                    className="cursor-pointer"
                  >
                    <rect
                      x={xSvg}
                      y={ySvg}
                      width={wSvg}
                      height={hSvg}
                      fill={getCellFill(cell)}
                      stroke={isHovered ? '#0f172a' : '#cbd5e1'}
                      strokeWidth={isHovered ? 0.45 : 0.14}
                    />
                    {showLabel && (
                      <text
                        x={xSvg + wSvg / 2}
                        y={ySvg + hSvg / 2 + 0.8}
                        textAnchor="middle"
                        fontSize="2.15"
                        fontWeight="700"
                        fill={highContrast ? '#ffffff' : '#0f172a'}
                        pointerEvents="none"
                      >
                        {valToShow.toFixed(pitchMode === 'surface' ? 3 : 2)}
                      </text>
                    )}
                  </g>
                );
              })}

              {/* Standard FIFA Pitch Markings (105x68) */}
              <g stroke="#475569" strokeWidth="0.32" fill="none" pointerEvents="none">
                <rect x="0.2" y="0.2" width="104.6" height="67.6" />
                <line x1="52.5" y1="0" x2="52.5" y2="68" />
                <circle cx="52.5" cy="34" r="9.15" />
                <circle cx="52.5" cy="34" r="0.45" fill="#475569" />
                {/* Left Penalty Area */}
                <rect x="0.2" y="13.84" width="16.5" height="40.32" />
                <rect x="0.2" y="24.84" width="5.5" height="18.32" />
                <circle cx="11" cy="34" r="0.4" fill="#475569" />
                {/* Right Penalty Area (Attacking Target) */}
                <rect x="88.3" y="13.84" width="16.5" height="40.32" />
                <rect x="99.3" y="24.84" width="5.5" height="18.32" />
                <circle cx="94" cy="34" r="0.4" fill="#475569" />
              </g>
            </svg>
          </div>
        )}

        {/* Footer Legend / Active Cell Inspector */}
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600 bg-slate-50 px-3 py-2 rounded-lg border border-slate-200/70">
          <span className="font-semibold text-slate-700">
            Dirección de ataque: Izquierda (X=0) → Derecha (X=100) · Banda Izq. arriba (Y=100)
          </span>
          {hoveredCell ? (
            <span className="font-mono text-slate-900 font-semibold">
              Celda ({hoveredCell.col_idx},{hoveredCell.row_idx}) • ΔxT+: {hoveredCell.xt_total_pos.toFixed(3)}{' '}
              (P: {hoveredCell.xt_pass_pos.toFixed(3)} | C: {hoveredCell.xt_carry_pos.toFixed(3)}) • Neto:{' '}
              {hoveredCell.xt_total_net.toFixed(3)} • Acciones: {hoveredCell.actions_count} • Base xT:{' '}
              {hoveredCell.grid_xt_value.toFixed(3)}
            </span>
          ) : (
            <span className="text-slate-400">
              Pasa el cursor sobre cualquier celda para ver el desglose micro-espacial
            </span>
          )}
        </div>
      </div>
    </div>
  );
};

export default XtPitch12x8Card;
