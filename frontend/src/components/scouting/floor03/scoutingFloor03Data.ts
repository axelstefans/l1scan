import type {
  PlayerProfile,
  PlayerSeasonStats,
  PlayerRankingEntry,
  SimilarPlayer,
  PlayerDefendingStats,
} from '../../../services/api';
import type { GoalkeeperProfile } from '../gk/gkTypes';
import type { ScoutingTranslations } from '../../../i18n/scoutingReport';
import type {
  BeeswarmPoint,
  BeeswarmTick,
  BeeswarmStripData,
  ScatterPoint,
} from './scoutingFloor03Utils';
import {
  VOLUME_STAT_KEYS,
  TOP_6_CLUBS,
  LIMA_CLUBS,
  ALTITUDE_CLUBS,
  PHOTO_PEERS_COUNT,
} from '../scoutingConstants';
import {
  GK_FLOOR03_MIN_MINUTES,
  GK_VOLUME_STAT_KEYS,
  isInvertedFloor03Metric,
  resolveFloor03CohortScope,
  resolveFloor03MetricLabel,
} from '../gk/gkFloor03Config';
import {
  calculateAge,
  resolvePlayerAge,
  hexToRgb,
  generateNiceTicks,
  formatScatterTickLabel,
} from '../../../utils/scoutingUtils';

const SCATTER_PLOT_LEFT = 36;
const SCATTER_PLOT_TOP = 14;
const SCATTER_PLOT_WIDTH = 308;
const SCATTER_PLOT_HEIGHT = 222;
const SCATTER_PLOT_BOTTOM = SCATTER_PLOT_TOP + SCATTER_PLOT_HEIGHT; // 236

export interface DefendingGridResult {
  defendingGrid: number[][];
  totalDefendingActions: number;
  tacklesCount: number;
  recoveriesCount: number;
  aerialCount: number | null;
}

const toFiniteNumber = (val: unknown): number | null => {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  return Number.isFinite(num) ? num : null;
};

const normalizeTeamName = (name?: string | null): string =>
  typeof name === 'string' && name.trim().length > 0 ? name.trim() : '—';

const normalizeTeamKey = (name?: string | null): string =>
  typeof name === 'string' ? name.trim().toLowerCase() : '';

const isGoalkeeperItem = (
  positionGroup?: string | null,
  position?: string | null
): boolean => {
  if (positionGroup === 'Goalkeeper') return true;
  const posUpper = (position || '').trim().toUpperCase();
  return posUpper === 'G' || posUpper === 'GK';
};

const computePer90 = (raw: number | null, minutes: number | null): number | null => {
  if (raw === null || minutes === null || minutes <= 0) return null;
  return (raw / Math.max(minutes, 90)) * 90;
};

const resolveTargetFallbackMetricValue = (
  metricKey: string,
  seasonStats: PlayerSeasonStats,
  gkProfile?: GoalkeeperProfile | null
): number | null => {
  const minutes = toFiniteNumber(seasonStats.minutes_played);
  if (minutes === null || minutes <= 0) return null;

  const validGkProfile =
    gkProfile && gkProfile.meta?.player_id === seasonStats.player_id ? gkProfile : null;
  const gkTargetCohort =
    validGkProfile?.gk_cohort?.find(
      (entry) => entry.is_target || entry.player_id === seasonStats.player_id
    ) ?? null;

  if (metricKey === 'xgot_faced_p90') {
    return toFiniteNumber(
      validGkProfile?.shots_faced?.summary?.xgot_faced_p90 ?? gkTargetCohort?.xgot_faced_p90
    );
  }
  if (metricKey === 'goals_prevented_p90') {
    return toFiniteNumber(
      validGkProfile?.shots_faced?.summary?.goals_prevented_p90 ??
        gkTargetCohort?.goals_prevented_p90
    );
  }

  const rawSeasonVal = toFiniteNumber(
    (seasonStats as unknown as Record<string, unknown>)[metricKey]
  );

  if (VOLUME_STAT_KEYS.has(metricKey) || GK_VOLUME_STAT_KEYS.has(metricKey)) {
    const per90 = computePer90(rawSeasonVal, minutes);
    if (per90 !== null) return per90;
    if (validGkProfile) {
      if (metricKey === 'saves') return toFiniteNumber(gkTargetCohort?.saves_p90);
      if (metricKey === 'high_claims') {
        return toFiniteNumber(validGkProfile.pillars?.command_aerial?.high_claims_p90);
      }
      if (metricKey === 'punches') {
        return toFiniteNumber(validGkProfile.pillars?.command_aerial?.punches_p90);
      }
      if (metricKey === 'runs_out') {
        return toFiniteNumber(validGkProfile.pillars?.sweeping?.runs_out_p90);
      }
    }
    return null;
  }

  if (rawSeasonVal !== null) return rawSeasonVal;

  if (validGkProfile) {
    if (metricKey === 'save_pct') {
      return toFiniteNumber(
        validGkProfile.shots_faced?.summary?.save_pct ??
          validGkProfile.pillars?.shot_stopping?.save_pct
      );
    }
    if (metricKey === 'goals_conceded_p90') {
      return toFiniteNumber(validGkProfile.pillars?.shot_stopping?.goals_conceded_p90);
    }
    if (metricKey === 'clean_sheets_rate') {
      return toFiniteNumber(validGkProfile.pillars?.shot_stopping?.clean_sheets_pct);
    }
    if (metricKey === 'accurate_passes_percentage') {
      return toFiniteNumber(validGkProfile.pillars?.distribution?.pass_accuracy_pct);
    }
    if (metricKey === 'accurate_long_balls_percentage') {
      return toFiniteNumber(validGkProfile.pillars?.distribution?.long_balls_pct);
    }
    if (metricKey === 'xt_pass_pos_p90') {
      return toFiniteNumber(validGkProfile.pillars?.distribution?.xt_pass_p90);
    }
  }

  return null;
};

export function computeDefendingGrid(
  defendingData?: PlayerDefendingStats | null,
  seasonStats?: PlayerSeasonStats | null
): DefendingGridResult {
  const defensiveActionsList =
    defendingData?.defensive_actions?.filter((a) => a.x != null && a.y != null) || [];

  const numDefCols = 5;
  const numDefRows = 6;
  const rawGrid = Array.from({ length: numDefRows }, () => Array(numDefCols).fill(0));

  defensiveActionsList.forEach((action) => {
    if (action.x != null && action.y != null) {
      // Invert lateral coordinate: raw_y = 100 is left flank -> column 0
      const col = Math.min(
        numDefCols - 1,
        Math.max(0, Math.floor(((100 - action.y) / 100) * numDefCols))
      );
      // Longitudinal: raw_x = 0 is defensive goal at bottom (row 5), 100 is attacking goal at top (row 0)
      const row = Math.min(
        numDefRows - 1,
        Math.max(0, Math.floor(((100 - action.x) / 100) * numDefRows))
      );
      rawGrid[row][col]++;
    }
  });

  const minutes = toFiniteNumber(seasonStats?.minutes_played);
  const denom = minutes !== null && minutes > 0 ? Math.max(minutes, 90) : null;
  const grid =
    denom !== null
      ? rawGrid.map((row) => row.map((count) => (count > 0 ? (count / denom) * 90 : 0)))
      : Array.from({ length: numDefRows }, () => Array(numDefCols).fill(0));

  const totalDefendingActions = defensiveActionsList.length;
  const tacklesCount = defensiveActionsList.filter((a) => a.action_type === 'tackle').length;
  const recoveriesCount = defensiveActionsList.filter((a) => a.action_type === 'ball-recovery').length;
  const aerialCount = toFiniteNumber(seasonStats?.aerial_duels_won);

  return {
    defendingGrid: grid,
    totalDefendingActions,
    tacklesCount,
    recoveriesCount,
    aerialCount,
  };
}

export function getDefendingCellFillColor(per90: number, clubThemeColor: string): string {
  if (per90 <= 0) return 'transparent';
  const { r, g, b } = hexToRgb(clubThemeColor);
  let alpha = 0.18;
  if (per90 >= 1.2) alpha = 0.95;
  else if (per90 >= 0.8) alpha = 0.75;
  else if (per90 >= 0.45) alpha = 0.5;
  else if (per90 >= 0.2) alpha = 0.32;

  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export interface Floor03CohortFilterContext {
  playerId: number;
  profile: PlayerProfile | undefined;
  seasonStats: PlayerSeasonStats | undefined;
  gkProfile?: GoalkeeperProfile | null;
  similarPlayers: SimilarPlayer[] | undefined;
  similarPlayersMap: Map<number, SimilarPlayer>;
  selectedPositionGroup: string;
  targetRoleGroup: string | null;
  playerPositionGroup: string | null;
  excludedTeamNames: Set<string>;
  minAge: number;
  maxAge: number;
  benchmarkMode: 'all' | 'own' | 'target';
  targetGroup: string;
  minMinutesThreshold?: number;
  t: ScoutingTranslations;
}

export interface BuildScatterPlotDataParams extends Floor03CohortFilterContext {
  xRankings: PlayerRankingEntry[] | undefined;
  yRankings: PlayerRankingEntry[] | undefined;
  scatterMetricX: string;
  scatterMetricY: string;
}

export interface ScatterPlotProcessedResult {
  rawScatterPoints: Omit<ScatterPoint, 'svgX' | 'svgY'>[];
  cohortCount: number;
  points: ScatterPoint[];
  peerPoints: ScatterPoint[];
  targetPoint: ScatterPoint | null;
  topOutliers: ScatterPoint[];
  highlightedPeerPoints: ScatterPoint[];
  backgroundPeerPoints: ScatterPoint[];
  minX: number;
  maxX: number;
  medianX: number;
  minY: number;
  maxY: number;
  medianY: number;
  medSvgX: number;
  medSvgY: number;
  xTicks: number[];
  yTicks: number[];
  xStep: number;
  yStep: number;
  invertedX?: boolean;
  invertedY?: boolean;
  metricXKey: string;
  metricYKey: string;
  metricXLabel: string;
  metricYLabel: string;
}

export function buildScatterPlotData(
  params: BuildScatterPlotDataParams
): ScatterPlotProcessedResult {
  const {
    xRankings,
    yRankings,
    scatterMetricX,
    scatterMetricY,
    playerId,
    profile,
    seasonStats,
    gkProfile,
    similarPlayers,
    similarPlayersMap,
    selectedPositionGroup,
    targetRoleGroup,
    playerPositionGroup,
    excludedTeamNames,
    minAge,
    maxAge,
    benchmarkMode,
    targetGroup,
    t,
  } = params;

  const metricXLabel = resolveFloor03MetricLabel(scatterMetricX, t);
  const metricYLabel = resolveFloor03MetricLabel(scatterMetricY, t);
  const cohortScope = resolveFloor03CohortScope({
    isGoalkeeper: playerPositionGroup === 'Goalkeeper',
    playerPositionGroup,
    targetRoleGroup,
    selectedPositionGroup,
  });
  const isGkMode = cohortScope.mode === 'gk';
  const minMinutesThreshold = params.minMinutesThreshold ?? (isGkMode ? GK_FLOOR03_MIN_MINUTES : 300);
  const invertedX = isInvertedFloor03Metric(scatterMetricX);
  const invertedY = isInvertedFloor03Metric(scatterMetricY);

  const yMap = new Map<number, { val: number; entry: PlayerRankingEntry }>();
  if (yRankings) {
    yRankings.forEach((item) => {
      const num = toFiniteNumber(item.value);
      if (num !== null) {
        yMap.set(item.player_id, { val: num, entry: item });
      }
    });
  }

  const cohortScatterPoints: Omit<ScatterPoint, 'svgX' | 'svgY'>[] = [];
  let injectedTargetScatter: Omit<ScatterPoint, 'svgX' | 'svgY'> | null = null;

  if (xRankings && yRankings) {
    xRankings.forEach((itemX) => {
      const xVal = toFiniteNumber(itemX.value);
      const yObj = yMap.get(itemX.player_id);
      if (xVal === null || !yObj) return;

      const yVal = yObj.val;
      const minutes = itemX.minutes_played ?? yObj.entry.minutes_played ?? 0;
      if (minutes < minMinutesThreshold) return;

      const posGroup = itemX.position_group || yObj.entry.position_group;
      const itemPos = itemX.position || yObj.entry.position;
      const itemRole = itemX.role_group ?? yObj.entry.role_group ?? null;

      if (cohortScope.mode === 'gk') {
        if (posGroup && posGroup !== 'Goalkeeper') return;
      } else if (cohortScope.mode === 'all') {
        if (isGoalkeeperItem(posGroup, itemPos)) return;
      } else if (cohortScope.mode === 'role') {
        if (itemRole !== cohortScope.rankingRoleGroupParam) return;
      } else if (cohortScope.mode === 'position_group') {
        if (cohortScope.rankingPosGroupParam && posGroup && posGroup !== cohortScope.rankingPosGroupParam) {
          return;
        }
      }

      const isTarget = itemX.player_id === playerId;
      const simMatch = similarPlayersMap.get(itemX.player_id);
      const computedAge =
        isTarget && profile
          ? calculateAge(profile.date_of_birth)
          : resolvePlayerAge(itemX) ?? resolvePlayerAge(yObj.entry) ?? resolvePlayerAge(simMatch);

      if (!isTarget) {
        const teamLower = normalizeTeamKey(itemX.team_name ?? yObj.entry.team_name);

        if (teamLower && excludedTeamNames.has(teamLower)) return;
        if (computedAge !== null && (computedAge < minAge || computedAge > maxAge)) return;

        if (benchmarkMode === 'own') {
          const myTeam = normalizeTeamKey(profile?.team?.name);
          if (!myTeam || !teamLower || teamLower !== myTeam) return;
        } else if (benchmarkMode === 'target') {
          if (targetGroup === 'top6' && !TOP_6_CLUBS.has(teamLower)) return;
          if (targetGroup === 'lima' && !LIMA_CLUBS.has(teamLower)) return;
          if (targetGroup === 'altitude' && !ALTITUDE_CLUBS.has(teamLower)) return;
          if (targetGroup === 'provincial' && (!teamLower || LIMA_CLUBS.has(teamLower))) return;
        }
      }

      cohortScatterPoints.push({
        player_id: itemX.player_id,
        name: itemX.name,
        team_name: normalizeTeamName(itemX.team_name ?? yObj.entry.team_name),
        position: itemPos,
        position_group: posGroup,
        minutes_played: minutes,
        x: xVal,
        y: yVal,
        isTarget,
        age: computedAge,
      });
    });

    const targetInList = cohortScatterPoints.some((p) => p.player_id === playerId);
    if (!targetInList && profile && seasonStats && profile.player_id === playerId && seasonStats.player_id === playerId) {
      const min = toFiniteNumber(seasonStats.minutes_played);
      const rawX = resolveTargetFallbackMetricValue(scatterMetricX, seasonStats, gkProfile);
      const rawY = resolveTargetFallbackMetricValue(scatterMetricY, seasonStats, gkProfile);
      if (min !== null && min > 0 && rawX !== null && rawY !== null) {
        injectedTargetScatter = {
          player_id: playerId,
          name: profile.name,
          team_name: normalizeTeamName(profile.team?.name),
          position: profile.position,
          position_group: profile.position_group,
          minutes_played: min,
          x: rawX,
          y: rawY,
          isTarget: true,
          age: calculateAge(profile.date_of_birth),
        };
      }
    }
  }

  const rawScatterPoints = injectedTargetScatter
    ? [...cohortScatterPoints, injectedTargetScatter]
    : cohortScatterPoints;
  const statsSourcePoints = cohortScatterPoints.length > 0 ? cohortScatterPoints : rawScatterPoints;

  let points: ScatterPoint[] = [];
  let peerPoints: ScatterPoint[] = [];
  let targetPoint: ScatterPoint | null = null;
  let topOutliers: ScatterPoint[] = [];
  let minX = 0;
  let maxX = 100;
  let medianX = 50;
  let minY = 0;
  let maxY = 100;
  let medianY = 50;
  let medSvgX = 190;
  let medSvgY = 125;

  if (statsSourcePoints.length > 0) {
    const xVals = statsSourcePoints.map((p) => p.x).sort((a, b) => a - b);
    const yVals = statsSourcePoints.map((p) => p.y).sort((a, b) => a - b);

    const getMedian = (sorted: number[]) => {
      const mid = Math.floor(sorted.length / 2);
      return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
    };

    minX = xVals[0];
    maxX = xVals[xVals.length - 1];
    minY = yVals[0];
    maxY = yVals[yVals.length - 1];

    if (minX === maxX) {
      minX -= 1;
      maxX += 1;
    }
    if (minY === maxY) {
      minY -= 1;
      maxY += 1;
    }

    const padX = (maxX - minX) * 0.08;
    const padY = (maxY - minY) * 0.08;
    minX = minX >= 0 ? Math.max(0, minX - padX) : minX - padX;
    maxX += padX;
    minY = minY >= 0 ? Math.max(0, minY - padY) : minY - padY;
    maxY += padY;

    medianX = getMedian(xVals);
    medianY = getMedian(yVals);

    const mapSvgX = (val: number) => {
      const norm = invertedX
        ? (maxX - val) / (maxX - minX || 1)
        : (val - minX) / (maxX - minX || 1);
      return SCATTER_PLOT_LEFT + norm * SCATTER_PLOT_WIDTH;
    };
    const mapSvgY = (val: number) => {
      const norm = invertedY
        ? (maxY - val) / (maxY - minY || 1)
        : (val - minY) / (maxY - minY || 1);
      return SCATTER_PLOT_BOTTOM - norm * SCATTER_PLOT_HEIGHT;
    };

    points = rawScatterPoints.map((p) => ({
      ...p,
      svgX: mapSvgX(p.x),
      svgY: mapSvgY(p.y),
    }));

    peerPoints = points.filter((p) => !p.isTarget);
    targetPoint = points.find((p) => p.isTarget) || null;
    medSvgX = mapSvgX(medianX);
    medSvgY = mapSvgY(medianY);

    topOutliers = peerPoints
      .filter((p) => (invertedX ? p.x < medianX : p.x > medianX) && (invertedY ? p.y < medianY : p.y > medianY))
      .sort((a, b) => {
        const dxA = invertedX ? (medianX - a.x) / (medianX - minX || 1) : (a.x - medianX) / (maxX - medianX || 1);
        const dyA = invertedY ? (medianY - a.y) / (medianY - minY || 1) : (a.y - medianY) / (maxY - medianY || 1);
        const dxB = invertedX ? (medianX - b.x) / (medianX - minX || 1) : (b.x - medianX) / (maxX - medianX || 1);
        const dyB = invertedY ? (medianY - b.y) / (medianY - minY || 1) : (b.y - medianY) / (maxY - medianY || 1);
        return dxB + dyB - (dxA + dyA);
      })
      .slice(0, 3);
  }

  const highlightedPeerPoints: ScatterPoint[] = [];
  const usedIds = new Set<number>();

  if (similarPlayers && similarPlayers.length > 0) {
    for (const sp of similarPlayers) {
      if (highlightedPeerPoints.length >= PHOTO_PEERS_COUNT) break;
      const found = peerPoints.find((p) => p.player_id === sp.player_id);
      if (found && !usedIds.has(found.player_id)) {
        usedIds.add(found.player_id);
        highlightedPeerPoints.push(found);
      }
    }
  }

  if (highlightedPeerPoints.length < PHOTO_PEERS_COUNT) {
    for (const out of topOutliers) {
      if (highlightedPeerPoints.length >= PHOTO_PEERS_COUNT) break;
      if (!usedIds.has(out.player_id)) {
        usedIds.add(out.player_id);
        highlightedPeerPoints.push(out);
      }
    }
  }

  const highlightedIds = new Set(highlightedPeerPoints.map((p) => p.player_id));
  const backgroundPeerPoints = peerPoints.filter((p) => !highlightedIds.has(p.player_id));

  const xTicks = generateNiceTicks(minX, maxX, 5).filter(
    (tick) => tick >= minX - 1e-6 && tick <= maxX + 1e-6
  );
  const yTicks = generateNiceTicks(minY, maxY, 5).filter(
    (tick) => tick >= minY - 1e-6 && tick <= maxY + 1e-6
  );

  const xStep = xTicks.length >= 2 ? Math.abs(xTicks[1] - xTicks[0]) : 1;
  const yStep = yTicks.length >= 2 ? Math.abs(yTicks[1] - yTicks[0]) : 1;

  return {
    rawScatterPoints,
    cohortCount: cohortScatterPoints.length,
    points,
    peerPoints,
    targetPoint,
    topOutliers,
    highlightedPeerPoints,
    backgroundPeerPoints,
    minX,
    maxX,
    medianX,
    minY,
    maxY,
    medianY,
    medSvgX,
    medSvgY,
    xTicks,
    yTicks,
    xStep,
    yStep,
    invertedX,
    invertedY,
    metricXKey: scatterMetricX,
    metricYKey: scatterMetricY,
    metricXLabel,
    metricYLabel,
  };
}

export function computeBeeswarmStrip(
  metricKey: string,
  rankings: PlayerRankingEntry[] | undefined,
  ctx: Floor03CohortFilterContext,
  opts?: { calibrated?: boolean }
): BeeswarmStripData {
  const {
    playerId,
    profile,
    seasonStats,
    gkProfile,
    similarPlayersMap,
    selectedPositionGroup,
    targetRoleGroup,
    playerPositionGroup,
    excludedTeamNames,
    minAge,
    maxAge,
    benchmarkMode,
    targetGroup,
    t,
  } = ctx;

  const isCalibrated = opts?.calibrated ?? false;
  const isInverted = isInvertedFloor03Metric(metricKey);
  const cohortScope = resolveFloor03CohortScope({
    isGoalkeeper: playerPositionGroup === 'Goalkeeper',
    playerPositionGroup,
    targetRoleGroup,
    selectedPositionGroup,
  });
  const isGkMode = cohortScope.mode === 'gk';
  const minMinutesThreshold = ctx.minMinutesThreshold ?? (isGkMode ? GK_FLOOR03_MIN_MINUTES : 300);
  const label = resolveFloor03MetricLabel(metricKey, t);

  if (!rankings || rankings.length === 0) {
    return {
      key: metricKey,
      label,
      minVal: 0,
      maxVal: 100,
      medianVal: 50,
      p25Val: 25,
      p75Val: 75,
      targetVal: null,
      percentile: null,
      points: [],
      targetPoint: null,
      calibrated: isCalibrated,
      inverted: isInverted,
    };
  }

  type RawBeeswarmEntry = {
    player_id: number;
    name: string;
    team_name: string;
    position?: string | null;
    position_group?: string | null;
    minutes_played?: number | null;
    age?: number | null;
    val: number;
    isTarget: boolean;
  };

  const cohortPoints: RawBeeswarmEntry[] = [];
  let injectedTargetPoint: RawBeeswarmEntry | null = null;

  rankings.forEach((item) => {
    const val = toFiniteNumber(item.value);
    if (val === null) return;
    const minutes = item.minutes_played ?? 0;
    if (minutes < minMinutesThreshold) return;

    const isTarget = item.player_id === playerId;
    const simMatch = similarPlayersMap.get(item.player_id);
    const computedAge =
      isTarget && profile
        ? calculateAge(profile.date_of_birth)
        : resolvePlayerAge(item) ?? resolvePlayerAge(simMatch);

    if (cohortScope.mode === 'gk') {
      if (item.position_group && item.position_group !== 'Goalkeeper') return;
    } else if (cohortScope.mode === 'all') {
      if (isGoalkeeperItem(item.position_group, item.position)) return;
    } else if (cohortScope.mode === 'role') {
      if ((item.role_group ?? null) !== cohortScope.rankingRoleGroupParam) return;
    } else if (cohortScope.mode === 'position_group') {
      if (cohortScope.rankingPosGroupParam && item.position_group && item.position_group !== cohortScope.rankingPosGroupParam) {
        return;
      }
    }

    if (!isTarget) {
      const teamLower = normalizeTeamKey(item.team_name);

      if (teamLower && excludedTeamNames.has(teamLower)) return;

      if (computedAge !== null && (computedAge < minAge || computedAge > maxAge)) return;

      if (benchmarkMode === 'own') {
        const myTeam = normalizeTeamKey(profile?.team?.name);
        if (!myTeam || !teamLower || teamLower !== myTeam) return;
      } else if (benchmarkMode === 'target') {
        if (targetGroup === 'top6' && !TOP_6_CLUBS.has(teamLower)) return;
        if (targetGroup === 'lima' && !LIMA_CLUBS.has(teamLower)) return;
        if (targetGroup === 'altitude' && !ALTITUDE_CLUBS.has(teamLower)) return;
        if (targetGroup === 'provincial' && (!teamLower || LIMA_CLUBS.has(teamLower))) return;
      }
    }

    cohortPoints.push({
      player_id: item.player_id,
      name: item.name,
      team_name: normalizeTeamName(item.team_name),
      position: item.position || item.position_group,
      position_group: item.position_group,
      minutes_played: item.minutes_played,
      age: computedAge,
      val,
      isTarget,
    });
  });

  const targetInList = cohortPoints.some((p) => p.player_id === playerId);
  let targetVal: number | null = targetInList
    ? cohortPoints.find((p) => p.player_id === playerId)!.val
    : null;

  if (!targetInList && profile && seasonStats && profile.player_id === playerId && seasonStats.player_id === playerId) {
    const min = toFiniteNumber(seasonStats.minutes_played);
    const rawTarget = resolveTargetFallbackMetricValue(metricKey, seasonStats, gkProfile);
    if (min !== null && min > 0 && rawTarget !== null) {
      targetVal = rawTarget;
      injectedTargetPoint = {
        player_id: playerId,
        name: profile.name,
        team_name: normalizeTeamName(profile.team?.name),
        position: profile.position || profile.position_group,
        position_group: profile.position_group,
        minutes_played: min,
        age: calculateAge(profile.date_of_birth),
        val: rawTarget,
        isTarget: true,
      };
    }
  }

  const rawPoints = injectedTargetPoint ? [...cohortPoints, injectedTargetPoint] : cohortPoints;

  if (rawPoints.length === 0) {
    return {
      key: metricKey,
      label,
      minVal: 0,
      maxVal: 100,
      medianVal: 50,
      p25Val: 25,
      p75Val: 75,
      targetVal,
      percentile: null,
      points: [],
      targetPoint: null,
      calibrated: isCalibrated,
      inverted: isInverted,
    };
  }

  const statsSource = cohortPoints.length > 0 ? cohortPoints : rawPoints;
  const sortedVals = statsSource.map((p) => p.val).sort((a, b) => a - b);
  let minVal = sortedVals[0];
  let maxVal = sortedVals[sortedVals.length - 1];

  if (minVal === maxVal) {
    minVal = Math.max(0, minVal - 1);
    maxVal += 1;
  }

  const rawRange = maxVal - minVal || 1;
  const domainMin = isCalibrated ? minVal - 0.05 * rawRange : minVal;
  const domainMax = isCalibrated ? maxVal + 0.05 * rawRange : maxVal;
  const domainRange = domainMax - domainMin || 1;

  const getPctVal = (pct: number) => {
    const idx = Math.min(sortedVals.length - 1, Math.max(0, Math.floor(sortedVals.length * pct)));
    return sortedVals[idx];
  };

  const p25Val = getPctVal(0.25);
  const medianVal = getPctVal(0.5);
  const p75Val = getPctVal(0.75);

  const getPercentile = (val: number): number | null => {
    if (sortedVals.length === 0) return null;
    const betterCount = isInverted
      ? sortedVals.filter((v) => v >= val).length
      : sortedVals.filter((v) => v <= val).length;
    return Math.max(1, Math.min(99, Math.round((betterCount / sortedVals.length) * 100)));
  };

  // Compute percentile strictly against the active filtered cohort (never overwrite with global seasonStats pct)
  const percentile: number | null =
    targetVal !== null && sortedVals.length > 0 ? getPercentile(targetVal) : null;

  const SWARM_LEFT = 18;
  const SWARM_WIDTH = 284;

  const points: BeeswarmPoint[] = rawPoints.map((p) => {
    const rawNorm = isCalibrated
      ? isInverted
        ? (domainMax - p.val) / domainRange
        : (p.val - domainMin) / domainRange
      : isInverted
        ? (maxVal - p.val) / (maxVal - minVal || 1)
        : (p.val - minVal) / (maxVal - minVal || 1);
    const svgX = SWARM_LEFT + Math.max(0, Math.min(1, rawNorm)) * SWARM_WIDTH;
    const svgY = isCalibrated ? 39 : 18;

    const ptPercentile = p.isTarget ? percentile : getPercentile(p.val);

    return {
      ...p,
      svgX,
      svgY,
      percentile: ptPercentile,
    };
  });

  const targetPoint = points.find((p) => p.isTarget) || null;

  let calibratedTicks: BeeswarmTick[] | undefined = undefined;
  if (isCalibrated) {
    const roundVals = generateNiceTicks(domainMin, domainMax, 6);
    const tickStep = roundVals.length >= 2 ? Math.abs(roundVals[1] - roundVals[0]) : 1;
    calibratedTicks = roundVals.map((val) => {
      const norm = isInverted ? (domainMax - val) / domainRange : (val - domainMin) / domainRange;
      const x = SWARM_LEFT + Math.max(0, Math.min(1, norm)) * SWARM_WIDTH;
      const labelStr = formatScatterTickLabel(val, tickStep);
      return { val, x, label: labelStr };
    });
  }

  return {
    key: metricKey,
    label,
    minVal,
    maxVal,
    domainMin,
    domainMax,
    medianVal,
    p25Val,
    p75Val,
    targetVal,
    percentile,
    points,
    targetPoint,
    ticks: calibratedTicks,
    calibrated: isCalibrated,
    inverted: isInverted,
  };
}

export interface BuildBeeswarmStripsParams extends Floor03CohortFilterContext {
  beeswarmMetric1: string;
  beeswarmMetric2: string;
  beeswarmMetric3: string;
  b1Rankings: PlayerRankingEntry[] | undefined;
  b2Rankings: PlayerRankingEntry[] | undefined;
  b3Rankings: PlayerRankingEntry[] | undefined;
}

export function buildBeeswarmStripsData(
  params: BuildBeeswarmStripsParams
): [BeeswarmStripData, BeeswarmStripData, BeeswarmStripData] {
  const {
    beeswarmMetric1,
    beeswarmMetric2,
    beeswarmMetric3,
    b1Rankings,
    b2Rankings,
    b3Rankings,
    ...ctx
  } = params;

  return [
    computeBeeswarmStrip(beeswarmMetric1, b1Rankings, ctx, { calibrated: true }),
    computeBeeswarmStrip(beeswarmMetric2, b2Rankings, ctx, { calibrated: true }),
    computeBeeswarmStrip(beeswarmMetric3, b3Rankings, ctx, { calibrated: true }),
  ];
}

export function getTopStripPeers(
  strip: BeeswarmStripData,
  similarPlayers?: SimilarPlayer[]
): BeeswarmPoint[] {
  const selected: BeeswarmPoint[] = [];
  const usedIds = new Set<number>();

  if (similarPlayers && similarPlayers.length > 0) {
    for (const sp of similarPlayers) {
      if (selected.length >= PHOTO_PEERS_COUNT) break;
      const found = strip.points.find((p) => p.player_id === sp.player_id && !p.isTarget);
      if (found && !usedIds.has(found.player_id)) {
        usedIds.add(found.player_id);
        selected.push(found);
      }
    }
  }

  if (selected.length < PHOTO_PEERS_COUNT) {
    const sortedPeers = [...strip.points.filter((p) => !p.isTarget)].sort((a, b) =>
      strip.inverted ? a.val - b.val : b.val - a.val
    );
    for (const p of sortedPeers) {
      if (selected.length >= PHOTO_PEERS_COUNT) break;
      if (!usedIds.has(p.player_id)) {
        usedIds.add(p.player_id);
        selected.push(p);
      }
    }
  }

  return selected;
}
