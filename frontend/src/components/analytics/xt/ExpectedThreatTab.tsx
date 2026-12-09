import React, { useState, useEffect, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Flame, Loader2, X } from 'lucide-react';
import {
  playersApi,
  rankingsApi,
  TeamMetricEntry,
  PlayerRankingEntry,
  PlayerXtZonesResponse,
} from '../../../services/api';
import XtTeamOverviewPanel from './XtTeamOverviewPanel';
import XtPitch12x8Card from './XtPitch12x8Card';
import XtPlayerScatterCard from './XtPlayerScatterCard';
import { getShortClubName, resolveTeamIdFromName } from './xtHelpers';

export interface ExpectedThreatTabProps {
  teams: TeamMetricEntry[];
  tournament: 'all' | 'Apertura' | 'Clausura';
}

type XtRankingStat =
  | 'xt_total_pos_p90'
  | 'xt_pass_pos_p90'
  | 'xt_carry_pos_p90'
  | 'xt_total_net_p90';

type LeaderViewMode = 'table' | 'scatter';

const XT_STAT_OPTIONS: { value: XtRankingStat; label: string }[] = [
  { value: 'xt_total_pos_p90', label: 'xT Total Positivo / 90' },
  { value: 'xt_pass_pos_p90', label: 'xT por Pase / 90' },
  { value: 'xt_carry_pos_p90', label: 'xT por Conducción / 90' },
  { value: 'xt_total_net_p90', label: 'xT Neto / 90' },
];

export const ExpectedThreatTab: React.FC<ExpectedThreatTabProps> = ({
  teams,
  tournament,
}) => {
  const [rankingStat, setRankingStat] = useState<XtRankingStat>('xt_total_pos_p90');
  const [roleFilter, setRoleFilter] = useState<string>('all');
  const [selectedTeamId, setSelectedTeamId] = useState<number | null>(null);
  const [leaderViewMode, setLeaderViewMode] = useState<LeaderViewMode>('table');
  const [selectedPlayerId, setSelectedPlayerId] = useState<number | null>(null);

  const tournamentLabel =
    tournament === 'all'
      ? 'Temporada Completa'
      : tournament === 'Apertura'
      ? 'Torneo Apertura'
      : 'Torneo Clausura';

  const minMinutes = tournament === 'all' ? 450 : 225;

  const roleFilterOptions = useMemo(
    () => [
      { value: 'all', label: `Todos los Roles (≥ ${minMinutes} min)` },
      { value: 'Centre Back', label: 'Centre Back' },
      { value: 'Full Back', label: 'Full Back' },
      { value: 'Defensive Mid', label: 'Defensive Mid' },
      { value: 'Central Mid', label: 'Central Mid' },
      { value: 'Attacking Mid', label: 'Mediapuntas (AM)' },
      { value: 'Winger', label: 'Extremos (W)' },
      { value: 'Striker', label: 'Striker' },
    ],
    [minMinutes]
  );

  const clubOptions = useMemo(() => {
    return [...teams]
      .map((t) => ({
        team_id: t.team_id,
        label: getShortClubName(t.team_id, t.name),
      }))
      .sort((a, b) => a.label.localeCompare(b.label, 'es'));
  }, [teams]);

  const roleParam = roleFilter === 'all' ? undefined : roleFilter;
  const excludeGoalkeepers = roleParam !== 'Goalkeeper';

  const { data: rankedPool = [], isLoading: isRankingLoading } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['xt-player-rankings', rankingStat, roleParam, minMinutes, tournament, excludeGoalkeepers],
    queryFn: () =>
      rankingsApi.getTopPlayers(
        rankingStat,
        500,
        undefined,
        minMinutes,
        roleParam,
        tournament,
        excludeGoalkeepers
      ),
    staleTime: 5 * 60 * 1000,
  });

  const filteredTopPlayers = useMemo(() => {
    const base =
      selectedTeamId === null
        ? rankedPool
        : rankedPool.filter((p) => resolveTeamIdFromName(p.team_name) === selectedTeamId);
    return base.slice(0, 15);
  }, [rankedPool, selectedTeamId]);

  useEffect(() => {
    if (filteredTopPlayers.length > 0) {
      const stillInPool =
        selectedPlayerId !== null &&
        (filteredTopPlayers.some((p) => p.player_id === selectedPlayerId) ||
          (leaderViewMode === 'scatter' &&
            rankedPool.some((p) => p.player_id === selectedPlayerId)));
      if (!stillInPool) {
        setSelectedPlayerId(filteredTopPlayers[0].player_id);
      }
    } else if (rankedPool.length > 0 && selectedTeamId === null) {
      setSelectedPlayerId(rankedPool[0].player_id);
    } else {
      setSelectedPlayerId(null);
    }
  }, [filteredTopPlayers, rankedPool, selectedPlayerId, selectedTeamId, leaderViewMode]);

  const selectedPlayerEntry =
    rankedPool.find((p) => p.player_id === selectedPlayerId) ||
    filteredTopPlayers[0] ||
    null;

  const { data: zonesData = null, isLoading: isZonesLoading } =
    useQuery<PlayerXtZonesResponse | null>({
      queryKey: ['player-xt-zones', selectedPlayerId, tournament],
      queryFn: () => {
        if (!selectedPlayerId) return Promise.resolve(null);
        return playersApi.getXtZones(selectedPlayerId, undefined, tournament);
      },
      enabled: !!selectedPlayerId,
      staleTime: 10 * 60 * 1000,
    });

  const activeClubLabel =
    selectedTeamId !== null
      ? clubOptions.find((c) => c.team_id === selectedTeamId)?.label ?? null
      : null;

  return (
    <div className="space-y-5">
      {/* 1. Collective Club xT Quadrant & Compact 18-Club Table */}
      <XtTeamOverviewPanel
        teams={teams}
        tournamentLabel={tournamentLabel}
        selectedTeamId={selectedTeamId}
        onSelectTeamId={setSelectedTeamId}
      />

      {/* 2. Individual Player xT Leaderboard (Top 15 sin scroll) / Scatter + 12x8 Pitch Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Column: Individual Leaders (Tabla | Dispersión) */}
        <div className="lg:col-span-6 bg-white rounded-xl border border-slate-200/90 shadow-xs overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/70 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Flame className="w-4 h-4 text-emerald-600 shrink-0" />
                <h3 className="text-sm font-bold text-slate-800">
                  Líderes Individuales de xT{' '}
                  <span className="font-normal text-slate-500">
                    ({activeClubLabel ? activeClubLabel : 'Top 15'})
                  </span>
                </h3>
              </div>

              {/* Compact Tabla | Dispersión Toggle */}
              <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-[11px]">
                <button
                  type="button"
                  onClick={() => setLeaderViewMode('table')}
                  className={`px-2.5 py-0.5 rounded-md font-semibold transition-all ${
                    leaderViewMode === 'table'
                      ? 'bg-white text-slate-900 shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Tabla
                </button>
                <button
                  type="button"
                  onClick={() => setLeaderViewMode('scatter')}
                  className={`px-2.5 py-0.5 rounded-md font-semibold transition-all ${
                    leaderViewMode === 'scatter'
                      ? 'bg-white text-slate-900 shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Dispersión
                </button>
              </div>
            </div>

            {/* Filter Row: Metric + Role + Discreet Club Filter */}
            <div className="flex flex-wrap items-center gap-2">
              {leaderViewMode === 'table' && (
                <select
                  value={rankingStat}
                  onChange={(e) => setRankingStat(e.target.value as XtRankingStat)}
                  className="px-2.5 py-1 bg-white border border-slate-300 rounded-lg text-xs font-semibold text-slate-800 focus:outline-none focus:ring-1 focus:ring-navy"
                >
                  {XT_STAT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              )}

              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="px-2.5 py-1 bg-white border border-slate-300 rounded-lg text-xs font-semibold text-slate-800 focus:outline-none focus:ring-1 focus:ring-navy"
              >
                {roleFilterOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>

              <div className="inline-flex items-center gap-1">
                <select
                  value={selectedTeamId ?? ''}
                  onChange={(e) =>
                    setSelectedTeamId(e.target.value ? Number(e.target.value) : null)
                  }
                  aria-label="Filtrar por club"
                  className="px-2.5 py-1 bg-white border border-slate-300 rounded-lg text-xs font-semibold text-slate-700 focus:outline-none focus:ring-1 focus:ring-navy"
                >
                  <option value="">Todos los clubes</option>
                  {clubOptions.map((club) => (
                    <option key={club.team_id} value={club.team_id}>
                      {club.label}
                    </option>
                  ))}
                </select>
                {selectedTeamId !== null && (
                  <button
                    type="button"
                    onClick={() => setSelectedTeamId(null)}
                    title="Limpiar filtro de club"
                    className="p-1 rounded-md text-slate-500 hover:text-slate-900 hover:bg-slate-200/70 transition"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {leaderViewMode === 'table' ? (
            <div className="overflow-x-auto divide-y divide-slate-100">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="bg-slate-50/95 border-b border-slate-200 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="py-2 pl-3.5 pr-1.5 text-center w-8">#</th>
                    <th className="py-2 px-2.5">Jugador</th>
                    <th className="py-2 px-2">Club</th>
                    <th className="py-2 px-2">Rol Táctico</th>
                    <th className="py-2 px-2 text-right">Min.</th>
                    <th className="py-2 pr-3.5 pl-2 text-right font-bold text-slate-700 whitespace-nowrap">
                      Valor / 90
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {isRankingLoading ? (
                    <tr>
                      <td colSpan={6} className="py-12 text-center">
                        <Loader2 className="w-6 h-6 text-slate-400 animate-spin mx-auto mb-1.5" />
                        <span className="text-xs text-slate-500">Cargando ranking xT...</span>
                      </td>
                    </tr>
                  ) : filteredTopPlayers.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-10 text-center text-slate-400 italic">
                        No hay jugadores calificados para este filtro.
                      </td>
                    </tr>
                  ) : (
                    filteredTopPlayers.map((player) => {
                      const isSelected = player.player_id === selectedPlayerId;
                      const rawVal = player.value;
                      const parsedVal =
                        rawVal !== null && rawVal !== undefined && rawVal !== ''
                          ? Number(rawVal)
                          : Number.NaN;
                      const numVal = Number.isFinite(parsedVal) ? parsedVal : null;
                      const shortClub = getShortClubName(undefined, player.team_name);
                      return (
                        <tr
                          key={`xt-rank-player-${player.player_id}`}
                          onClick={() => setSelectedPlayerId(player.player_id)}
                          className={`cursor-pointer transition-colors ${
                            isSelected
                              ? 'bg-emerald-50/90 font-semibold'
                              : 'hover:bg-slate-50/80'
                          }`}
                        >
                          <td className="py-[7px] pl-3.5 pr-1.5 text-center font-mono text-slate-400 font-semibold">
                            {player.rank}
                          </td>
                          <td className="py-[7px] px-2.5 font-semibold text-slate-900 whitespace-nowrap">
                            {player.name}
                          </td>
                          <td className="py-[7px] px-2 text-slate-600 whitespace-nowrap">
                            {shortClub}
                          </td>
                          <td className="py-[7px] px-2 text-slate-500 whitespace-nowrap">
                            {player.role_group || player.position_group || '—'}
                          </td>
                          <td className="py-[7px] px-2 text-right font-mono text-slate-500">
                            {player.minutes_played !== null ? player.minutes_played : '—'}
                          </td>
                          <td className="py-[7px] pr-3.5 pl-2 text-right font-mono font-bold text-emerald-700">
                            {numVal !== null ? numVal.toFixed(3) : '—'}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <XtPlayerScatterCard
              tournament={tournament}
              minMinutes={minMinutes}
              roleParam={roleParam}
              selectedTeamId={selectedTeamId}
              selectedPlayerId={selectedPlayerId}
              onSelectPlayer={setSelectedPlayerId}
            />
          )}
        </div>

        {/* Right Column: 12x8 Spatial xT Pitch Card */}
        <div className="lg:col-span-6">
          <XtPitch12x8Card
            playerEntry={selectedPlayerEntry}
            zonesData={zonesData}
            isLoading={isZonesLoading}
          />
        </div>
      </div>
    </div>
  );
};

export default ExpectedThreatTab;
