import { useQuery } from '@tanstack/react-query';
import { 
  teamsApi, TeamMetricEntry, TeamShotZonesResponse, 
  TeamPassNetworkResponse, TeamMatchItem, TeamBase,
  TeamDefensiveActionsResponse, TeamShotMapResponse,
  TeamAttackZonesResponse, TeamPeriodMetricsResponse,
  MostUsedXIResponse,
  VenueFilter,
  ContextFilter
} from '../services/api';

export const useTeamMetrics = (
  tournament?: 'Apertura' | 'Clausura', 
  venue: VenueFilter = 'all',
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamMetricEntry[]>({
    queryKey: ['teams', 'metrics', tournament || 'all', venue, contextFilter],
    queryFn: () => teamsApi.getMetrics(tournament, venue, contextFilter),
    staleTime: 1000 * 60 * 10, // 10 minutes
  });
};

export const useTeamShotZones = (
  teamId: number,
  tournament?: 'Apertura' | 'Clausura',
  includePenalties?: boolean
) => {
  return useQuery<TeamShotZonesResponse>({
    queryKey: ['teams', teamId, 'shotZones', tournament || 'all', includePenalties ?? false],
    queryFn: () => teamsApi.getShotZones(teamId, tournament, includePenalties),
    enabled: !!teamId,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamMatches = (
  teamId?: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  venue: VenueFilter = 'all',
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamMatchItem[]>({
    queryKey: ['teams', teamId, 'matches', tournament || 'all', venue, contextFilter],
    queryFn: () => teamsApi.getTeamMatches(teamId!, tournament, venue, contextFilter),
    enabled: !!teamId,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamPassNetwork = (
  teamId: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  matchId?: number | null,
  venue: VenueFilter = 'all',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamPassNetworkResponse>({
    queryKey: ['teams', teamId, 'passNetwork', tournament || 'all', matchId ?? 'cumulative', venue, contextFilter],
    queryFn: () => teamsApi.getPassNetwork(teamId, tournament, matchId, venue, contextFilter),
    enabled: !!teamId && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamDefensiveActions = (
  teamId?: number,
  tournament: string = 'all',
  matchId?: number | null,
  venue: VenueFilter = 'all',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamDefensiveActionsResponse>({
    queryKey: ['teamDefensiveActions', teamId, tournament || 'all', matchId ?? 'cumulative', venue, contextFilter],
    queryFn: () => teamsApi.getDefensiveActions(teamId!, tournament, matchId, venue, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10, // 10 minutes
  });
};

export const useTeamsList = () => {
  return useQuery<TeamBase[]>({
    queryKey: ['teams', 'list'],
    queryFn: () => teamsApi.getAll(),
    staleTime: 1000 * 60 * 30, // 30 minutes
  });
};

export const useTeamShotMap = (
  teamId?: number,
  tournament?: string,
  matchId?: number | null,
  mode: 'for' | 'against' = 'for',
  venue: VenueFilter = 'all',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamShotMapResponse>({
    queryKey: ['teamShotMap', teamId, tournament || 'all', matchId ?? 'cumulative', mode, venue, contextFilter],
    queryFn: () => teamsApi.getShotMap(teamId!, tournament, matchId, mode, venue, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10, // 10 minutes
  });
};

export const useTeamAttackZones = (
  teamId?: number,
  tournament?: string,
  matchId?: number | null,
  mode: 'for' | 'against' = 'for',
  venue: VenueFilter = 'all',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamAttackZonesResponse>({
    queryKey: ['teamAttackZones', teamId, tournament || 'all', matchId ?? 'cumulative', mode, venue, contextFilter],
    queryFn: () => teamsApi.getAttackZones(teamId!, tournament, matchId, mode, venue, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10, // 10 minutes
  });
};

export const useTeamMostUsedXI = (
  teamId?: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  venue: VenueFilter = 'all',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<MostUsedXIResponse>({
    queryKey: ['teamMostUsedXI', teamId, tournament || 'all', venue, contextFilter],
    queryFn: () => teamsApi.getMostUsedXI(teamId!, tournament, venue, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamGoalContributions = (
  teamId?: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  limit: number = 8,
  enabled: boolean = true
) => {
  return useQuery({
    queryKey: ['teamGoalContributions', teamId, tournament || 'all', limit],
    queryFn: () => teamsApi.getGoalContributions(teamId!, tournament, limit),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamPeriodMetrics = (
  teamId?: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  venue: VenueFilter = 'all',
  mode: 'for' | 'against' = 'for',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamPeriodMetricsResponse>({
    queryKey: ['teamPeriodMetrics', teamId, tournament || 'all', venue, mode, contextFilter],
    queryFn: () => teamsApi.getPeriodMetrics(teamId!, tournament, venue, mode, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export const useTeamSetPieces = (
  teamId?: number,
  tournament?: 'Apertura' | 'Clausura' | 'all',
  venue: VenueFilter = 'all',
  mode: 'for' | 'against' = 'for',
  enabled: boolean = true,
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<any>({
    queryKey: ['teamSetPieces', teamId, tournament || 'all', venue, mode, contextFilter],
    queryFn: () => teamsApi.getSetPieces(teamId!, tournament, venue, mode, contextFilter),
    enabled: Boolean(teamId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export { useTeamFlashscoreSummary } from './useTeamFlashscoreSummary';


import { matchesApi, MatchSheet01Response, MatchSheet02Response, getMatchReportSheet02 } from '../services/api';

export const useMatchSheet01Chances = (matchId?: number | null, enabled: boolean = true) => {
  return useQuery<MatchSheet01Response>({
    queryKey: ['matches', matchId, 'sheet-01-chances'],
    queryFn: () => matchesApi.getSheet01Chances(matchId!),
    enabled: Boolean(matchId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};

export const useMatchSheet02Buildup = (matchId?: number | null, enabled: boolean = true) => {
  return useQuery<MatchSheet02Response>({
    queryKey: ['matches', matchId, 'sheet-02'],
    queryFn: () => getMatchReportSheet02(matchId!),
    enabled: Boolean(matchId) && enabled,
    staleTime: 1000 * 60 * 10,
  });
};
