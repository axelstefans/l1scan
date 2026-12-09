import React from 'react';
import { Flag, Loader2 } from 'lucide-react';
import { TeamMetricEntry, VenueFilter, ContextFilter } from '../../services/api';
import { TeamFlashscoreSummaryResponse } from '../../types/flashscore';
import { useTeamPeriodMetrics } from '../../hooks/useTeam';

export interface TeamSetPiecesCardProps {
  activeTeam: TeamMetricEntry;
  tournament?: 'all' | 'Apertura' | 'Clausura';
  venue?: VenueFilter;
  mode?: 'for' | 'against';
  contextFilter?: ContextFilter;
  flashscoreSummary?: TeamFlashscoreSummaryResponse;
  aggregationMode?: 'cumulative' | 'match';
}

export const TeamSetPiecesCard: React.FC<TeamSetPiecesCardProps> = ({
  activeTeam,
  tournament = 'all',
  venue = 'all',
  mode = 'for',
  contextFilter = 'all',
  flashscoreSummary,
  aggregationMode = 'cumulative',
}) => {
  const isAgainst = mode === 'against';
  const { data, isLoading, isError } = useTeamPeriodMetrics(
    activeTeam?.team_id,
    tournament,
    venue,
    mode,
    true,
    contextFilter
  );

  const allPeriod = data?.periods?.['ALL'];
  const setPieces = data?.set_pieces;
  const cornerStats = data?.corner_stats;

  const isFiniteNum = (v: number | null | undefined): v is number =>
    v != null && Number.isFinite(v);

  // 1. Córners A Favor / Concedidos / Total partido (strict NULL preservation)
  const cornersFor = cornerStats?.corners_for_avg ?? allPeriod?.avg_corner_kicks ?? null;
  const cornersAgainst = cornerStats?.corners_against_avg ?? allPeriod?.avg_corners_against ?? null;
  const cornersTotal =
    cornerStats?.corners_total_avg ??
    (isFiniteNum(cornersFor) && isFiniteNum(cornersAgainst)
      ? cornersFor + cornersAgainst
      : null);

  // 2. Líneas Over / Concesión / Totales (using each line's own denominator)
  const totalMatches = data?.matches_count ?? 0;
  const over85Total = cornerStats?.over_8_5_corners?.total ?? totalMatches;
  const over85Count = cornerStats?.over_8_5_corners?.count ?? null;
  const over85Pct =
    over85Total > 0 && over85Count != null ? Math.round((over85Count / over85Total) * 100) : null;

  const concededOver45Total = cornerStats?.corners_conceded_over_4_5?.total ?? totalMatches;
  const concededOver45Count =
    cornerStats?.corners_conceded_over_4_5?.count ??
    cornerStats?.corners_conceded_over_4_5_count ??
    data?.corners_conceded_over_4_5_count ??
    null;
  const concededOver45Pct =
    concededOver45Total > 0
      ? cornerStats?.corners_conceded_over_4_5_pct ??
        data?.corners_conceded_over_4_5_pct ??
        (concededOver45Count != null
          ? Math.round((concededOver45Count / concededOver45Total) * 100)
          : null)
      : null;

  // Líneas a Favor (+4.5 y +5.5)
  const over45ForTotal = cornerStats?.over_4_5_corners_for?.total ?? totalMatches;
  const over45ForCount =
    cornerStats?.over_4_5_corners_for?.count ??
    cornerStats?.over_4_5_corners_for_count ??
    data?.over_4_5_corners_for_count ??
    null;
  const over45ForPct =
    over45ForTotal > 0
      ? cornerStats?.over_4_5_corners_for_pct ??
        data?.over_4_5_corners_for_pct ??
        (over45ForCount != null ? Math.round((over45ForCount / over45ForTotal) * 100) : null)
      : null;

  const over55ForTotal = cornerStats?.over_5_5_corners_for?.total ?? totalMatches;
  const over55ForCount =
    cornerStats?.over_5_5_corners_for?.count ??
    cornerStats?.over_5_5_corners_for_count ??
    data?.over_5_5_corners_for_count ??
    null;
  const over55ForPct =
    over55ForTotal > 0
      ? cornerStats?.over_5_5_corners_for_pct ??
        data?.over_5_5_corners_for_pct ??
        (over55ForCount != null ? Math.round((over55ForCount / over55ForTotal) * 100) : null)
      : null;

  // 3. Goles de córner y balón parado
  const cornerGoals = cornerStats?.corner_goals ?? setPieces?.corner_goals ?? null;
  const setPieceGoals = cornerStats?.set_piece_goals ?? setPieces?.set_piece_goals ?? null;
  const setPieceGoalsConceded = setPieces?.set_piece_goals_conceded ?? null;
  const setPieceGoalsScoredAvg =
    setPieces?.set_piece_goals_per_match ??
    (totalMatches > 0 && setPieceGoals != null ? setPieceGoals / totalMatches : null);
  const setPieceGoalsConcededAvg =
    setPieces?.set_piece_goals_conceded_per_match ??
    (totalMatches > 0 && setPieceGoalsConceded != null
      ? setPieceGoalsConceded / totalMatches
      : null);

  // 4. Penales
  const penaltiesAwarded = setPieces?.penalties_awarded ?? data?.penalties_awarded ?? null;
  const penaltiesScored = setPieces?.penalties_scored ?? data?.penalties_scored ?? null;
  const penaltiesConceded = setPieces?.penalties_conceded ?? data?.penalties_conceded ?? null;

  // 5. Flashscore aerial & crosses strip
  const fsAll = flashscoreSummary?.periods?.ALL ?? null;
  const fsCrossesCompleted = fsAll?.avg_crosses_completed ?? null;
  const fsCrossesTotal = fsAll?.avg_crosses_total ?? null;
  const fsCrossAccuracy = fsAll?.cross_accuracy_pct ?? null;
  const fsHeadedGoals = fsAll?.total_headed_goals ?? null;

  return (
    <div className="flex flex-col justify-between h-full min-h-[425px] bg-white rounded-xl border border-slate-200 p-4 sm:p-5 shadow-xs">
      {/* Header */}
      <div className="flex items-center justify-between pb-2.5 mb-2.5 border-b border-slate-100">
        <div className="flex items-center gap-2">
          <Flag className="w-4 h-4 text-slate-700" />
          <h3 className="text-sm font-bold text-slate-900 tracking-tight">
            Balón Parado & Córners
          </h3>
        </div>
        <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider shrink-0">
          {aggregationMode === 'match' ? 'Acum. / PJ' : 'Por Partido'}
        </span>
      </div>

      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-16 flex-1">
          <Loader2 className="w-6 h-6 text-slate-400 animate-spin mb-2" />
          <span className="text-xs text-slate-400 font-medium">Cargando métricas...</span>
        </div>
      ) : isError ? (
        <div className="flex flex-col items-center justify-center py-16 text-center flex-1">
          <p className="text-xs text-rose-600 font-medium">Información no disponible temporalmente</p>
        </div>
      ) : (
        <>
          {/* Integrated 2x2 Tabular Grid */}
          <div className="grid grid-cols-2 divide-x divide-y divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 overflow-hidden flex-1">
            {/* 1. Córners a Favor */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Córners a Favor
              </span>
              <div className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums flex items-baseline gap-1">
                <span>{isFiniteNum(cornersFor) ? cornersFor.toFixed(1) : '—'}</span>
                {isFiniteNum(cornersFor) && (
                  <span className="text-xs font-normal text-slate-500 font-sans">/ pj</span>
                )}
              </div>
            </div>

            {/* 2. Córners Concedidos */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Córners Concedidos
              </span>
              <div className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums flex items-baseline gap-1">
                <span>{isFiniteNum(cornersAgainst) ? cornersAgainst.toFixed(1) : '—'}</span>
                {isFiniteNum(cornersAgainst) && (
                  <span className="text-xs font-normal text-slate-500 font-sans">/ pj</span>
                )}
              </div>
            </div>

            {/* 3. Total Córners Partido */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Total Córners / PJ
              </span>
              <div className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums flex items-baseline gap-1">
                <span>{isFiniteNum(cornersTotal) ? cornersTotal.toFixed(1) : '—'}</span>
                {isFiniteNum(cornersTotal) && (
                  <span className="text-xs font-normal text-slate-500 font-sans">en partido</span>
                )}
              </div>
            </div>

            {/* 4. Goles Balón Parado */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                {isAgainst ? 'Goles BP Concedidos' : 'Goles Balón Parado'}
              </span>
              <div>
                <span className="text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums block mb-1">
                  {setPieceGoals != null ? setPieceGoals : '—'}
                </span>
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span
                    className={`text-[10px] font-medium font-mono px-1.5 py-0.5 rounded border ${
                      isAgainst
                        ? 'text-rose-700 bg-rose-50 border-rose-200/60'
                        : 'text-emerald-700 bg-emerald-50 border-emerald-200/60'
                    }`}
                  >
                    {isFiniteNum(setPieceGoalsScoredAvg)
                      ? `${setPieceGoalsScoredAvg.toFixed(2)}/pj ${isAgainst ? 'rec' : 'fav'}`
                      : '—'}
                  </span>
                  <span
                    className={`text-[10px] font-medium font-mono px-1.5 py-0.5 rounded border ${
                      isAgainst
                        ? 'text-emerald-700 bg-emerald-50 border-emerald-200/60'
                        : 'text-rose-700 bg-rose-50 border-rose-200/60'
                    }`}
                  >
                    {setPieceGoalsConceded != null && isFiniteNum(setPieceGoalsConcededAvg)
                      ? `${setPieceGoalsConceded} ${isAgainst ? 'fav' : 'rec'} (${setPieceGoalsConcededAvg.toFixed(2)}/pj)`
                      : '—'}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Frecuencias de Líneas Over & Concesión Córners (Integrated 4-Column Tabular Strip) */}
          <div className="mt-2.5 grid grid-cols-4 divide-x divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 py-2 px-0.5 text-center">
            {/* 1. Favor +4.5 */}
            <div className="flex flex-col items-center justify-center px-0.5 min-w-0">
              <span className="text-[9px] sm:text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                Favor +4.5
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span className="font-mono text-xs sm:text-sm font-bold text-sky-700 tabular-nums">
                  {over45ForTotal > 0 && isFiniteNum(over45ForPct) ? `${over45ForPct}%` : '—'}
                </span>
                {over45ForTotal > 0 && over45ForCount != null && (
                  <span className="text-[9.5px] sm:text-[10px] font-mono text-slate-400 tabular-nums">
                    ({over45ForCount}/{over45ForTotal})
                  </span>
                )}
              </div>
            </div>

            {/* 2. Favor +5.5 */}
            <div className="flex flex-col items-center justify-center px-0.5 min-w-0">
              <span className="text-[9px] sm:text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                Favor +5.5
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span className="font-mono text-xs sm:text-sm font-bold text-sky-700 tabular-nums">
                  {over55ForTotal > 0 && isFiniteNum(over55ForPct) ? `${over55ForPct}%` : '—'}
                </span>
                {over55ForTotal > 0 && over55ForCount != null && (
                  <span className="text-[9.5px] sm:text-[10px] font-mono text-slate-400 tabular-nums">
                    ({over55ForCount}/{over55ForTotal})
                  </span>
                )}
              </div>
            </div>

            {/* 3. Total +8.5 */}
            <div className="flex flex-col items-center justify-center px-0.5 min-w-0">
              <span className="text-[9px] sm:text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                Total +8.5
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span className="font-mono text-xs sm:text-sm font-bold text-sky-700 tabular-nums">
                  {over85Total > 0 && isFiniteNum(over85Pct) ? `${over85Pct}%` : '—'}
                </span>
                {over85Total > 0 && over85Count != null && (
                  <span className="text-[9.5px] sm:text-[10px] font-mono text-slate-400 tabular-nums">
                    ({over85Count}/{over85Total})
                  </span>
                )}
              </div>
            </div>

            {/* 4. Concedió +4.5 (S2B mide siempre córners rivales >= 5 en ambos modos, CL-05) */}
            <div className="flex flex-col items-center justify-center px-0.5 min-w-0">
              <span className="text-[9px] sm:text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                Concedió +4.5
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span className="font-mono text-xs sm:text-sm font-bold text-sky-700 tabular-nums">
                  {concededOver45Total > 0 && isFiniteNum(concededOver45Pct) ? `${concededOver45Pct}%` : '—'}
                </span>
                {concededOver45Total > 0 && concededOver45Count != null && (
                  <span className="text-[9.5px] sm:text-[10px] font-mono text-slate-400 tabular-nums">
                    ({concededOver45Count}/{concededOver45Total})
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Bottom row: Corner origin goals & Penalties balance */}
          <div className="mt-2.5 pt-1.5 border-t border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px] text-slate-500">
            <div className="flex items-center gap-1 truncate">
              <span className="font-semibold text-slate-500 uppercase tracking-wider">
                {isAgainst ? 'Goles Córner Rec.:' : 'Goles Córner:'}
              </span>
              <span className="font-bold font-mono text-slate-800">
                {cornerGoals != null
                  ? `${cornerGoals} (${setPieceGoals != null && setPieceGoals > 0 ? `${Math.round((cornerGoals / setPieceGoals) * 100)}%` : '—'} bp)`
                  : '—'}
              </span>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              <span className="font-semibold text-slate-500 uppercase tracking-wider">PENALES:</span>
              <span className="font-bold font-mono text-slate-800">
                {penaltiesAwarded != null && penaltiesScored != null && penaltiesConceded != null
                  ? isAgainst
                    ? `${penaltiesAwarded} rec (${penaltiesScored} conv.) | ${penaltiesConceded} fav`
                    : `${penaltiesAwarded} fav (${penaltiesScored} conv.) | ${penaltiesConceded} rec`
                  : '—'}
              </span>
            </div>
          </div>

          {/* Flashscore Aerial & Cross Accuracy Strip (solo ofensivo, ocultar en mode='against', CL-05) */}
          {!isAgainst && flashscoreSummary && flashscoreSummary.matches_analyzed > 0 && (
            <div className="text-[11px] text-slate-600 border-t border-slate-100 pt-1.5 mt-1.5 flex items-center justify-between">
              <span className="truncate">
                <span className="font-semibold uppercase tracking-wider text-slate-500">CENTROS:</span>{' '}
                <strong className="font-bold font-mono text-slate-800">
                  {isFiniteNum(fsCrossesCompleted) && isFiniteNum(fsCrossesTotal)
                    ? `${fsCrossesCompleted.toFixed(1)} / ${fsCrossesTotal.toFixed(1)}`
                    : '—'}
                </strong>{' '}
                <span className="font-mono">
                  {isFiniteNum(fsCrossAccuracy) ? `(${fsCrossAccuracy.toFixed(1)}%)` : '(—)'}
                </span>
              </span>
              <span className="shrink-0">
                <span className="font-semibold uppercase tracking-wider text-slate-500">GOLES CABEZA:</span>{' '}
                <strong className="font-bold font-mono text-slate-800">
                  {fsHeadedGoals != null ? fsHeadedGoals : '—'}
                </strong>
              </span>
            </div>
          )}
        </>
      )}
    </div>
  );
};

export default TeamSetPiecesCard;
