import React, { useMemo, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  PlayerSeasonStats,
  PlayerShot,
  PlayerPass,
  PlayerDefendingStats,
  PlayerDribble,
  HeatmapPoint,
  SimilarPlayer,
  TeamBase,
} from '../../services/api';
import { ScoutingTranslations } from '../../i18n/scoutingReport';
import { getTeamCrestUrl } from '../../utils/teams';
import { hexToRgb } from './floor02/scoutingFloor02Utils';
import SimilarPlayerRow from './floor02/SimilarPlayerRow';
import PitchShotsCard from './floor02/PitchShotsCard';
import PitchChancesCard, { PitchChanceEvent } from './floor02/PitchChancesCard';
import PitchTakeOnsCard from './floor02/PitchTakeOnsCard';
import PitchPassZonalCard from './floor02/PitchPassZonalCard';
import PitchHeatmapCard from './floor02/PitchHeatmapCard';
import GkShotsFacedCard from './gk/GkShotsFacedCard';
import GkGoalMouthCard from './gk/GkGoalMouthCard';
import GkSweeperCard from './gk/GkSweeperCard';
import GkPassingMapCard from './gk/GkPassingMapCard';
import type { GoalkeeperProfile } from './gk/gkTypes';

// Re-export subcomponents and types for clean external interfaces
export { SimilarPlayerRow };
export type { PitchChanceEvent as ChanceEvent };

/**
 * Calibrated 3-tier semantic color scale for Similarity v2 (M3b) percentages in Liga 1.
 */
export function getSimilarityColorClass(score: number): string {
  if (score >= 75.0) return 'text-[#16a34a]';
  if (score >= 68.0) return 'text-[#d97706]';
  return 'text-[#dc4c41]';
}

const isOwnGoalShot = (shot: PlayerShot): boolean => {
  const shotType = (shot.shot_type ?? '').toLowerCase();
  const situation = (shot.situation ?? '').toLowerCase();
  if (shotType.includes('own') || situation.includes('own')) return true;
  return shotType === 'goal' && shot.calculated_xg === 0;
};

// Props Interface

export interface ScoutingFloor02Props {
  playerId: number;
  playerName: string;
  positionLabel: string;
  isGoalkeeper?: boolean;
  gkProfile?: GoalkeeperProfile | null;
  gkProfileLoading?: boolean;
  clubThemeColor: string;
  seasonStats?: PlayerSeasonStats | null;
  teamMap?: Map<number, TeamBase>;
  similarPlayers?: SimilarPlayer[];
  isSimilarLoading?: boolean;
  shotsData?: PlayerShot[];
  passesData?: PlayerPass[];
  defendingData?: PlayerDefendingStats;
  heatmapData?: HeatmapPoint[];
  t: ScoutingTranslations;
  onSelectPlayer?: (targetId: number) => void;
}

// Component Implementation

const ScoutingFloor02: React.FC<ScoutingFloor02Props> = ({
  playerId: _playerId,
  playerName,
  positionLabel,
  isGoalkeeper = false,
  gkProfile = null,
  gkProfileLoading = false,
  clubThemeColor,
  seasonStats,
  teamMap,
  similarPlayers,
  isSimilarLoading,
  shotsData,
  passesData,
  defendingData,
  heatmapData,
  t,
  onSelectPlayer,
}) => {
  const navigate = useNavigate();

  // 1. Shots & Goals calculations (non-penalty shots, excluding own goals)
  const shots = useMemo(
    () => (shotsData || []).filter((s) => !isOwnGoalShot(s)),
    [shotsData]
  );
  const goals = useMemo(
    () => shots.filter((s) => (s.shot_type ?? '').toLowerCase() === 'goal').length,
    [shots]
  );

  const totalXg = useMemo<number | null>(() => {
    if (shots.length === 0) return null;
    let sum = 0;
    let validCount = 0;
    for (const s of shots) {
      if (typeof s.calculated_xg === 'number' && Number.isFinite(s.calculated_xg)) {
        sum += s.calculated_xg;
        validCount++;
      }
    }
    return validCount > 0 ? sum : null;
  }, [shots]);

  // 2. Chances Created calculations (strict NULL preservation; 0-100 Opta/Sofascore pass coordinates)
  const chancesCount = seasonStats?.key_passes ?? null;
  const assistsCount = seasonStats?.assists ?? null;
  const bigChancesCount = seasonStats?.big_chances_created ?? null;

  const chancesList = useMemo<PitchChanceEvent[]>(() => {
    if (!passesData || passesData.length === 0) {
      return [];
    }

    const hasFiniteStart = (p: PlayerPass): boolean =>
      typeof p.x_start === 'number' &&
      Number.isFinite(p.x_start) &&
      typeof p.y_start === 'number' &&
      Number.isFinite(p.y_start);

    const hasFiniteEnd = (p: PlayerPass): boolean =>
      typeof p.x_end === 'number' &&
      Number.isFinite(p.x_end) &&
      typeof p.y_end === 'number' &&
      Number.isFinite(p.y_end);

    const buildChanceRecord = (
      p: PlayerPass,
      idx: number,
      isUnbackfilledFallback: boolean
    ): { chance: PitchChanceEvent; score: number } => {
      const xs = p.x_start as number;
      const ys = p.y_start as number;
      const isPointOnly = !hasFiniteEnd(p);
      const rawActionType =
        typeof p.event_action_type === 'string' && p.event_action_type.trim().length > 0
          ? p.event_action_type.trim().toLowerCase()
          : null;

      if (isPointOnly) {
        // Exact FIFA inverse bounds evaluated on (x_start, y_start) without fabricating end coordinates
        const inBox = xs >= 84.286 && ys >= 20.353 && ys <= 79.647;
        const destination: PitchChanceEvent['destination'] = inBox ? 'Box' : 'Final 3rd';

        return {
          chance: {
            id: p.id || `chance-${idx}`,
            x_start: xs,
            y_start: ys,
            x_end: null,
            y_end: null,
            type: 'Open Play',
            destination,
            isAssist: isUnbackfilledFallback ? false : p.is_assist === true,
            isKeyPassVerified: isUnbackfilledFallback ? false : p.is_key_pass === true,
            isLongBall: p.is_long_ball === true,
            isPointOnly: true,
            rawActionType,
          },
          score: 0,
        };
      }

      const xe = p.x_end as number;
      const ye = p.y_end as number;

      // Exact FIFA inverse bounds of AttackingHalfPitchMarkings (16.5m x 40.32m and 5.5m x 18.32m on 105m x 68m)
      const inBox = xe >= 84.286 && ye >= 20.353 && ye <= 79.647;
      const inSix = xe >= 94.762 && ye >= 36.529 && ye <= 63.471;
      const prog = Math.max(0, xe - xs);
      const distToGoal = Math.sqrt(Math.pow(100 - xe, 2) + Math.pow(50 - ye, 2));
      const score = (inSix ? 30 : 0) + (inBox ? 20 : 0) + prog * 0.5 - distToGoal;

      // Preserve corner detection for Set Play (Sofascore does not separate corners from crosses in eventActionType)
      const isCorner = xs >= 94 && (ys <= 10 || ys >= 90);
      const isGeometricCross = (ys <= 25 || ys >= 75) && ye >= 25 && ye <= 75 && xe >= 75;

      let type: PitchChanceEvent['type'] = 'Open Play';
      if (isCorner) {
        type = 'Set Play';
      } else if (rawActionType === 'cross') {
        type = 'Cross';
      } else if (rawActionType === 'pass') {
        type = 'Open Play';
      } else if (isGeometricCross) {
        type = 'Cross';
      }

      const destination: PitchChanceEvent['destination'] = inBox ? 'Box' : 'Final 3rd';

      return {
        chance: {
          id: p.id || `chance-${idx}`,
          x_start: xs,
          y_start: ys,
          x_end: xe,
          y_end: ye,
          type,
          destination,
          isAssist: isUnbackfilledFallback ? false : p.is_assist === true,
          isKeyPassVerified: isUnbackfilledFallback ? false : p.is_key_pass === true,
          isLongBall: p.is_long_ball === true,
          isPointOnly: false,
          rawActionType,
        },
        score,
      };
    };

    const verifiedChances: PitchChanceEvent[] = [];
    const unbackfilledPasses: PlayerPass[] = [];

    for (let idx = 0; idx < passesData.length; idx++) {
      const p = passesData[idx];
      if (!hasFiniteStart(p)) {
        continue;
      }
      const isVerified = p.is_key_pass != null || p.is_assist != null;
      if (isVerified) {
        if (p.is_assist === true || p.is_key_pass === true) {
          verifiedChances.push(buildChanceRecord(p, idx, false).chance);
        }
        // Passes verified as false/false never enter the geometric fallback
      } else if (p.is_successful === true && hasFiniteEnd(p)) {
        unbackfilledPasses.push(p);
      }
    }

    // All filtered passes are backfilled: strictly render verified assists & key passes only
    if (unbackfilledPasses.length === 0) {
      return verifiedChances;
    }

    // Hybrid/unbackfilled state: keep all verified chances first, fill remaining slots up to chancesCount
    const remainingSlots =
      chancesCount != null && chancesCount > 0
        ? Math.max(0, chancesCount - verifiedChances.length)
        : 0;

    if (remainingSlots === 0) {
      return verifiedChances;
    }

    const fallbackChances = unbackfilledPasses
      .filter((p) => (p.x_end as number) >= 66.67)
      .map((p, idx) => buildChanceRecord(p, idx, true))
      .sort((a, b) => b.score - a.score)
      .slice(0, remainingSlots)
      .map((item) => item.chance);

    return [...verifiedChances, ...fallbackChances];
  }, [passesData, chancesCount]);

  // 3. Take-ons / Dribbles calculations (strict event-backed counts; no N/0 ratios)
  const dribblesList = defendingData?.dribbles ?? [];
  const takeOnsList = useMemo<PlayerDribble[]>(() => {
    return dribblesList.filter(
      (d) =>
        typeof d.x === 'number' &&
        Number.isFinite(d.x) &&
        typeof d.y === 'number' &&
        Number.isFinite(d.y)
    );
  }, [dribblesList]);

  const totalTakeOns = takeOnsList.length;
  const successfulCount =
    totalTakeOns > 0 ? takeOnsList.filter((d) => d.is_successful).length : 0;
  const successPct: number | null =
    totalTakeOns > 0 ? Math.round((successfulCount / totalTakeOns) * 100) : null;

  // 4 & 5. Pass Starts & Endings Grid Setup (5 cols x 6 rows)
  const numPassCols = 5;
  const numPassRows = 6;

  const { passStartsGrid, totalOpenPlayPasses } = useMemo(() => {
    const grid = Array.from({ length: numPassRows }, () => Array(numPassCols).fill(0));
    let validPassesCount = 0;

    if (passesData && passesData.length > 0) {
      passesData.forEach((p) => {
        if (p.x_start != null && p.y_start != null) {
          validPassesCount++;
          const startCol = Math.min(numPassCols - 1, Math.max(0, Math.floor(((100 - p.y_start) / 100) * numPassCols)));
          const startRow = Math.min(numPassRows - 1, Math.max(0, Math.floor(((100 - p.x_start) / 100) * numPassRows)));
          grid[startRow][startCol]++;
        }
      });
    }

    return { passStartsGrid: grid, totalOpenPlayPasses: validPassesCount };
  }, [passesData]);

  const getPassZonalCellFill = useCallback(
    (pct: number) => {
      if (pct <= 0) return 'transparent';
      const { r, g, b } = hexToRgb(clubThemeColor);
      let alpha = 0.16;
      if (pct >= 12) alpha = 0.95;
      else if (pct >= 8) alpha = 0.75;
      else if (pct >= 5) alpha = 0.52;
      else if (pct >= 2) alpha = 0.32;
      else alpha = 0.18;

      return `rgba(${r}, ${g}, ${b}, ${alpha})`;
    },
    [clubThemeColor]
  );
  const getPassStartCellFill = getPassZonalCellFill;

  const { passEndsGrid, totalPassEndsCount } = useMemo(() => {
    const grid = Array.from({ length: numPassRows }, () => Array(numPassCols).fill(0));
    let count = 0;

    if (passesData && passesData.length > 0) {
      passesData.forEach((p) => {
        if (p.x_end != null && p.y_end != null) {
          count++;
          const endCol = Math.min(numPassCols - 1, Math.max(0, Math.floor(((100 - p.y_end) / 100) * numPassCols)));
          const endRow = Math.min(numPassRows - 1, Math.max(0, Math.floor(((100 - p.x_end) / 100) * numPassRows)));
          grid[endRow][endCol]++;
        }
      });
    }

    return { passEndsGrid: grid, totalPassEndsCount: count };
  }, [passesData]);

  // 6. Heatmap Points & Total Actions
  const totalActionsCount = useMemo(() => {
    if (!heatmapData || heatmapData.length === 0) return 0;
    return heatmapData.reduce((acc, pt) => acc + (pt.count || 1), 0);
  }, [heatmapData]);

  const sampleHeatmapPoints = useMemo(() => {
    if (!heatmapData || heatmapData.length === 0) {
      return [] as HeatmapPoint[];
    }
    if (heatmapData.length <= 240) return heatmapData;
    const step = Math.ceil(heatmapData.length / 240);
    return heatmapData.filter((_, i) => i % step === 0);
  }, [heatmapData]);

  const handlePlayerSelect = onSelectPlayer || ((targetId: number) => navigate(`/scouting/${targetId}`));

  const effectiveCohortLabel = useMemo(() => {
    const rawCohort =
      similarPlayers?.find((sp) => typeof sp.effective_cohort === 'string' && sp.effective_cohort.trim().length > 0)
        ?.effective_cohort?.trim() ?? null;
    if (!rawCohort) return positionLabel;
    const normalized = rawCohort === 'Center Back' ? 'Centre Back' : rawCohort;
    return (
      t.floor1.roles[normalized] ||
      t.floor1.cohortAbbr[normalized] ||
      t.floor1.cohortPlural[normalized] ||
      normalized
    );
  }, [similarPlayers, positionLabel, t.floor1.roles, t.floor1.cohortAbbr, t.floor1.cohortPlural]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 items-stretch w-full">
      {/* FLOOR 2 LEFT: "Most similar to [Player]" Table (Cols 1-4) */}
      <div className="lg:col-span-4 xl:col-span-4 w-full bg-white border border-slate-200/80 rounded-xl p-2.5 flex flex-col h-full shadow-sm">
        {/* Contenedor Interior Unificado (Encabezado + Lista) */}
        <div className="rounded-lg border border-slate-200/75 bg-white px-4 py-3.5 flex flex-col flex-1 min-h-0">
          <div className="mb-2.5 shrink-0">
            <h3 className="text-[13px] font-bold text-slate-900 tracking-tight">
              {t.floor2.mostSimilarTo(playerName)}
            </h3>
            <p className="text-[10.5px] text-slate-400 font-sans mt-0.5">
              {t.floor2.closestSubtitle(effectiveCohortLabel, isGoalkeeper ? 10 : 15, similarPlayers?.length ?? 10)}
            </p>
          </div>

          <div className="flex-1 flex flex-col justify-between min-h-0">
            {isSimilarLoading && (
              <>
                {Array.from({ length: 10 }).map((_, i) => (
                  <div
                    key={i}
                    className="grid grid-cols-[16px_24px_115px_1fr_48px] items-center gap-2.5 px-1 flex-1 min-h-0 border-b border-slate-100 last:border-b-0 animate-pulse"
                  >
                    <span className="text-[10px] font-medium text-slate-300 text-center">{i + 1}</span>
                    <div className="w-6 h-6 rounded-full bg-slate-100 border border-slate-200/80 shrink-0" />
                    <div className="w-24 h-2.5 bg-slate-100 rounded" />
                    <div className="flex items-center gap-1.5 min-w-0">
                      <div className="w-4.5 h-4.5 rounded bg-slate-100 shrink-0" />
                      <div className="w-16 h-2.5 bg-slate-100 rounded" />
                    </div>
                    <div className="w-9 h-2.5 bg-slate-100 rounded ml-auto" />
                  </div>
                ))}
              </>
            )}

            {!isSimilarLoading && similarPlayers && similarPlayers.length > 0 ? (
              similarPlayers.slice(0, 10).map((p, idx) => {
                const team = p.team_id && teamMap ? teamMap.get(p.team_id) : null;
                const clubCrestUrl = getTeamCrestUrl(p.team_id, team?.logo_url);
                const clubName = team?.short_name || team?.name || p.team_name?.trim() || '—';
                const hasValidPct =
                  typeof p.similarity_pct === 'number' && Number.isFinite(p.similarity_pct);
                const similarityColorClass = hasValidPct
                  ? getSimilarityColorClass(p.similarity_pct)
                  : 'text-slate-400';
                const sharedMetricsTooltip =
                  typeof p.shared_metrics_count === 'number' && Number.isFinite(p.shared_metrics_count)
                    ? t.floor2.sharedMetricsTooltip(p.shared_metrics_count)
                    : undefined;

                return (
                  <SimilarPlayerRow
                    key={p.player_id}
                    player={p}
                    rank={idx + 1}
                    clubCrestUrl={clubCrestUrl}
                    clubName={clubName}
                    similarityColorClass={similarityColorClass}
                    sharedMetricsTooltip={sharedMetricsTooltip}
                    onSelect={handlePlayerSelect}
                  />
                );
              })
            ) : (
              !isSimilarLoading && (
                <p className="text-sm text-slate-400 p-6 text-center">{t.floor2.noSimilarFound}</p>
              )
            )}
          </div>
        </div>
      </div>

      {/* FLOOR 2 RIGHT: 2x3 Spatial Event Pitches Grid with Real Data (Cols 5-12) */}
      <div className="lg:col-span-8 xl:col-span-8 grid grid-cols-1 sm:grid-cols-[1fr_1fr_285px] gap-4 h-full">
        {/* 1. Shots & Goals Visualizer (or GK Shots Faced when isGoalkeeper) */}
        {isGoalkeeper ? (
          <GkShotsFacedCard
            playerName={playerName}
            shotsFaced={gkProfile?.shots_faced}
            isLoading={Boolean(gkProfileLoading)}
            clubPrimaryColor={clubThemeColor}
            t={t}
          />
        ) : (
          <PitchShotsCard
            playerName={playerName}
            shots={shots}
            goals={goals}
            totalXg={totalXg}
            t={t}
          />
        )}

        {/* 2. Key Chances & Assists Visualizer (or GK Goal Mouth when isGoalkeeper) */}
        {isGoalkeeper ? (
          <GkGoalMouthCard
            playerName={playerName}
            shotsFaced={gkProfile?.shots_faced}
            minutesPlayed={gkProfile?.meta?.minutes_played ?? seasonStats?.minutes_played}
            isLoading={Boolean(gkProfileLoading)}
            clubPrimaryColor={clubThemeColor}
            t={t}
          />
        ) : (
          <PitchChancesCard
            playerName={playerName}
            chancesList={chancesList}
            bigChancesCount={bigChancesCount}
            chancesCount={chancesCount}
            assistsCount={assistsCount}
            t={t}
          />
        )}

        {/* 3. Take-ons / Dribbles Visualizer (or GK Sweeper & Box half-pitch when isGoalkeeper) */}
        {isGoalkeeper ? (
          <GkSweeperCard
            playerName={playerName}
            sweeperActions={gkProfile?.sweeper_actions}
            isLoading={Boolean(gkProfileLoading)}
            t={t}
          />
        ) : (
          <PitchTakeOnsCard
            playerName={playerName}
            takeOnsList={takeOnsList}
            successfulCount={successfulCount}
            totalTakeOns={totalTakeOns}
            successPct={successPct}
            t={t}
          />
        )}

        {/* 4. Pass Starts Visualizer */}
        <PitchPassZonalCard
          title={`${playerName} — ${t.floor2.passStartsTitle}`}
          subtitle={t.floor2.openPlayPasses(totalOpenPlayPasses)}
          grid={passStartsGrid}
          totalCount={totalOpenPlayPasses}
          getCellFill={getPassStartCellFill}
        />

        {/* 5. Pass Endings Visualizer */}
        <PitchPassZonalCard
          title={`${playerName} — ${t.floor2.passEndingsTitle}`}
          subtitle={t.floor2.openPlayPassEndpoints(totalPassEndsCount)}
          grid={passEndsGrid}
          totalCount={totalPassEndsCount}
          getCellFill={getPassZonalCellFill}
        />

        {/* 6. Season Activity Heatmap Visualizer (or GK Passing vector map when isGoalkeeper) */}
        {isGoalkeeper ? (
          <GkPassingMapCard
            playerName={playerName}
            passesData={passesData}
            isLoading={Boolean(gkProfileLoading) && (!passesData || passesData.length === 0)}
            t={t}
          />
        ) : (
          <PitchHeatmapCard
            playerName={playerName}
            title={t.floor2.heatmapTitle}
            subtitle={t.floor2.openPlayActions(totalActionsCount)}
            sampleHeatmapPoints={sampleHeatmapPoints}
            clubThemeColor={clubThemeColor}
          />
        )}
      </div>
    </div>
  );
};

export default ScoutingFloor02;
