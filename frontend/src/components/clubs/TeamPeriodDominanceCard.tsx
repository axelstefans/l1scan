import React from 'react';
import { Split, Loader2 } from 'lucide-react';
import { TeamFlashscoreSummaryResponse } from '../../types/flashscore';

export interface TeamPeriodDominanceCardProps {
  data?: TeamFlashscoreSummaryResponse;
  isLoading?: boolean;
}

export const TeamPeriodDominanceCard: React.FC<TeamPeriodDominanceCardProps> = ({
  data,
  isLoading = false,
}) => {
  const p1T = data?.periods?.['1T'] ?? null;
  const p2T = data?.periods?.['2T'] ?? null;
  const hasData = Boolean(data && data.matches_analyzed > 0 && (p1T || p2T));

  const isFiniteNum = (v: number | null | undefined): v is number =>
    v != null && Number.isFinite(v);

  // Net xG calculations (avg_xg - avg_xg_conceded) with strict NULL preservation
  const xg1T = p1T?.avg_xg ?? null;
  const xga1T = p1T?.avg_xg_conceded ?? null;
  const netXg1T = isFiniteNum(xg1T) && isFiniteNum(xga1T) ? xg1T - xga1T : null;

  const xg2T = p2T?.avg_xg ?? null;
  const xga2T = p2T?.avg_xg_conceded ?? null;
  const netXg2T = isFiniteNum(xg2T) && isFiniteNum(xga2T) ? xg2T - xga2T : null;

  // Comparison metrics: Possession %, Corners, Shots on Target
  const poss1T = p1T?.avg_possession ?? null;
  const poss2T = p2T?.avg_possession ?? null;

  const corners1T = p1T?.avg_corner_kicks ?? null;
  const corners2T = p2T?.avg_corner_kicks ?? null;
  const hasBothCorners = isFiniteNum(corners1T) && isFiniteNum(corners2T);
  const totalCorners = hasBothCorners ? corners1T + corners2T : null;
  const cornerRatio1T =
    hasBothCorners && totalCorners != null && totalCorners > 0
      ? (corners1T / totalCorners) * 100
      : null;

  const shotsOnTarget1T = p1T?.avg_shots_on_target ?? null;
  const shotsOnTarget2T = p2T?.avg_shots_on_target ?? null;
  const hasBothShots = isFiniteNum(shotsOnTarget1T) && isFiniteNum(shotsOnTarget2T);
  const totalShots = hasBothShots ? shotsOnTarget1T + shotsOnTarget2T : null;
  const shotRatio1T =
    hasBothShots && totalShots != null && totalShots > 0
      ? (shotsOnTarget1T / totalShots) * 100
      : null;

  return (
    <div className="flex flex-col justify-between h-full min-h-[425px] bg-white rounded-xl border border-slate-200 p-4 sm:p-5 shadow-xs">
      {/* Header */}
      <div className="flex items-center justify-between pb-2.5 mb-2.5 border-b border-slate-100">
        <div className="flex items-center gap-2">
          <Split className="w-4 h-4 text-slate-700" />
          <h3 className="text-sm sm:text-base font-bold text-slate-900 tracking-tight">
            Balance Táctico (1T vs 2T)
          </h3>
        </div>
        <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
          Diferencial Neto
        </span>
      </div>

      {/* Content */}
      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-16 flex-1 text-slate-400">
          <Loader2 className="w-6 h-6 animate-spin text-slate-400 mb-2" />
          <span className="text-xs text-slate-400 font-medium">Cargando balance táctico...</span>
        </div>
      ) : !hasData ? (
        <div className="flex flex-col items-center justify-center py-16 text-center flex-1 text-slate-400">
          <span className="text-xs text-slate-400 font-medium">Sin registros disponibles para este equipo</span>
        </div>
      ) : (
        <div className="flex-1 flex flex-col justify-between gap-2.5">
          {/* 1. Integrated 2-Column Tabular Block: Net xG 1T vs 2T */}
          <div className="grid grid-cols-2 divide-x divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 overflow-hidden text-center py-2.5">
            {/* xG Neto 1T */}
            <div className="px-2">
              <span className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-0.5">
                xG Neto 1T
              </span>
              <span
                className={`text-2xl font-bold font-mono tracking-tight tabular-nums block ${
                  !isFiniteNum(netXg1T)
                    ? 'text-slate-400'
                    : netXg1T >= 0
                    ? 'text-emerald-600'
                    : 'text-rose-600'
                }`}
              >
                {!isFiniteNum(netXg1T)
                  ? '—'
                  : netXg1T >= 0
                  ? `+${netXg1T.toFixed(2)}`
                  : netXg1T.toFixed(2)}
              </span>
              <span className="block text-[10px] font-mono text-slate-500 mt-1">
                {isFiniteNum(xg1T) ? xg1T.toFixed(2) : '—'} fav · {isFiniteNum(xga1T) ? xga1T.toFixed(2) : '—'} con
              </span>
            </div>

            {/* xG Neto 2T */}
            <div className="px-2">
              <span className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-0.5">
                xG Neto 2T
              </span>
              <span
                className={`text-2xl font-bold font-mono tracking-tight tabular-nums block ${
                  !isFiniteNum(netXg2T)
                    ? 'text-slate-400'
                    : netXg2T >= 0
                    ? 'text-emerald-600'
                    : 'text-rose-600'
                }`}
              >
                {!isFiniteNum(netXg2T)
                  ? '—'
                  : netXg2T >= 0
                  ? `+${netXg2T.toFixed(2)}`
                  : netXg2T.toFixed(2)}
              </span>
              <span className="block text-[10px] font-mono text-slate-500 mt-1">
                {isFiniteNum(xg2T) ? xg2T.toFixed(2) : '—'} fav · {isFiniteNum(xga2T) ? xga2T.toFixed(2) : '—'} con
              </span>
            </div>
          </div>

          {/* 2. Comparison Rows: Evolución de Dominio */}
          <div className="bg-slate-50/50 rounded-lg border border-slate-200/60 p-3 space-y-2.5 flex-1 flex flex-col justify-between">
            <span className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
              Evolución de Dominio
            </span>

            {/* Row A: Posesión % (escala absoluta 0–100% en dos pistas finas: 1T arriba, 2T abajo) */}
            <div>
              <div className="flex items-center justify-between text-xs mb-1">
                <span className="text-xs font-semibold text-slate-600">Posesión de Balón</span>
                <div className="inline-flex items-center gap-1.5 text-xs font-mono text-slate-600">
                  <span>
                    1T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(poss1T) ? `${poss1T.toFixed(1)}%` : '—'}
                    </strong>
                  </span>
                  <span className="text-slate-300">|</span>
                  <span>
                    2T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(poss2T) ? `${poss2T.toFixed(1)}%` : '—'}
                    </strong>
                  </span>
                </div>
              </div>
              {/* Dual Absolute 0-100% Scale Micro-Bars (1T amber, 2T slate) */}
              <div className="space-y-0.5">
                <div className="w-full bg-slate-200/80 rounded-full h-1 overflow-hidden">
                  <div
                    className="bg-amber-500 h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${isFiniteNum(poss1T) ? Math.min(100, Math.max(0, poss1T)) : 0}%`,
                    }}
                  />
                </div>
                <div className="w-full bg-slate-200/80 rounded-full h-1 overflow-hidden">
                  <div
                    className="bg-slate-500 h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${isFiniteNum(poss2T) ? Math.min(100, Math.max(0, poss2T)) : 0}%`,
                    }}
                  />
                </div>
              </div>
            </div>

            {/* Row B: Córners por Mitad (1T vs 2T) */}
            <div className="pt-2 border-t border-slate-200/60">
              <div className="flex items-center justify-between text-xs mb-1">
                <span className="text-xs font-semibold text-slate-600">Córners / Mitad</span>
                <div className="inline-flex items-center gap-1.5 text-xs font-mono text-slate-600">
                  <span>
                    1T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(corners1T) ? corners1T.toFixed(1) : '—'}
                    </strong>
                  </span>
                  <span className="text-slate-300">|</span>
                  <span>
                    2T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(corners2T) ? corners2T.toFixed(1) : '—'}
                    </strong>
                  </span>
                </div>
              </div>
              {/* Visual Balance Bar */}
              <div className="w-full bg-slate-200/80 rounded-full h-1.5 overflow-hidden flex">
                {cornerRatio1T != null && (
                  <>
                    <div
                      className="bg-sky-600 h-full rounded-l-full transition-all duration-300"
                      style={{ width: `${Math.min(100, Math.max(0, cornerRatio1T))}%` }}
                    />
                    <div
                      className="bg-slate-300 h-full rounded-r-full transition-all duration-300"
                      style={{ width: `${Math.min(100, Math.max(0, 100 - cornerRatio1T))}%` }}
                    />
                  </>
                )}
              </div>
            </div>

            {/* Row C: Tiros a Puerta / Mitad */}
            <div className="pt-2 border-t border-slate-200/60">
              <div className="flex items-center justify-between text-xs mb-1">
                <span className="text-xs font-semibold text-slate-600">Tiros a Puerta / Mitad</span>
                <div className="inline-flex items-center gap-1.5 text-xs font-mono text-slate-600">
                  <span>
                    1T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(shotsOnTarget1T) ? shotsOnTarget1T.toFixed(1) : '—'}
                    </strong>
                  </span>
                  <span className="text-slate-300">|</span>
                  <span>
                    2T:{' '}
                    <strong className="text-slate-900 font-bold tabular-nums">
                      {isFiniteNum(shotsOnTarget2T) ? shotsOnTarget2T.toFixed(1) : '—'}
                    </strong>
                  </span>
                </div>
              </div>
              {/* Visual Balance Bar */}
              <div className="w-full bg-slate-200/80 rounded-full h-1.5 overflow-hidden flex">
                {shotRatio1T != null && (
                  <>
                    <div
                      className="bg-indigo-600 h-full rounded-l-full transition-all duration-300"
                      style={{ width: `${Math.min(100, Math.max(0, shotRatio1T))}%` }}
                    />
                    <div
                      className="bg-slate-300 h-full rounded-r-full transition-all duration-300"
                      style={{ width: `${Math.min(100, Math.max(0, 100 - shotRatio1T))}%` }}
                    />
                  </>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default TeamPeriodDominanceCard;
