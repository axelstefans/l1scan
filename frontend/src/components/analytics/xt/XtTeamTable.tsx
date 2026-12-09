import React from 'react';
import { ArrowUpDown, Info } from 'lucide-react';
import { getTeamThemeColor } from '../../../utils/teams';

export type TeamSortKey =
  | 'xt_total_pg'
  | 'xt_pass_pg'
  | 'xt_carry_pg'
  | 'xt_net_pg'
  | 'xt_against_pg'
  | 'npxg_xt_pg';

export interface EnrichedTeamXt {
  team_id: number;
  name: string;
  short_name: string;
  tricode: string;
  primary_color: string | null;
  matches_played: number;
  xt_matches_played: number | null;
  xt_total_pos: number | null;
  xt_total_pg: number | null;
  xt_pass_pg: number | null;
  xt_carry_pg: number | null;
  xt_net_pg: number | null;
  xt_against_pg: number | null;
  npxg_xt_pg: number | null;
}

const fmtMetric = (val: number | null, decimals: number): string =>
  val !== null && Number.isFinite(val) ? val.toFixed(decimals) : '—';

export interface XtTeamTableProps {
  teams: EnrichedTeamXt[];
  sortKey: TeamSortKey;
  onSortClick: (key: TeamSortKey) => void;
  selectedTeamId: number | null;
  hoveredTeamId: number | null;
  onHoverTeam: (team: EnrichedTeamXt | null) => void;
  onToggleTeam: (teamId: number) => void;
}

const NETO_TOOLTIP_TEXT =
  'xT neto propio por partido: suma de ΔxT (destino − origen) en pases completados y conducciones del club, descontando acciones regresivas hacia zonas de menor amenaza. No resta pases fallados ni el xT concedido al rival.';

export const XtTeamTable: React.FC<XtTeamTableProps> = ({
  teams,
  sortKey,
  onSortClick,
  selectedTeamId,
  hoveredTeamId,
  onHoverTeam,
  onToggleTeam,
}) => {
  const cellEmphasis = (key: TeamSortKey) =>
    sortKey === key ? 'font-bold text-slate-900' : 'text-slate-700';

  let validRankCounter = 0;
  const rowRanks = teams.map((t) => {
    const val = t[sortKey];
    if (typeof val === 'number' && Number.isFinite(val)) {
      validRankCounter += 1;
      return validRankCounter;
    }
    return null;
  });

  return (
    <div className="lg:col-span-6 overflow-x-auto flex flex-col">
      <table className="w-full text-left text-[11px] border-collapse">
        <thead className="border-b border-slate-200 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
          <tr>
            <th className="py-2 pl-2 pr-1 text-center w-6">#</th>
            <th className="py-2 px-1.5">Club</th>
            <th
              onClick={() => onSortClick('xt_total_pg')}
              className={`py-2 px-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap ${
                sortKey === 'xt_total_pg' ? 'text-slate-900' : ''
              }`}
            >
              <span className="inline-flex items-center gap-0.5">
                xT/PJ <ArrowUpDown className="w-2.5 h-2.5" />
              </span>
            </th>
            <th
              onClick={() => onSortClick('xt_pass_pg')}
              className={`py-2 px-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap ${
                sortKey === 'xt_pass_pg' ? 'text-slate-900' : ''
              }`}
            >
              Pase/PJ
            </th>
            <th
              onClick={() => onSortClick('xt_carry_pg')}
              className={`py-2 px-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap ${
                sortKey === 'xt_carry_pg' ? 'text-slate-900' : ''
              }`}
            >
              Cond./PJ
            </th>
            <th
              onClick={() => onSortClick('xt_net_pg')}
              title={NETO_TOOLTIP_TEXT}
              className={`py-2 px-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap relative group ${
                sortKey === 'xt_net_pg' ? 'text-slate-900' : ''
              }`}
            >
              <span className="inline-flex items-center gap-0.5 border-b border-dotted border-slate-400">
                Neto/PJ
                <Info className="w-2.5 h-2.5 text-slate-400" />
              </span>
              <span
                role="tooltip"
                className="export-ignore pointer-events-none opacity-0 group-hover:opacity-100 transition-opacity duration-150 absolute right-0 top-full mt-1.5 z-30 w-64 p-2.5 rounded-lg bg-slate-900 text-white text-[10.5px] font-normal normal-case tracking-normal leading-relaxed text-left shadow-lg whitespace-normal"
              >
                {NETO_TOOLTIP_TEXT}
              </span>
            </th>
            <th
              onClick={() => onSortClick('xt_against_pg')}
              className={`py-2 px-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap ${
                sortKey === 'xt_against_pg' ? 'text-slate-900' : ''
              }`}
            >
              Contra/PJ
            </th>
            <th
              onClick={() => onSortClick('npxg_xt_pg')}
              className={`py-2 pr-2 pl-1.5 text-right cursor-pointer hover:text-slate-900 whitespace-nowrap ${
                sortKey === 'npxg_xt_pg' ? 'text-slate-900' : ''
              }`}
            >
              npxG/PJ
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {teams.map((t, idx) => {
            const isSelected = selectedTeamId === t.team_id;
            const isHovered = hoveredTeamId === t.team_id;
            const clubColor = getTeamThemeColor(t.name, t.primary_color, t.team_id);
            const hasPartialTracking =
              t.xt_matches_played !== null && t.xt_matches_played < t.matches_played;
            const trackingNotice = hasPartialTracking
              ? `${t.xt_matches_played} PJ con datos de tracking (de ${t.matches_played} PJ)`
              : undefined;

            return (
              <tr
                key={`xt-table-row-${t.team_id}`}
                onMouseEnter={() => onHoverTeam(t)}
                onMouseLeave={() => onHoverTeam(null)}
                onClick={() => onToggleTeam(t.team_id)}
                title={trackingNotice}
                className={`cursor-pointer transition-colors ${
                  isSelected
                    ? 'bg-slate-100/90'
                    : isHovered
                    ? 'bg-slate-50'
                    : 'hover:bg-slate-50/80'
                }`}
              >
                <td className="py-[5px] pl-2 pr-1 text-center font-mono text-slate-400 font-semibold">
                  {rowRanks[idx] !== null ? rowRanks[idx] : '—'}
                </td>
                <td className="py-[5px] px-1.5 whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <span
                      className="w-1.5 h-1.5 rounded-full shrink-0"
                      style={{ backgroundColor: clubColor }}
                    />
                    <span className="font-mono text-[10px] font-semibold text-slate-400 w-7 shrink-0">
                      {t.tricode}
                    </span>
                    <span className="font-semibold text-slate-800">{t.short_name}</span>
                    {hasPartialTracking && (
                      <span
                        className="text-[9.5px] font-mono text-slate-400"
                        title={trackingNotice}
                      >
                        *
                      </span>
                    )}
                  </span>
                </td>
                <td className={`py-[5px] px-1.5 text-right font-mono ${cellEmphasis('xt_total_pg')}`}>
                  {fmtMetric(t.xt_total_pg, 3)}
                </td>
                <td className={`py-[5px] px-1.5 text-right font-mono ${cellEmphasis('xt_pass_pg')}`}>
                  {fmtMetric(t.xt_pass_pg, 3)}
                </td>
                <td className={`py-[5px] px-1.5 text-right font-mono ${cellEmphasis('xt_carry_pg')}`}>
                  {fmtMetric(t.xt_carry_pg, 3)}
                </td>
                <td className={`py-[5px] px-1.5 text-right font-mono ${cellEmphasis('xt_net_pg')}`}>
                  {fmtMetric(t.xt_net_pg, 3)}
                </td>
                <td className={`py-[5px] px-1.5 text-right font-mono ${cellEmphasis('xt_against_pg')}`}>
                  {fmtMetric(t.xt_against_pg, 3)}
                </td>
                <td className={`py-[5px] pr-2 pl-1.5 text-right font-mono ${cellEmphasis('npxg_xt_pg')}`}>
                  {fmtMetric(t.npxg_xt_pg, 2)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

export default XtTeamTable;
