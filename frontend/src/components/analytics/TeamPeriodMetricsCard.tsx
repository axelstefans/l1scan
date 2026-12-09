import React, { useState } from 'react';
import { Clock, Loader2 } from 'lucide-react';
import { TeamMetricEntry, VenueFilter, ContextFilter } from '../../services/api';
import { useTeamPeriodMetrics } from '../../hooks/useTeam';

export interface TeamPeriodMetricsCardProps {
  activeTeam: TeamMetricEntry;
  tournament?: 'all' | 'Apertura' | 'Clausura';
  venue?: VenueFilter;
  mode?: 'for' | 'against';
  contextFilter?: ContextFilter;
  aggregationMode?: 'cumulative' | 'match';
}

export const TeamPeriodMetricsCard: React.FC<TeamPeriodMetricsCardProps> = ({
  activeTeam,
  tournament = 'all',
  venue = 'all',
  mode = 'for',
  contextFilter = 'all',
  aggregationMode: _aggregationMode = 'cumulative',
}) => {
  const [activeTab, setActiveTab] = useState<'splits' | 'dynamics'>('splits');
  const isAgainst = mode === 'against';
  const { data, isLoading, isError } = useTeamPeriodMetrics(
    activeTeam?.team_id,
    tournament,
    venue,
    mode,
    true,
    contextFilter
  );

  const firstPeriod = data?.periods?.['1ST'];
  const secondPeriod = data?.periods?.['2ND'];
  const goalDist = data?.goal_distribution;
  const timeSplits = data?.time_splits;
  const dynamics = data?.match_dynamics;

  const isFiniteNum = (v: number | null | undefined): v is number =>
    v != null && Number.isFinite(v);

  const totalMatches = data?.matches_count ?? activeTeam?.matches_played ?? 0;

  // Tab A (Time Splits — strict NULL preservation)
  const goals1T = timeSplits?.goals_1t ?? firstPeriod?.total_goals ?? null;
  const goals2T = timeSplits?.goals_2t ?? secondPeriod?.total_goals ?? null;
  const goals1TPM =
    firstPeriod?.avg_goals ?? (totalMatches > 0 && goals1T != null ? goals1T / totalMatches : null);
  const goals2TPM =
    secondPeriod?.avg_goals ?? (totalMatches > 0 && goals2T != null ? goals2T / totalMatches : null);
  const xg1TPM = firstPeriod?.avg_xg ?? null;
  const xg2TPM = secondPeriod?.avg_xg ?? null;
  const totalSplitGoals =
    goals1T != null && goals2T != null ? goals1T + goals2T : null;
  const pctGoals2T =
    totalSplitGoals != null && totalSplitGoals > 0 && goals2T != null
      ? isFiniteNum(timeSplits?.pct_goals_2t)
        ? timeSplits!.pct_goals_2t
        : Math.round((goals2T / totalSplitGoals) * 100)
      : null;
  const peakInterval = timeSplits?.peak_scoring_interval ?? goalDist?.peak_interval ?? null;
  const peakGoals = goalDist?.peak_goals ?? null;

  // Tab B (Dynamics & State — validar cada métrica contra su propio denominador, CL-07)
  const bttsTotal = dynamics?.btts?.total ?? 0;
  const bttsCount = bttsTotal > 0 ? (dynamics?.btts?.count ?? null) : null;

  const htTotal = dynamics?.ht_won?.total ?? 0;
  const htWonCount = htTotal > 0 ? (dynamics?.ht_won?.count ?? data?.ht_won ?? null) : null;
  const htDrawnCount = htTotal > 0 ? (dynamics?.ht_drawn?.count ?? data?.ht_drawn ?? null) : null;
  const htLostCount = htTotal > 0 ? (dynamics?.ht_lost?.count ?? data?.ht_lost ?? null) : null;

  const scoredFirstTotal = dynamics?.scored_first?.total ?? 0;
  const scoredFirstCount =
    scoredFirstTotal > 0 ? (dynamics?.scored_first?.count ?? data?.scored_first_count ?? null) : null;
  const scoredFirstBreakdown = dynamics?.scored_first?.breakdown;
  const scoredFirstRecord = dynamics?.scored_first?.record ?? data?.scored_first_record ?? null;

  const concededFirstTotal = dynamics?.conceded_first?.total ?? 0;
  const concededFirstCount =
    concededFirstTotal > 0
      ? (dynamics?.conceded_first?.count ?? data?.conceded_first_count ?? null)
      : null;
  const concededFirstBreakdown = dynamics?.conceded_first?.breakdown;
  const concededFirstRecord = dynamics?.conceded_first?.record ?? data?.conceded_first_record ?? null;

  // Clean sheets, failed to score, early conceded goals (0-20 min) — strict NULL preservation
  const cleanSheetsTotal = dynamics?.clean_sheets?.total ?? 0;
  const cleanSheetsCount =
    cleanSheetsTotal > 0 ? (dynamics?.clean_sheets?.count ?? data?.clean_sheets_count ?? null) : null;
  const cleanSheetsPct =
    cleanSheetsTotal > 0
      ? isFiniteNum(dynamics?.clean_sheets_pct)
        ? dynamics!.clean_sheets_pct
        : isFiniteNum(data?.clean_sheets_pct)
        ? data!.clean_sheets_pct
        : cleanSheetsCount != null
        ? Math.round((cleanSheetsCount / cleanSheetsTotal) * 100)
        : null
      : null;

  const failedToScoreTotal = dynamics?.failed_to_score?.total ?? 0;
  const failedToScoreCount =
    failedToScoreTotal > 0
      ? (dynamics?.failed_to_score?.count ?? data?.failed_to_score_count ?? null)
      : null;
  const failedToScorePct =
    failedToScoreTotal > 0
      ? isFiniteNum(dynamics?.failed_to_score_pct)
        ? dynamics!.failed_to_score_pct
        : isFiniteNum(data?.failed_to_score_pct)
        ? data!.failed_to_score_pct
        : failedToScoreCount != null
        ? Math.round((failedToScoreCount / failedToScoreTotal) * 100)
        : null
      : null;

  const concededEarlyTotal = dynamics?.conceded_early_0_20?.total ?? 0;
  const concededEarlyCount =
    concededEarlyTotal > 0
      ? (dynamics?.conceded_early_0_20?.count ?? data?.conceded_early_0_20_count ?? null)
      : null;
  const concededEarlyPct =
    concededEarlyTotal > 0
      ? isFiniteNum(dynamics?.conceded_early_0_20_pct)
        ? dynamics!.conceded_early_0_20_pct
        : isFiniteNum(data?.conceded_early_0_20_pct)
        ? data!.conceded_early_0_20_pct
        : concededEarlyCount != null
        ? Math.round((concededEarlyCount / concededEarlyTotal) * 100)
        : null
      : null;

  return (
    <div className="flex flex-col justify-between h-full min-h-[425px] bg-white rounded-xl border border-slate-200 p-4 sm:p-5 shadow-xs">
      {/* Header with View Toggle Pill */}
      <div className="flex items-center justify-between pb-2.5 mb-2.5 border-b border-slate-100">
        <div className="flex items-center gap-2">
          <Clock className="w-4 h-4 text-slate-700" />
          <h3 className="text-sm font-bold text-slate-900 tracking-tight">
            Goles & Dinámica
          </h3>
        </div>

        {/* Tab Toggle: [ 1T / 2T | Dinámica ] */}
        <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200/60">
          <button
            type="button"
            onClick={() => setActiveTab('splits')}
            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer ${
              activeTab === 'splits'
                ? 'bg-white text-slate-800 shadow-xs'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            1T / 2T
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('dynamics')}
            className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer ${
              activeTab === 'dynamics'
                ? 'bg-white text-slate-800 shadow-xs'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            Dinámica
          </button>
        </div>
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
      ) : activeTab === 'splits' ? (
        /* TAB A: TIME SPLITS (1T vs 2T)                            */
        <>
          <div className="grid grid-cols-2 divide-x divide-y divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 overflow-hidden flex-1">
            {/* 1. Goles en 1T */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                {isAgainst ? 'Goles Recibidos 1T' : 'Goles Anotados 1T'}
              </span>
              <div>
                <span className="text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums block">
                  {goals1T != null ? goals1T : '—'}
                </span>
                <span className="text-[11px] font-normal text-slate-500 font-sans mt-0.5 block">
                  {isFiniteNum(goals1TPM) ? `${goals1TPM.toFixed(2)} / pj` : '—'}
                </span>
              </div>
            </div>

            {/* 2. Goles en 2T */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                {isAgainst ? 'Goles Recibidos 2T' : 'Goles Anotados 2T'}
              </span>
              <div>
                <span className="text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums block">
                  {goals2T != null ? goals2T : '—'}
                </span>
                <span className="text-[11px] font-normal text-slate-500 font-sans mt-0.5 block">
                  {isFiniteNum(goals2TPM) ? `${goals2TPM.toFixed(2)} / pj` : '—'}
                </span>
              </div>
            </div>

            {/* 3. Peligro xG / xGA en 1T */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                {isAgainst ? 'Peligro xGA 1T' : 'Peligro xG 1T'}
              </span>
              <div className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums flex items-baseline gap-1">
                <span>{isFiniteNum(xg1TPM) ? xg1TPM.toFixed(2) : '—'}</span>
                {isFiniteNum(xg1TPM) && (
                  <span className="text-xs font-normal text-slate-500 font-sans">/ pj</span>
                )}
              </div>
            </div>

            {/* 4. Peligro xG / xGA en 2T */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                {isAgainst ? 'Peligro xGA 2T' : 'Peligro xG 2T'}
              </span>
              <div className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums flex items-baseline gap-1">
                <span>{isFiniteNum(xg2TPM) ? xg2TPM.toFixed(2) : '—'}</span>
                {isFiniteNum(xg2TPM) && (
                  <span className="text-xs font-normal text-slate-500 font-sans">/ pj</span>
                )}
              </div>
            </div>
          </div>

          {/* Micro-bar: Concentración en Segundos Tiempos */}
          <div className="mt-2.5 bg-slate-50/50 rounded-lg border border-slate-200/60 py-2 px-3 flex items-center justify-between">
            <div className="flex flex-col min-w-0">
              <span className="text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                Concentración en 2T
              </span>
              <span className="text-xs font-bold font-mono text-slate-800 truncate">
                {totalMatches > 0 && pctGoals2T != null && totalSplitGoals != null && goals2T != null
                  ? `${pctGoals2T}% de los goles (${goals2T} de ${totalSplitGoals})`
                  : '—'}
              </span>
            </div>
            <div className="w-20 sm:w-24 h-1.5 bg-slate-200/80 rounded-full overflow-hidden shrink-0 ml-2">
              <div
                className="bg-sky-600 h-full rounded-full"
                style={{
                  width: `${totalMatches > 0 && pctGoals2T != null ? Math.min(100, Math.max(0, pctGoals2T)) : 0}%`,
                }}
              />
            </div>
          </div>

          {/* Bottom row: Peak interval info */}
          <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
            <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider truncate mr-2">
              {isAgainst ? 'Tramo +goles recibidos' : 'Tramo con más goles'}
            </span>
            <span className="text-xs font-bold font-mono text-slate-800 shrink-0">
              {totalMatches > 0 && peakInterval != null && peakGoals != null && peakGoals > 0
                ? `Minutos ${peakInterval.replace('+', "'+")} (${peakGoals} ${peakGoals === 1 ? 'gol' : 'goles'})`
                : '—'}
            </span>
          </div>
        </>
      ) : (
        /* TAB B: DYNAMICS & MATCH ESTIMATIONS                      */
        <>
          <div className="grid grid-cols-2 divide-x divide-y divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 overflow-hidden flex-1">
            {/* 1. Ambos Equipos Anotan (BTTS) */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Ambos Anotan (BTTS)
              </span>
              <div className="flex items-baseline gap-1.5 flex-wrap">
                <span className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums">
                  {bttsTotal > 0 && bttsCount != null ? bttsCount : '—'}
                </span>
                <span className="text-xs font-normal text-slate-500 font-sans">
                  {bttsTotal > 0 && bttsCount != null
                    ? `de ${bttsTotal} PJ (${Math.round((bttsCount / bttsTotal) * 100)}%)`
                    : '—'}
                </span>
              </div>
            </div>

            {/* 2. Ganando al Descanso (HT) */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Lideró al Descanso (HT)
              </span>
              <div className="flex items-baseline gap-1.5 flex-wrap">
                <span className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums">
                  {htTotal > 0 && htWonCount != null ? htWonCount : '—'}
                </span>
                <span className="text-xs font-normal text-slate-500 font-sans">
                  {htTotal > 0 && htWonCount != null
                    ? `de ${htTotal} PJ (${Math.round((htWonCount / htTotal) * 100)}%)`
                    : '—'}
                </span>
              </div>
            </div>

            {/* 3. Anotó 1º (Primer Gol) */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Anotó 1º (Primer Gol)
              </span>
              <div>
                <div className="flex items-baseline gap-1.5 flex-wrap">
                  <span className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums">
                    {scoredFirstTotal > 0 && scoredFirstCount != null ? scoredFirstCount : '—'}
                  </span>
                  <span className="text-xs font-normal text-slate-500 font-sans">
                    {scoredFirstTotal > 0 && scoredFirstCount != null
                      ? `de ${scoredFirstTotal} PJ`
                      : '—'}
                  </span>
                </div>
                <span className="text-[11px] font-mono font-semibold text-emerald-700 mt-1 block">
                  {scoredFirstTotal > 0
                    ? scoredFirstBreakdown
                      ? `${scoredFirstBreakdown.wins}V · ${scoredFirstBreakdown.draws}E · ${scoredFirstBreakdown.losses}D`
                      : scoredFirstRecord ?? '—'
                    : '—'}
                </span>
              </div>
            </div>

            {/* 4. Recibió 1º (Gol Rival) */}
            <div className="p-3 flex flex-col justify-between">
              <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider block mb-0.5 truncate">
                Recibió 1º (Gol Rival)
              </span>
              <div>
                <div className="flex items-baseline gap-1.5 flex-wrap">
                  <span className="text-xl sm:text-2xl font-bold font-mono text-slate-900 tracking-tight tabular-nums">
                    {concededFirstTotal > 0 && concededFirstCount != null ? concededFirstCount : '—'}
                  </span>
                  <span className="text-xs font-normal text-slate-500 font-sans">
                    {concededFirstTotal > 0 && concededFirstCount != null
                      ? `de ${concededFirstTotal} PJ`
                      : '—'}
                  </span>
                </div>
                <span className="text-[11px] font-mono font-semibold text-rose-700 mt-1 block">
                  {concededFirstTotal > 0
                    ? concededFirstBreakdown
                      ? `${concededFirstBreakdown.wins}V · ${concededFirstBreakdown.draws}E · ${concededFirstBreakdown.losses}D`
                      : concededFirstRecord ?? '—'
                    : '—'}
                </span>
              </div>
            </div>
          </div>

          {/* Integrated 2-Column Tabular Strip: Valla Invicta & Gol Recibido 0-20' */}
          <div className="mt-2.5 grid grid-cols-2 divide-x divide-slate-200/60 bg-slate-50/50 rounded-lg border border-slate-200/60 py-2 px-1 text-center">
            <div className="flex flex-col items-center justify-center px-1">
              <span className="text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                {isAgainst ? 'Sin Anotar' : 'Valla Invicta'}
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span
                  className={`font-mono text-xs sm:text-sm font-bold ${
                    isAgainst ? 'text-rose-700' : 'text-emerald-700'
                  }`}
                >
                  {cleanSheetsTotal > 0 && isFiniteNum(cleanSheetsPct) ? `${cleanSheetsPct}%` : '—'}
                </span>
                {cleanSheetsTotal > 0 && cleanSheetsCount != null && (
                  <span className="text-[10px] font-mono text-slate-400">
                    ({cleanSheetsCount}/{cleanSheetsTotal})
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-col items-center justify-center px-1">
              <span className="text-[9.5px] font-bold text-slate-400 uppercase tracking-wider truncate">
                {isAgainst ? 'Gol Anotado 0-20\'' : 'Gol Rec. 0-20\''}
              </span>
              <div className="flex items-baseline gap-1 mt-0.5">
                <span className="font-mono text-xs sm:text-sm font-bold text-amber-700">
                  {concededEarlyTotal > 0 && isFiniteNum(concededEarlyPct) ? `${concededEarlyPct}%` : '—'}
                </span>
                {concededEarlyTotal > 0 && concededEarlyCount != null && (
                  <span className="text-[10px] font-mono text-slate-400">
                    ({concededEarlyCount}/{concededEarlyTotal})
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Bottom row: Resumen HT y Sin Anotar / Valla Invicta */}
          <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
            <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider truncate mr-2">
              HT:{' '}
              <span className="font-mono text-slate-800">
                {htTotal > 0 && htWonCount != null && htDrawnCount != null && htLostCount != null
                  ? `${htWonCount}V · ${htDrawnCount}E · ${htLostCount}D (${htTotal} PJ)`
                  : '—'}
              </span>
            </span>
            <span className="text-xs font-bold font-mono text-slate-800 shrink-0">
              {isAgainst ? 'Valla Invicta:' : 'Sin Anotar:'}{' '}
              {failedToScoreTotal > 0 && failedToScoreCount != null && isFiniteNum(failedToScorePct)
                ? `${failedToScoreCount} de ${failedToScoreTotal} (${failedToScorePct}%)`
                : '—'}
            </span>
          </div>
        </>
      )}
    </div>
  );
};

export default TeamPeriodMetricsCard;
