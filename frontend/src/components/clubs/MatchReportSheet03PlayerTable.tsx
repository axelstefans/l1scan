import React from 'react';
import { PlayerMatchPerformance } from '../../services/api';

interface MatchReportSheet03PlayerTableProps {
  teamName: string;
  isHome: boolean;
  teamColor: string;
  crestUrl?: string | null;
  players: PlayerMatchPerformance[];
  isEs: boolean;
}

export const MatchReportSheet03PlayerTable: React.FC<MatchReportSheet03PlayerTableProps> = ({
  teamName,
  isHome,
  teamColor,
  crestUrl,
  players,
  isEs,
}) => {
  const starters = players.filter((p) => !p.was_substitute);
  const subs = players.filter((p) => p.was_substitute && p.minutes_played > 0);

  const renderPlayerRow = (p: PlayerMatchPerformance, isSub: boolean = false) => {
    const pComp =
      p.passes_completed != null && Number.isFinite(p.passes_completed) ? p.passes_completed : null;
    const pTot =
      p.passes_total != null && Number.isFinite(p.passes_total) ? p.passes_total : null;
    const rawPct =
      p.accurate_passes_pct != null && Number.isFinite(p.accurate_passes_pct)
        ? p.accurate_passes_pct
        : null;
    const passPct =
      rawPct != null
        ? Math.round(rawPct)
        : pTot != null && pTot > 0 && pComp != null
        ? Math.round((pComp * 100) / pTot)
        : null;

    const subMinuteDisplay =
      p.subbed_in_minute != null && Number.isFinite(p.subbed_in_minute)
        ? p.subbed_in_extra_minute != null &&
          Number.isFinite(p.subbed_in_extra_minute) &&
          p.subbed_in_extra_minute > 0
          ? `${p.subbed_in_minute}+${p.subbed_in_extra_minute}'`
          : `${p.subbed_in_minute}'`
        : null;

    const subCaption =
      subMinuteDisplay != null && p.replaced_player_name
        ? `↳ ${subMinuteDisplay} ${isEs ? 'por' : 'for'} ${p.replaced_player_name}`
        : subMinuteDisplay != null
        ? `↳ ${isEs ? 'Entró' : 'In'} ${subMinuteDisplay}`
        : p.replaced_player_name
        ? `↳ ${isEs ? 'por' : 'for'} ${p.replaced_player_name}`
        : null;

    const foulsValid = p.fouls != null && Number.isFinite(p.fouls);
    const wasFouledValid = p.was_fouled != null && Number.isFinite(p.was_fouled);
    const foulsDisplay =
      !foulsValid && !wasFouledValid
        ? '—'
        : `${foulsValid ? p.fouls : '—'}/${wasFouledValid ? p.was_fouled : '—'}`;

    const recValid = p.recoveries != null && Number.isFinite(p.recoveries);
    const tklValid = p.tackles != null && Number.isFinite(p.tackles);
    const recTklDisplay =
      !recValid && !tklValid
        ? '—'
        : `${recValid ? p.recoveries : '—'}/${tklValid ? p.tackles : '—'}`;

    let passesDisplay = '—';
    if (pTot != null && pTot > 0 && pComp != null && pComp > 0) {
      passesDisplay = passPct != null ? `${pComp} (${passPct}%)` : `${pComp}`;
    } else if (pTot != null && pTot > 0 && pComp === 0) {
      passesDisplay =
        passPct != null && passPct > 0
          ? `${Math.max(1, Math.round((pTot * passPct) / 100))} (${passPct}%)`
          : '0 (0%)';
    } else if (pComp != null && pComp > 0) {
      passesDisplay = passPct != null && passPct > 0 ? `${pComp} (${passPct}%)` : `${pComp}`;
    } else if (passPct != null && passPct > 0) {
      passesDisplay = `${passPct}%`;
    } else if (rawPct === 0) {
      passesDisplay = '0 (0%)';
    }

    return (
      <tr key={p.player_id} className="border-b border-slate-100 hover:bg-slate-50/50 transition-colors">
        <td className="py-1 px-1 font-mono text-[10px] text-slate-400 text-center w-6 shrink-0">
          {p.jersey_number != null ? p.jersey_number : '—'}
        </td>
        <td className="py-1 px-1.5 text-left">
          <div className="font-semibold text-slate-800 text-xs truncate max-w-[110px]" title={p.name || undefined}>
            {p.name || '—'}
          </div>
          {isSub && subCaption && (
            <div className="text-[9px] font-mono text-slate-400 leading-tight">
              {subCaption}
            </div>
          )}
        </td>
        <td className="py-1 px-1 font-mono text-[10px] text-slate-500 uppercase text-center w-8">
          {p.position || '—'}
        </td>
        <td className="py-1 px-1 font-mono text-[10px] text-slate-600 text-center w-8">
          {p.minutes_played != null && Number.isFinite(p.minutes_played) ? `${p.minutes_played}'` : '—'}
        </td>
        <td className="py-1 px-1 font-mono text-xs font-bold text-slate-800 text-center w-9">
          {p.sofascore_rating != null && Number.isFinite(p.sofascore_rating)
            ? p.sofascore_rating.toFixed(1)
            : '—'}
        </td>
        <td className="py-1 px-1 font-mono text-xs font-bold text-center w-6">
          <span className={p.goals != null && p.goals > 0 ? 'text-emerald-600' : 'text-slate-300'}>
            {p.goals != null && Number.isFinite(p.goals) ? p.goals : '—'}
          </span>
        </td>
        <td className="py-1 px-1 font-mono text-xs font-bold text-center w-6">
          <span className={p.assists != null && p.assists > 0 ? 'text-sky-600' : 'text-slate-300'}>
            {p.assists != null && Number.isFinite(p.assists) ? p.assists : '—'}
          </span>
        </td>
        <td className="py-1 px-1 font-mono text-[11px] text-slate-700 text-right w-10">
          {p.calculated_xg != null && Number.isFinite(p.calculated_xg)
            ? p.calculated_xg.toFixed(2)
            : '—'}
        </td>
        <td className="py-1 px-1 font-mono text-[10px] text-slate-600 text-center w-14">
          {passesDisplay}
        </td>
        <td className="py-1 px-1 font-mono text-[10px] text-slate-600 text-center w-12">
          {recTklDisplay}
        </td>
        <td className="py-1 px-1 font-mono text-[10px] text-slate-600 text-center w-11">
          {foulsDisplay}
        </td>
      </tr>
    );
  };

  return (
    <div className="flex flex-col">
      {/* Encabezado del Equipo */}
      <div className="border-b-2 border-slate-900 pb-1.5 mb-2.5 flex items-center justify-between">
        <div className="flex items-center gap-2">
          {crestUrl && (
            <img
              src={crestUrl}
              alt={teamName}
              onError={(e) => {
                e.currentTarget.style.display = 'none';
              }}
              className="w-4 h-4 object-contain"
            />
          )}
          <span className="w-2 h-2 rounded-full inline-block" style={{ backgroundColor: teamColor }} />
          <h3 className="text-xs font-extrabold font-mono tracking-wider text-slate-900 uppercase truncate max-w-[280px]">
            {teamName} ({isHome ? (isEs ? 'LOCAL' : 'HOME') : isEs ? 'VISITANTE' : 'AWAY'})
          </h3>
        </div>
        <span className="text-[10px] font-mono text-slate-400 uppercase">
          {players.length} {isEs ? 'JUGADORES' : 'PLAYERS'}
        </span>
      </div>

      {/* Subsección Titulares */}
      <div className="mb-4">
        <div className="text-[10px] font-mono font-bold tracking-wider text-slate-500 uppercase bg-slate-100 px-2 py-0.5 mb-1 rounded-sm">
          {isEs ? 'TITULARES' : 'STARTERS'} ({starters.length})
        </div>
        <table className="w-full border-collapse">
          <thead>
            <tr className="border-b border-slate-200 text-[9px] font-mono font-bold text-slate-400 uppercase">
              <th className="py-1 px-1 text-center w-6">DOR</th>
              <th className="py-1 px-1.5 text-left">{isEs ? 'JUGADOR' : 'PLAYER'}</th>
              <th className="py-1 px-1 text-center w-8">POS</th>
              <th className="py-1 px-1 text-center w-8">MIN</th>
              <th className="py-1 px-1 text-center w-9">RAT</th>
              <th className="py-1 px-1 text-center w-6">G</th>
              <th className="py-1 px-1 text-center w-6">A</th>
              <th className="py-1 px-1 text-right w-10">xG</th>
              <th className="py-1 px-1 text-center w-14">{isEs ? 'PASES' : 'PASS'}</th>
              <th className="py-1 px-1 text-center w-12">REC/ENT</th>
              <th className="py-1 px-1 text-center w-11">{isEs ? 'FAL/REC' : 'FC/FR'}</th>
            </tr>
          </thead>
          <tbody>{starters.map((p) => renderPlayerRow(p, false))}</tbody>
        </table>
      </div>

      {/* Subsección Suplentes con Minutos */}
      <div>
        <div className="text-[10px] font-mono font-bold tracking-wider text-slate-500 uppercase bg-slate-100 px-2 py-0.5 mb-1 rounded-sm">
          {isEs ? 'SUPLENTES CON MINUTOS' : 'SUBSTITUTES USED'} ({subs.length})
        </div>
        {subs.length === 0 ? (
          <div className="text-[10px] font-mono text-slate-400 italic py-2 px-2">
            {isEs ? 'Sin sustituciones con minutos registrados' : 'No substitutes used'}
          </div>
        ) : (
          <table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-slate-200 text-[9px] font-mono font-bold text-slate-400 uppercase">
                <th className="py-1 px-1 text-center w-6">DOR</th>
                <th className="py-1 px-1.5 text-left">{isEs ? 'JUGADOR' : 'PLAYER'}</th>
                <th className="py-1 px-1 text-center w-8">POS</th>
                <th className="py-1 px-1 text-center w-8">MIN</th>
                <th className="py-1 px-1 text-center w-9">RAT</th>
                <th className="py-1 px-1 text-center w-6">G</th>
                <th className="py-1 px-1 text-center w-6">A</th>
                <th className="py-1 px-1 text-right w-10">xG</th>
                <th className="py-1 px-1 text-center w-14">{isEs ? 'PASES' : 'PASS'}</th>
                <th className="py-1 px-1 text-center w-12">REC/ENT</th>
                <th className="py-1 px-1 text-center w-11">{isEs ? 'FAL/REC' : 'FC/FR'}</th>
              </tr>
            </thead>
            <tbody>{subs.map((p) => renderPlayerRow(p, true))}</tbody>
          </table>
        )}
      </div>
    </div>
  );
};

export default MatchReportSheet03PlayerTable;
