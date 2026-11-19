import React, { useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Flame, Loader2 } from 'lucide-react';
import {
  playersApi,
  rankingsApi,
  TeamMetricEntry,
  PlayerRankingEntry,
  PlayerXtZonesResponse,
} from '../../../services/api';
import XtTeamOverviewPanel from './XtTeamOverviewPanel';
import XtPitch12x8Card from './XtPitch12x8Card';

export interface ExpectedThreatTabProps {
  teams: TeamMetricEntry[];
  tournament: 'all' | 'Apertura' | 'Clausura';
}

type XtRankingStat =
  | 'xt_total_pos_p90'
  | 'xt_pass_pos_p90'
  | 'xt_carry_pos_p90'
  | 'xt_total_net_p90';

const XT_STAT_OPTIONS: { value: XtRankingStat; label: string }[] = [
  { value: 'xt_total_pos_p90', label: 'xT Total Positivo / 90' },
  { value: 'xt_pass_pos_p90', label: 'xT por Pase / 90' },
  { value: 'xt_carry_pos_p90', label: 'xT por Conducción / 90' },
  { value: 'xt_total_net_p90', label: 'xT Neto / 90' },
];

const ROLE_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: 'all', label: 'Todos los Roles (≥ 450 min)' },
  { value: 'Centre Back', label: 'Centre Back' },
  { value: 'Full Back', label: 'Full Back' },
  { value: 'Defensive Mid', label: 'Defensive Mid' },
  { value: 'Central Mid', label: 'Central Mid' },
  { value: 'Attacking Mid', label: 'Mediapuntas (AM)' },
  { value: 'Winger', label: 'Extremos (W)' },
  { value: 'Striker', label: 'Striker' },
];

export const ExpectedThreatTab: React.FC<ExpectedThreatTabProps> = ({
  teams,
  tournament,
}) => {
  const [rankingStat, setRankingStat] = useState<XtRankingStat>('xt_total_pos_p90');
  const [roleFilter, setRoleFilter] = useState<string>('all');
  const [selectedPlayerId, setSelectedPlayerId] = useState<number | null>(null);

  const tournamentLabel =
    tournament === 'all'
      ? 'Temporada Completa'
      : tournament === 'Apertura'
      ? 'Torneo Apertura'
      : 'Torneo Clausura';

  const roleParam = roleFilter === 'all' ? undefined : roleFilter;

  const { data: topPlayers = [], isLoading: isRankingLoading } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['xt-player-rankings', rankingStat, roleParam],
    queryFn: () => rankingsApi.getTopPlayers(rankingStat, 20, undefined, 450, roleParam),
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    if (topPlayers.length > 0) {
      if (!selectedPlayerId || !topPlayers.some((p) => p.player_id === selectedPlayerId)) {
        setSelectedPlayerId(topPlayers[0].player_id);
      }
    } else {
      setSelectedPlayerId(null);
    }
  }, [topPlayers, selectedPlayerId]);

  const selectedPlayerEntry =
    topPlayers.find((p) => p.player_id === selectedPlayerId) || topPlayers[0] || null;

  const { data: zonesData = null, isLoading: isZonesLoading } =
    useQuery<PlayerXtZonesResponse | null>({
      queryKey: ['player-xt-zones', selectedPlayerId],
      queryFn: () => {
        if (!selectedPlayerId) return Promise.resolve(null);
        return playersApi.getXtZones(selectedPlayerId);
      },
      enabled: !!selectedPlayerId,
      staleTime: 10 * 60 * 1000,
    });

  return (
    <div className="space-y-5">
      {/* 1. Collective Club xT Quadrant & Table Panel */}
      <XtTeamOverviewPanel teams={teams} tournamentLabel={tournamentLabel} />

      {/* 2. Individual Player xT Leaderboard + 12x8 Pitch Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Column: Top 20 Players by xT */}
        <div className="lg:col-span-6 bg-white rounded-xl border border-slate-200/90 shadow-xs overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
            <div className="flex items-center gap-2">
              <Flame className="w-4 h-4 text-emerald-600" />
              <h3 className="text-sm font-bold text-slate-800">
                Líderes Individuales de Expected Threat (Top 20)
              </h3>
            </div>

            <div className="flex flex-wrap items-center gap-2">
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

              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="px-2.5 py-1 bg-white border border-slate-300 rounded-lg text-xs font-semibold text-slate-800 focus:outline-none focus:ring-1 focus:ring-navy"
              >
                {ROLE_FILTER_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="overflow-x-auto max-h-[540px] overflow-y-auto divide-y divide-slate-100">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="bg-slate-50/95 sticky top-0 z-10 border-b border-slate-200 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="py-2.5 pl-3.5 pr-1.5 text-center w-8">#</th>
                  <th className="py-2.5 px-2.5">Jugador</th>
                  <th className="py-2.5 px-2">Club</th>
                  <th className="py-2.5 px-2">Rol Táctico</th>
                  <th className="py-2.5 px-2 text-right">Min.</th>
                  <th className="py-2.5 pr-3.5 pl-2 text-right font-bold text-slate-700">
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
                ) : topPlayers.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-slate-400 italic">
                      No hay jugadores calificados para este filtro.
                    </td>
                  </tr>
                ) : (
                  topPlayers.map((player) => {
                    const isSelected = player.player_id === selectedPlayerId;
                    const numVal = Number(player.value || 0);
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
                        <td className="py-2.5 pl-3.5 pr-1.5 text-center font-mono text-slate-400 font-semibold">
                          {player.rank}
                        </td>
                        <td className="py-2.5 px-2.5 font-semibold text-slate-900">
                          {player.name}
                        </td>
                        <td className="py-2.5 px-2 text-slate-600 truncate max-w-[120px]">
                          {player.team_name}
                        </td>
                        <td className="py-2.5 px-2">
                          <span className="px-2 py-0.5 text-[10.5px] rounded-md bg-slate-100 text-slate-700 font-medium">
                            {player.role_group || player.position_group || '-'}
                          </span>
                        </td>
                        <td className="py-2.5 px-2 text-right font-mono text-slate-500">
                          {player.minutes_played ?? 0}
                        </td>
                        <td className="py-2.5 pr-3.5 pl-2 text-right font-mono font-bold text-emerald-700">
                          {numVal.toFixed(3)}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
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
