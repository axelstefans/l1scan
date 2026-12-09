import type {
  MostUsedXIResponse,
  TeamFlashscoreSummaryResponse,
  TeamPassNetworkResponse,
  TeamShotMapResponse,
} from '../../api';
import { formatNullableFixed, formatNullablePct, formatSignedFixed } from '../reportFormatters';
import type { ClubReportData, ShotMapReport, ShotMapTopShooter } from '../reportTypes';

/** Extracts pass network summary metrics from API response for report state. */
export function preparePassNetworkSummary(
  passNetworkData?: TeamPassNetworkResponse,
  formation = '4-2-3-1'
): ClubReportData['passNetwork'] {
  const edgeCount = passNetworkData?.edges?.length || 0;
  const passVolume =
    passNetworkData?.edges?.reduce((acc, e) => acc + (e.pass_count || 0), 0) ||
    passNetworkData?.nodes?.reduce((acc, n) => acc + (n.total_passes || 0), 0) ||
    0;

  return {
    formation,
    edgeCount,
    passVolume,
  };
}

/** Aggregates spatial shot map volume, xG efficiency, post-impact, and top shooters. */
export function prepareShotMapReport(
  matchesPlayed: number,
  shotData?: TeamShotMapResponse,
  mostUsedXIData?: MostUsedXIResponse,
  flashscoreSummary?: TeamFlashscoreSummaryResponse,
  perspective: 'for' | 'against' = 'for'
): ShotMapReport {
  const isAgainst = perspective === 'against';
  const rawShots = shotData?.shots || [];
  const totalShots = rawShots.length;
  const goals = rawShots.filter((s) => s.result === 'goal').length;
  const saved = rawShots.filter((s) => s.result === 'saved').length;
  const totalXg = Math.round(rawShots.reduce((acc, s) => acc + s.xg, 0) * 100) / 100;
  const xgPerShot = totalShots > 0 ? totalXg / totalShots : null;
  const shotsOnTarget = goals + saved;
  const onTargetPct = totalShots > 0 ? (shotsOnTarget / totalShots) * 100 : null;
  const xgDelta = Math.round((goals - totalXg) * 100) / 100;
  // FIFA penalty box bounds aligned with api/repositories/team_repo.py (83.5..100, 21.1..78.9)
  const inBoxCount = rawShots.filter((s) => s.x >= 83.5 && s.y >= 21.1 && s.y <= 78.9).length;
  const outBoxCount = totalShots - inBoxCount;
  const pctInBox = totalShots > 0 ? Math.round((inBoxCount / totalShots) * 100) : null;
  const pctOutBox = pctInBox != null ? 100 - pctInBox : null;
  const shotsPerMatch = matchesPlayed > 0 ? totalShots / matchesPlayed : null;

  // Only match own club's Most Used XI set-piece roles when perspective === 'for' (CL-01)
  const playerRolesByName = new Map<string, string[]>();
  if (!isAgainst && mostUsedXIData?.players) {
    for (const p of mostUsedXIData.players) {
      if (p.name && p.set_piece_roles && p.set_piece_roles.length > 0) {
        playerRolesByName.set(p.name.trim().toLowerCase(), p.set_piece_roles);
      }
    }
  }

  const shooterMap = new Map<string, { shots: number; xg: number; goals: number; roles: Set<string> }>();
  for (const s of rawShots) {
    const name = s.player_name || 'Desconocido';
    const curr = shooterMap.get(name) || { shots: 0, xg: 0, goals: 0, roles: new Set<string>() };
    curr.shots += 1;
    curr.xg += s.xg;
    if (s.result === 'goal') curr.goals += 1;
    if (s.situation === 'penalty') curr.roles.add('PEN');
    shooterMap.set(name, curr);
  }

  const roleOrder: Record<string, number> = { PEN: 1, FK: 2, COR: 3 };
  const topShooters: ShotMapTopShooter[] = Array.from(shooterMap.entries())
    .map(([name, d]) => {
      if (!isAgainst) {
        const normName = name.trim().toLowerCase();
        const rolesFromXI = playerRolesByName.get(normName) || [];
        rolesFromXI.forEach((r) => d.roles.add(r));

        if (rolesFromXI.length === 0) {
          for (const [xiName, xiRoles] of playerRolesByName.entries()) {
            if (xiName.includes(normName) || normName.includes(xiName)) {
              xiRoles.forEach((r) => d.roles.add(r));
            }
          }
        }
      }

      const roleList = Array.from(d.roles).sort((a, b) => (roleOrder[a] || 9) - (roleOrder[b] || 9));
      const tag = roleList.length > 0 ? ` (${roleList.join(', ')})` : '';
      return {
        name: `${name}${tag}`,
        shots: d.shots,
        goals: d.goals,
        xg: Math.round(d.xg * 100) / 100,
        roles: roleList,
      };
    })
    .sort((a, b) => b.xg - a.xg || b.shots - a.shots)
    .slice(0, 4);

  // Flashscore post-impact xGOT and big chances are offensive club metrics; omit in 'against' mode (CL-01)
  const hasFsMatches = !isAgainst && Boolean(flashscoreSummary && flashscoreSummary.matches_analyzed > 0);
  const pAll = flashscoreSummary?.periods?.ALL ?? null;

  const avgXgot = pAll?.avg_xgot ?? null;
  const avgXg = pAll?.avg_xg ?? null;
  const postImpact =
    hasFsMatches && pAll && (avgXgot != null || avgXg != null)
      ? {
          avgXgot,
          avgXg,
          deltaXgotXg: avgXgot != null && avgXg != null ? avgXgot - avgXg : null,
        }
      : undefined;

  const bigScored = pAll?.total_big_chances_scored ?? null;
  const bigMissed = pAll?.total_big_chances_missed ?? null;
  const bigTotal =
    pAll?.total_big_chances ??
    (bigScored != null && bigMissed != null ? bigScored + bigMissed : null);
  const bigConvPct =
    pAll?.big_chances_conversion_pct != null
      ? pAll.big_chances_conversion_pct
      : bigTotal != null && bigTotal > 0 && bigScored != null
      ? (bigScored * 100.0) / bigTotal
      : null;

  const bigChances =
    hasFsMatches && pAll && (bigScored != null || bigMissed != null || bigTotal != null)
      ? {
          scored: bigScored,
          missed: bigMissed,
          convPct: bigConvPct,
        }
      : undefined;

  return {
    totalShots,
    shotsPerMatch,
    goals,
    xgDelta,
    totalXg,
    xgPerShot,
    shotsOnTarget,
    onTargetPct,
    pctInBox,
    pctOutBox,
    inBoxCount,
    outBoxCount,
    topShooters,
    postImpact,
    bigChances,
  };
}

/** Builds Section 2 Markdown lines: Shots & Offensive/Defensive xG Efficiency. */
export function buildShotMapSectionLines(data: ClubReportData): string[] {
  const sm = data.shotMap;
  const isAgainst = data.perspective === 'against';
  const xgUnit = isAgainst ? 'xGA' : 'xG';

  const topShooterLines =
    sm.topShooters.length > 0
      ? sm.topShooters.map(
          (s, i) =>
            `  ${i + 1}. **${s.name}**: ${s.goals} goles | ${s.shots} remates | ${s.xg.toFixed(2)} ${xgUnit}`
        )
      : ['  - Sin rematadores registrados en la muestra activa.'];

  const postImpactLine = sm.postImpact
    ? `- **Calidad Post-Impacto:** ${formatNullableFixed(sm.postImpact.avgXgot, 2)} xGOT vs ${formatNullableFixed(sm.postImpact.avgXg, 2)} xG (${formatSignedFixed(sm.postImpact.deltaXgotXg, 2)} delta)`
    : null;

  const bigChancesLine = sm.bigChances
    ? `- **Grandes Ocasiones:** ${sm.bigChances.scored != null ? sm.bigChances.scored : '—'} convertidas / ${sm.bigChances.missed != null ? sm.bigChances.missed : '—'} falladas (${formatNullablePct(sm.bigChances.convPct, 1)} efectividad)`
    : null;

  const shotsPerMatchStr =
    sm.shotsPerMatch != null && Number.isFinite(sm.shotsPerMatch)
      ? `${sm.shotsPerMatch.toFixed(1)} / pj`
      : '—';
  const xgPerShotStr =
    sm.xgPerShot != null && Number.isFinite(sm.xgPerShot)
      ? `${sm.xgPerShot.toFixed(2)} ${xgUnit} / tiro`
      : '—';

  return [
    isAgainst
      ? '### 2. REMATES CONCEDIDOS & RESISTENCIA DEFENSIVA (xGA)'
      : '### 2. REMATES & EFICIENCIA OFENSIVA (xG)',
    `- **Volumen Total:** ${sm.totalShots} remates ${isAgainst ? 'concedidos' : 'analizados'} (${shotsPerMatchStr})`,
    `- **${isAgainst ? 'Goles Concedidos / Resistencia' : 'Goles / Conversión'}:** ${sm.goals} goles ${isAgainst ? 'concedidos' : 'anotados'} (${formatSignedFixed(sm.xgDelta, 2)} vs ${xgUnit})`,
    `- **Peligro Esperado (${xgUnit}):** ${sm.totalXg.toFixed(2)} ${xgUnit} acumulados`,
    `- **Calidad Media por Disparo:** ${xgPerShotStr}`,
    ...(postImpactLine ? [postImpactLine] : []),
    ...(bigChancesLine ? [bigChancesLine] : []),
    `- **Efectividad a Puerta:** ${formatNullablePct(sm.onTargetPct, 1)} (${sm.shotsOnTarget} disparos entre los tres palos)`,
    `- **Distribución Espacial:** ${formatNullablePct(sm.pctInBox)} dentro del área (${sm.inBoxCount}) | ${formatNullablePct(sm.pctOutBox)} fuera del área (${sm.outBoxCount})`,
    `- **${isAgainst ? 'Top Rematadores Rivales' : 'Top Finalizadores'}:**`,
    ...topShooterLines,
  ];
}
