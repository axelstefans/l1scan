import { useState, useRef, useEffect, useMemo, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  usePlayerProfile,
  usePlayerSearch,
  useSimilarPlayers,
  usePlayerSeasonStats,
  usePlayerMatchStats,
  usePlayerShots,
  usePlayerPasses,
  usePlayerDefensiveActions,
  usePlayerHeatmap,
} from '../../hooks/usePlayer';
import {
  teamsApi,
  rankingsApi,
  TeamBase,
  SimilarPlayer,
  PlayerRankingEntry,
} from '../../services/api';
import {
  computeDefendingGrid,
  getDefendingCellFillColor,
  buildScatterPlotData,
  buildBeeswarmStripsData,
  getTopStripPeers as selectTopStripPeers,
} from './floor03/scoutingFloor03Data';
import type {
  BeeswarmPoint,
  BeeswarmStripData,
  BeeswarmHoverState,
  ScatterPoint,
} from './scoutingTypes';
import {
  DEFAULT_PLAYER_ID,
  RADAR_METRICS,
  ROLE_RADAR_KEYS,
  RADAR_SLICE_OPTIONS,
  TOP_6_CLUBS,
  LIMA_CLUBS,
  ALTITUDE_CLUBS,
} from './scoutingConstants';
import {
  isGkFloor03Active,
  resolveAvailableFloor03Metrics,
  resolveFloor03CohortScope,
  resolveFloor03Preset,
} from './gk/gkFloor03Config';
import { useGoalkeeperScoutingData } from './gk/useGoalkeeperScoutingData';
import {
  LEAGUE_KEY_ALL,
  deriveTournamentParam,
  getTournamentMinMinutes,
  resolveNextSelectedLeagues,
} from './tournamentFilter';
import {
  isGoalkeeperPosition,
  resolveRadarMetricsForPlayer,
  resolveSelectableRadarMetrics,
  resolveLeaderboardStat,
} from './gkRadarMetrics';
import {
  calculateAge,
  resolvePlayerAge,
  hexToRgb,
  getCountryCode,
} from '../../utils/scoutingUtils';
import {
  exportScoutingReportPNG,
  exportScoutingReportPDF,
} from '../../utils/scoutingExport';
import {
  getSplitMetricLabel as computeSplitMetricLabel,
  computeRadarGeometry,
} from '../../utils/scoutingRadarGeometry';
import { getTeamThemeColor, getTeamTextColor, getBadgeTextColor } from '../../utils/teams';
import { useScoutingLanguage } from '../../i18n/scoutingReport';

export function useScoutingReportData() {
  const { id } = useParams<{ id?: string }>();
  const parsedPlayerId = id !== undefined ? Number(id) : DEFAULT_PLAYER_ID;
  const playerId =
    Number.isInteger(parsedPlayerId) && parsedPlayerId > 0 ? parsedPlayerId : DEFAULT_PLAYER_ID;
  const navigate = useNavigate();
  const { lang, setLang, t } = useScoutingLanguage('es');

  const onSelectPlayer = useCallback(
    (targetId: number) => {
      navigate(`/scouting/${targetId}`);
    },
    [navigate]
  );

  // Configuration State
  const [minAge, setMinAge] = useState<number>(16);
  const [maxAge, setMaxAge] = useState<number>(45);
  const [selectedLeagues, setSelectedLeagues] = useState<string[]>([LEAGUE_KEY_ALL]);
  const tournament = useMemo(() => deriveTournamentParam(selectedLeagues), [selectedLeagues]);
  const tournamentMinMinutes = useMemo(() => getTournamentMinMinutes(tournament), [tournament]);
  const [benchmarkMode, setBenchmarkMode] = useState<'all' | 'own' | 'target'>('all');
  const [targetGroup, setTargetGroup] = useState<string>('top6');
  const [xAxisMetric, setXAxisMetric] = useState<string>('accurate_passes_percentage');
  const [yAxisMetric, setYAxisMetric] = useState<string>('key_passes');
  const [beeswarm1, setBeeswarm1] = useState<string>('key_passes');
  const [beeswarm2, setBeeswarm2] = useState<string>('accurate_final_third_passes');
  const [beeswarm3, setBeeswarm3] = useState<string>('successful_dribbles');
  const [selectedPositionGroup, setSelectedPositionGroup] = useState<string>('All Positions');
  const [activeRadarSlices, setActiveRadarSlices] = useState<string[]>(RADAR_SLICE_OPTIONS);

  // Interactive Hover for Radar, Leaderboard, Scatterplot and Beeswarms
  const [hoveredMetric, setHoveredMetric] = useState<string | null>(null);
  const [hoveredScatterPoint, setHoveredScatterPoint] = useState<ScatterPoint | null>(null);
  const [hoveredBeeswarmPoint, setHoveredBeeswarmPoint] = useState<BeeswarmHoverState | null>(null);

  // Dropdown States
  const [isExcludeDropdownOpen, setIsExcludeDropdownOpen] = useState<boolean>(false);
  const [isPlayerSearchOpen, setIsPlayerSearchOpen] = useState<boolean>(false);
  const [isRadarDropdownOpen, setIsRadarDropdownOpen] = useState<boolean>(false);

  // Export States & Refs
  const [isExportingPng, setIsExportingPng] = useState<boolean>(false);
  const [isExportingPdf, setIsExportingPdf] = useState<boolean>(false);
  const dossierRef = useRef<HTMLDivElement>(null);

  // Exclude teams filter (applied vs pending)
  const [appliedExcludedTeams, setAppliedExcludedTeams] = useState<number[]>([]);
  const [pendingExcludedTeams, setPendingExcludedTeams] = useState<number[]>([]);
  const [teamSearchQuery, setTeamSearchQuery] = useState<string>('');

  // Player search inside selector
  const [playerSearchQuery, setPlayerSearchQuery] = useState<string>('');

  // Dropdown click-outside refs
  const excludeDropdownRef = useRef<HTMLDivElement>(null);
  const playerSearchRef = useRef<HTMLDivElement>(null);
  const radarDropdownRef = useRef<HTMLDivElement>(null);

  // Data Queries
  const { data: profile, isLoading: isProfileLoading, isFetching: isProfileFetching } =
    usePlayerProfile(playerId, tournament);
  const { data: seasonStats, isLoading: isSeasonStatsLoading, isFetching: isSeasonStatsFetching } =
    usePlayerSeasonStats(playerId, 'role', tournament);
  const { data: matchStats, isLoading: isMatchStatsLoading } =
    usePlayerMatchStats(playerId, tournament);

  const isPlayerLoading =
    isProfileLoading ||
    isSeasonStatsLoading ||
    !profile ||
    !seasonStats ||
    profile.player_id !== playerId ||
    seasonStats.player_id !== playerId;

  const clubThemeColor = useMemo(() => {
    if (isPlayerLoading) return '#64748b';
    return getTeamThemeColor(profile?.team?.name, profile?.team?.primary_color, profile?.team?.team_id);
  }, [isPlayerLoading, profile?.team?.name, profile?.team?.primary_color, profile?.team?.team_id]);
  const clubTextColor = useMemo(() => {
    if (isPlayerLoading) return '#334155';
    return getTeamTextColor(profile?.team?.name, profile?.team?.primary_color, profile?.team?.team_id);
  }, [isPlayerLoading, profile?.team?.name, profile?.team?.primary_color, profile?.team?.team_id]);
  const clubTextRgb = useMemo(() => hexToRgb(clubTextColor), [clubTextColor]);

  const radarBadgeTextColor = useMemo(() => getBadgeTextColor(clubThemeColor), [clubThemeColor]);

  const playerPositionGroup = !isPlayerLoading ? (profile?.position_group || null) : null;
  const isGoalkeeper = !isPlayerLoading && isGoalkeeperPosition(profile?.position_group);
  const { gkProfile, loading: gkProfileLoading } = useGoalkeeperScoutingData(
    playerId,
    isGoalkeeper,
    tournament
  );
  const validGkProfile = useMemo(
    () => (!isPlayerLoading && gkProfile?.meta?.player_id === playerId ? gkProfile : null),
    [isPlayerLoading, gkProfile, playerId]
  );
  const isGkFloor03 = isGkFloor03Active(isGoalkeeper, selectedPositionGroup);
  const availableMetrics = useMemo(() => resolveAvailableFloor03Metrics(isGkFloor03), [isGkFloor03]);

  const currentRole = !isPlayerLoading
    ? (seasonStats?.cohort_role_group || profile?.cohort_role_group || null)
    : null;
  const prevPresetKeyRef = useRef<string | undefined>(undefined);

  const applyPreset = useCallback((role?: string | null) => {
    const preset = resolveFloor03Preset(isGkFloor03, role);
    setXAxisMetric(preset.xAxis);
    setYAxisMetric(preset.yAxis);
    setBeeswarm1(preset.beeswarm1);
    setBeeswarm2(preset.beeswarm2);
    setBeeswarm3(preset.beeswarm3);
  }, [isGkFloor03]);

  useEffect(() => {
    if (isPlayerLoading) return;
    const presetKey = `${isGkFloor03 ? 'GK' : 'OF'}:${currentRole ?? ''}`;
    if (prevPresetKeyRef.current !== presetKey) {
      prevPresetKeyRef.current = presetKey;
      applyPreset(currentRole);
    }
  }, [currentRole, isGkFloor03, isPlayerLoading, applyPreset]);

  const { data: similarPlayers, isLoading: isSimilarLoading } = useSimilarPlayers(
    playerId,
    10,
    true,
    'role',
    tournament
  );
  const { data: searchResults, isLoading: isSearchLoading } = usePlayerSearch(playerSearchQuery);

  // Live Event Queries for Floor 2 Mini Pitches
  const { data: shotsData } = usePlayerShots(playerId, tournament);
  const { data: passesData } = usePlayerPasses(playerId, undefined, tournament);
  const {
    data: defendingData,
    isLoading: isDefendingQueryLoading,
    isFetching: isDefendingQueryFetching,
  } = usePlayerDefensiveActions(playerId, tournament);
  const { data: heatmapData } = usePlayerHeatmap(playerId, tournament);

  const isDefendingLoading =
    isPlayerLoading ||
    isDefendingQueryLoading ||
    (isDefendingQueryFetching && !defendingData);

  const { data: teams } = useQuery<TeamBase[]>({
    queryKey: ['teams-list'],
    queryFn: async () => {
      return await teamsApi.getAll();
    },
  });

  const teamMap = useMemo(() => {
    const map = new Map<number, TeamBase>();
    if (teams) {
      for (const team of teams) {
        map.set(team.team_id, team);
      }
    }
    return map;
  }, [teams]);

  const excludedTeamNames = useMemo(() => {
    const set = new Set<string>();
    appliedExcludedTeams.forEach((teamId) => {
      const team = teamMap.get(teamId);
      if (team?.name) set.add(team.name.toLowerCase());
    });
    return set;
  }, [appliedExcludedTeams, teamMap]);

  const similarPlayersMap = useMemo(() => {
    const map = new Map<number, SimilarPlayer>();
    if (similarPlayers) {
      for (const sp of similarPlayers) {
        map.set(sp.player_id, sp);
      }
    }
    return map;
  }, [similarPlayers]);

  // Active Metric for Leaderboard & Goalkeeper Profile Detection
  const targetRoleGroup = !isPlayerLoading
    ? (seasonStats?.cohort_role_group || profile?.cohort_role_group || null)
    : null;
  const roleMetrics = useMemo(
    () => resolveRadarMetricsForPlayer(isGoalkeeper, seasonStats?.cohort_role_group, RADAR_METRICS, ROLE_RADAR_KEYS),
    [isGoalkeeper, seasonStats?.cohort_role_group]
  );
  const selectableRadarMetrics = useMemo(
    () => resolveSelectableRadarMetrics(isGoalkeeper, roleMetrics),
    [isGoalkeeper, roleMetrics]
  );
  const currentLeaderboardStat = useMemo(
    () => resolveLeaderboardStat(hoveredMetric, isGoalkeeper, selectableRadarMetrics),
    [hoveredMetric, isGoalkeeper, selectableRadarMetrics]
  );

  const { data: topPlayersRaw, isLoading: isTopPlayersLoading } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['top-ranking-players', currentLeaderboardStat, targetRoleGroup, playerPositionGroup, tournament, tournamentMinMinutes],
    queryFn: () =>
      rankingsApi.getTopPlayers(
        currentLeaderboardStat,
        250,
        targetRoleGroup ? undefined : (playerPositionGroup ?? undefined),
        tournamentMinMinutes,
        targetRoleGroup ?? undefined,
        tournament
      ),
    enabled: !isPlayerLoading && Boolean(targetRoleGroup || playerPositionGroup),
    staleTime: 1000 * 60 * 10,
  });

  const topPlayers = useMemo(() => {
    if (!topPlayersRaw) return [];
    return topPlayersRaw
      .filter((p) => {
        if (p.player_id === playerId) return true;
        const teamLower = (p.team_name ?? '').trim().toLowerCase();
        if (teamLower && excludedTeamNames.has(teamLower)) return false;
        const age = resolvePlayerAge(p) ?? resolvePlayerAge(similarPlayersMap.get(p.player_id));
        if (age !== null && (age < minAge || age > maxAge)) return false;
        if (benchmarkMode === 'own') {
          const myTeam = (profile?.team?.name ?? '').trim().toLowerCase();
          if (!myTeam || !teamLower || teamLower !== myTeam) return false;
        } else if (benchmarkMode === 'target') {
          if (targetGroup === 'top6' && !TOP_6_CLUBS.has(teamLower)) return false;
          if (targetGroup === 'lima' && !LIMA_CLUBS.has(teamLower)) return false;
          if (targetGroup === 'altitude' && !ALTITUDE_CLUBS.has(teamLower)) return false;
          if (targetGroup === 'provincial' && (!teamLower || LIMA_CLUBS.has(teamLower))) return false;
        }
        return true;
      })
      .slice(0, 10);
  }, [
    topPlayersRaw,
    playerId,
    excludedTeamNames,
    minAge,
    maxAge,
    benchmarkMode,
    targetGroup,
    profile?.team?.name,
    similarPlayersMap,
  ]);

  // 2D League Scatterplot & Beeswarm Queries for Floor 3
  const scatterMetricX = xAxisMetric;
  const scatterMetricY = yAxisMetric;
  const rankingMinMinutesParam = tournamentMinMinutes;
  const floor03Scope = useMemo(
    () =>
      resolveFloor03CohortScope({
        isGoalkeeper,
        playerPositionGroup,
        targetRoleGroup,
        selectedPositionGroup,
      }),
    [isGoalkeeper, playerPositionGroup, targetRoleGroup, selectedPositionGroup]
  );
  const rankingPosGroupParam = floor03Scope.rankingPosGroupParam;
  const rankingRoleGroupParam = floor03Scope.rankingRoleGroupParam;
  const excludeGoalkeepersParam = floor03Scope.mode === 'all' && !isGkFloor03;
  const cohortQueriesEnabled =
    !isPlayerLoading &&
    (floor03Scope.mode === 'all' || Boolean(rankingPosGroupParam || rankingRoleGroupParam));

  const { data: xRankings } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['scatter-rankings-x', scatterMetricX, rankingRoleGroupParam, rankingPosGroupParam, rankingMinMinutesParam, tournament, excludeGoalkeepersParam],
    queryFn: () => rankingsApi.getTopPlayers(scatterMetricX, 500, rankingPosGroupParam, rankingMinMinutesParam, rankingRoleGroupParam, tournament, excludeGoalkeepersParam),
    enabled: cohortQueriesEnabled,
    staleTime: 1000 * 60 * 10,
  });

  const { data: yRankings } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['scatter-rankings-y', scatterMetricY, rankingRoleGroupParam, rankingPosGroupParam, rankingMinMinutesParam, tournament, excludeGoalkeepersParam],
    queryFn: () => rankingsApi.getTopPlayers(scatterMetricY, 500, rankingPosGroupParam, rankingMinMinutesParam, rankingRoleGroupParam, tournament, excludeGoalkeepersParam),
    enabled: cohortQueriesEnabled,
    staleTime: 1000 * 60 * 10,
  });

  const beeswarmMetric1 = beeswarm1;
  const beeswarmMetric2 = beeswarm2;
  const beeswarmMetric3 = beeswarm3;

  const { data: b1Rankings } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['beeswarm-rankings-1', beeswarmMetric1, rankingRoleGroupParam, rankingPosGroupParam, rankingMinMinutesParam, tournament, excludeGoalkeepersParam],
    queryFn: () => rankingsApi.getTopPlayers(beeswarmMetric1, 500, rankingPosGroupParam, rankingMinMinutesParam, rankingRoleGroupParam, tournament, excludeGoalkeepersParam),
    enabled: cohortQueriesEnabled,
    staleTime: 1000 * 60 * 10,
  });

  const { data: b2Rankings } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['beeswarm-rankings-2', beeswarmMetric2, rankingRoleGroupParam, rankingPosGroupParam, rankingMinMinutesParam, tournament, excludeGoalkeepersParam],
    queryFn: () => rankingsApi.getTopPlayers(beeswarmMetric2, 500, rankingPosGroupParam, rankingMinMinutesParam, rankingRoleGroupParam, tournament, excludeGoalkeepersParam),
    enabled: cohortQueriesEnabled,
    staleTime: 1000 * 60 * 10,
  });

  const { data: b3Rankings } = useQuery<PlayerRankingEntry[]>({
    queryKey: ['beeswarm-rankings-3', beeswarmMetric3, rankingRoleGroupParam, rankingPosGroupParam, rankingMinMinutesParam, tournament, excludeGoalkeepersParam],
    queryFn: () => rankingsApi.getTopPlayers(beeswarmMetric3, 500, rankingPosGroupParam, rankingMinMinutesParam, rankingRoleGroupParam, tournament, excludeGoalkeepersParam),
    enabled: cohortQueriesEnabled,
    staleTime: 1000 * 60 * 10,
  });

  const activeHoveredMetricDef = useMemo(() => {
    if (!hoveredMetric) return null;
    return selectableRadarMetrics.find((m) => m.key === hoveredMetric) || null;
  }, [hoveredMetric, selectableRadarMetrics]);

  // Sync position group when profile loads
  useEffect(() => {
    if (!isPlayerLoading && profile?.position_group) {
      setSelectedPositionGroup(profile.position_group);
    }
  }, [isPlayerLoading, profile?.position_group]);

  // Click outside handlers
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (excludeDropdownRef.current && !excludeDropdownRef.current.contains(event.target as Node)) {
        setIsExcludeDropdownOpen(false);
      }
      if (playerSearchRef.current && !playerSearchRef.current.contains(event.target as Node)) {
        setIsPlayerSearchOpen(false);
      }
      if (radarDropdownRef.current && !radarDropdownRef.current.contains(event.target as Node)) {
        setIsRadarDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const filteredTeams = useMemo(() => {
    if (!teams) return [];
    if (!teamSearchQuery.trim()) return teams;
    return teams.filter((team: TeamBase) =>
      team.name.toLowerCase().includes(teamSearchQuery.toLowerCase())
    );
  }, [teams, teamSearchQuery]);

  const toggleLeague = useCallback((league: string) => {
    setSelectedLeagues((prev) => resolveNextSelectedLeagues(prev, league));
  }, []);

  const toggleRadarSlice = useCallback((slice: string) => {
    setActiveRadarSlices((prev) =>
      prev.includes(slice) ? prev.filter((s) => s !== slice) : [...prev, slice]
    );
  }, []);

  // Role Metrics and Pure SVG Polar Pizza Radar Computation
  const radarSliceOptions = useMemo(() => {
    return selectableRadarMetrics.map((m) => m.key);
  }, [selectableRadarMetrics]);

  useEffect(() => {
    setActiveRadarSlices(roleMetrics.map((m) => m.key));
  }, [seasonStats?.cohort_role_group, playerId, roleMetrics]);

  const activeMetrics = useMemo(() => {
    const allowedKeys = new Set(radarSliceOptions);
    const validActive = activeRadarSlices.filter((key) => allowedKeys.has(key));
    const filtered = selectableRadarMetrics.filter((m) => validActive.includes(m.key));
    return filtered.length > 0 ? filtered : roleMetrics;
  }, [roleMetrics, selectableRadarMetrics, radarSliceOptions, activeRadarSlices]);

  const getSplitMetricLabel = useCallback(
    (metricKey: string, fallbackLabel: string): [string, string | null] =>
      computeSplitMetricLabel(metricKey, fallbackLabel, t),
    [t]
  );

  const radarGeometry = useMemo(
    () => (isPlayerLoading ? [] : computeRadarGeometry(activeMetrics, seasonStats)),
    [isPlayerLoading, activeMetrics, seasonStats]
  );

  // Floor 3: Defensive 18-Zone Tactical Grid & Distributions
  const {
    defendingGrid,
    totalDefendingActions,
    tacklesCount,
    recoveriesCount,
    aerialCount,
  } = useMemo(
    () => computeDefendingGrid(isDefendingLoading ? null : defendingData, isPlayerLoading ? null : seasonStats),
    [isDefendingLoading, defendingData, isPlayerLoading, seasonStats]
  );

  const getDefendingCellFill = useCallback(
    (count: number) => getDefendingCellFillColor(count, clubThemeColor),
    [clubThemeColor]
  );

  const scatterResult = useMemo(
    () =>
      buildScatterPlotData({
        xRankings,
        yRankings,
        scatterMetricX,
        scatterMetricY,
        playerId,
        profile: isPlayerLoading ? undefined : profile,
        seasonStats: isPlayerLoading ? undefined : seasonStats,
        gkProfile: validGkProfile,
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
        minMinutesThreshold: tournamentMinMinutes,
        t,
      }),
    [
      xRankings, yRankings, scatterMetricX, scatterMetricY, playerId, isPlayerLoading,
      profile, seasonStats, validGkProfile, similarPlayers, similarPlayersMap, selectedPositionGroup,
      targetRoleGroup, playerPositionGroup, excludedTeamNames, minAge, maxAge,
      benchmarkMode, targetGroup, tournamentMinMinutes, t,
    ]
  );

  const beeswarmStrips = useMemo(
    () =>
      buildBeeswarmStripsData({
        beeswarmMetric1,
        beeswarmMetric2,
        beeswarmMetric3,
        b1Rankings,
        b2Rankings,
        b3Rankings,
        playerId,
        profile: isPlayerLoading ? undefined : profile,
        seasonStats: isPlayerLoading ? undefined : seasonStats,
        gkProfile: validGkProfile,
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
        minMinutesThreshold: tournamentMinMinutes,
        t,
      }),
    [
      beeswarmMetric1, beeswarmMetric2, beeswarmMetric3, b1Rankings, b2Rankings, b3Rankings,
      playerId, isPlayerLoading, profile, seasonStats, validGkProfile, similarPlayers, similarPlayersMap,
      selectedPositionGroup, targetRoleGroup, playerPositionGroup, excludedTeamNames,
      minAge, maxAge, benchmarkMode, targetGroup, tournamentMinMinutes, t,
    ]
  );

  const getTopStripPeers = useCallback(
    (strip: BeeswarmStripData): BeeswarmPoint[] => selectTopStripPeers(strip, similarPlayers),
    [similarPlayers]
  );

  const playerAge = isPlayerLoading ? null : calculateAge(profile?.date_of_birth);
  const countryCode = isPlayerLoading ? '' : getCountryCode(profile?.nationality);
  const playerName = isPlayerLoading ? '' : (profile?.name || '');
  const positionLabel = (() => {
    if (isPlayerLoading) return '';
    const role = seasonStats?.cohort_role_group || profile?.cohort_role_group;
    if (role) {
      return t.floor1.roles[role] || role;
    }
    const posGroup = profile?.position_group;
    if (posGroup) {
      return t.floor1.roles[posGroup] || posGroup;
    }
    const rawPos = profile?.position;
    return rawPos ? (t.floor1.roles[rawPos] || rawPos) : '';
  })();

  const formatCohortAbbr = (role: string | null | undefined): string | null => {
    if (!role) return null;
    return t.floor1.cohortAbbr[role] || `${role}s`;
  };

  const getPositionGroupPlural = (posGroup: string | null | undefined): string => {
    if (!posGroup) return t.floor1.playersPlural;
    return t.floor1.cohortPlural[posGroup] || `${posGroup}s`;
  };

  const cohortHeaderLabel = useMemo(() => {
    if (isPlayerLoading) return '';
    const size = seasonStats?.cohort_size;
    if (typeof size !== 'number' || !Number.isFinite(size) || size <= 0) return '';
    const role = seasonStats ? seasonStats.cohort_role_group : profile?.cohort_role_group;
    if (role) {
      const abbr = formatCohortAbbr(role);
      return `vs ${size} ${abbr}`;
    }
    const posPlural = getPositionGroupPlural(profile?.position_group || playerPositionGroup);
    return `vs ${size} ${posPlural}`;
  }, [
    isPlayerLoading,
    seasonStats,
    profile?.cohort_role_group,
    profile?.position_group,
    playerPositionGroup,
    t,
  ]);

  // Export Handlers
  const handleDownloadPNG = useCallback(async () => {
    if (isPlayerLoading || isExportingPng || isExportingPdf) return;
    const targetElement = dossierRef.current || document.getElementById('scouting-dossier-canvas');
    if (!targetElement) return;

    try {
      setIsExportingPng(true);
      setHoveredMetric(null);
      setHoveredBeeswarmPoint(null);
      setHoveredScatterPoint(null);

      await exportScoutingReportPNG({
        targetElement,
        playerName,
        teamName: profile?.team?.name,
      });
    } catch (err) {
      console.error('Failed to export PNG:', err);
      alert(t.export.pngError);
    } finally {
      setIsExportingPng(false);
    }
  }, [isPlayerLoading, isExportingPng, isExportingPdf, playerName, profile?.team?.name, t.export.pngError]);

  const handleDownloadPDF = useCallback(async () => {
    if (isPlayerLoading || isExportingPng || isExportingPdf) return;
    const targetElement = dossierRef.current || document.getElementById('scouting-dossier-canvas');
    if (!targetElement) return;

    try {
      setIsExportingPdf(true);
      setHoveredMetric(null);
      setHoveredBeeswarmPoint(null);
      setHoveredScatterPoint(null);

      await exportScoutingReportPDF({
        targetElement,
        playerName,
        teamName: profile?.team?.name,
      });
    } catch (err) {
      console.error('Failed to export PDF:', err);
      alert(t.export.pdfError);
    } finally {
      setIsExportingPdf(false);
    }
  }, [isPlayerLoading, isExportingPng, isExportingPdf, playerName, profile?.team?.name, t.export.pdfError]);

  return {
    lang,
    setLang,
    t,
    playerId,
    playerName,
    playerAge,
    countryCode,
    positionLabel,
    cohortHeaderLabel,
    isGoalkeeper,
    gkProfile,
    gkProfileLoading,
    onSelectPlayer,

    // Config Panel states & setters
    minAge,
    setMinAge,
    maxAge,
    setMaxAge,
    selectedLeagues,
    toggleLeague,
    tournament,
    excludeDropdownRef,
    isExcludeDropdownOpen,
    setIsExcludeDropdownOpen,
    appliedExcludedTeams,
    setAppliedExcludedTeams,
    pendingExcludedTeams,
    setPendingExcludedTeams,
    teamSearchQuery,
    setTeamSearchQuery,
    teams,
    filteredTeams,
    benchmarkMode,
    setBenchmarkMode,
    targetGroup,
    setTargetGroup,
    currentRole,
    applyPreset,
    xAxisMetric,
    setXAxisMetric,
    yAxisMetric,
    setYAxisMetric,
    beeswarm1,
    setBeeswarm1,
    beeswarm2,
    setBeeswarm2,
    beeswarm3,
    setBeeswarm3,
    availableMetrics,
    selectedPositionGroup,
    setSelectedPositionGroup,
    playerSearchRef,
    isPlayerSearchOpen,
    setIsPlayerSearchOpen,
    isProfileLoading,
    isProfileFetching,
    isSeasonStatsLoading,
    isSeasonStatsFetching,
    isPlayerLoading,
    isDefendingLoading,
    profile,
    playerSearchQuery,
    setPlayerSearchQuery,
    isSearchLoading,
    searchResults,
    radarDropdownRef,
    isRadarDropdownOpen,
    setIsRadarDropdownOpen,
    activeRadarSlices,
    setActiveRadarSlices,
    radarSliceOptions,
    toggleRadarSlice,

    // Dossier & Floors
    dossierRef,
    seasonStats,
    matchStats,
    isMatchStatsLoading,
    roleMetrics: selectableRadarMetrics,
    activeMetrics,
    radarGeometry,
    hoveredMetric,
    setHoveredMetric,
    clubThemeColor,
    clubTextColor,
    clubTextRgb,
    radarBadgeTextColor,
    getSplitMetricLabel,
    currentLeaderboardStat,
    activeHoveredMetricDef,
    isTopPlayersLoading,
    topPlayers,
    teamMap,
    similarPlayers,
    similarPlayersMap,
    isSimilarLoading,
    shotsData,
    passesData,
    defendingData,
    heatmapData,
    beeswarmStrips,
    getTopStripPeers,
    hoveredBeeswarmPoint,
    setHoveredBeeswarmPoint,
    hoveredScatterPoint,
    setHoveredScatterPoint,
    scatterResult,
    defendingGrid,
    totalDefendingActions,
    tacklesCount,
    recoveriesCount,
    aerialCount,
    getDefendingCellFill,

    // Export
    isExportingPng,
    isExportingPdf,
    handleDownloadPNG,
    handleDownloadPDF,
  };
}
