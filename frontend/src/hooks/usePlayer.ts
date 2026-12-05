import { useQuery } from '@tanstack/react-query';
import { playersApi, rankingsApi, teamsApi, TournamentFilter } from '../services/api';

export const usePlayerSearch = (query: string) => {
  return useQuery({
    queryKey: ['players', 'search', query],
    queryFn: () => playersApi.search(query),
    enabled: query.length >= 2,
    staleTime: 1000 * 60 * 5,
  });
};

export const usePlayerProfile = (id: number, tournament: TournamentFilter = 'all') => {
  return useQuery({
    queryKey: ['players', id, 'profile', tournament],
    queryFn: () => playersApi.getProfile(id, tournament),
    enabled: !!id,
  });
};

export const usePlayerSeasonStats = (
  id: number,
  percentileBasis?: 'group' | 'role',
  tournament: TournamentFilter = 'all'
) => {
  return useQuery({
    queryKey: ['players', id, 'seasonStats', percentileBasis, tournament],
    queryFn: () => playersApi.getSeasonStats(id, percentileBasis, tournament),
    enabled: !!id,
  });
};

export const usePlayerMatchStats = (id: number, tournament: TournamentFilter = 'all') => {
  return useQuery({
    queryKey: ['players', id, 'matchStats', tournament],
    queryFn: () => playersApi.getMatchStats(id, tournament),
    enabled: !!id,
  });
};

export const usePlayerHeatmap = (playerId: number, tournament: TournamentFilter = 'all') => {
  return useQuery({
    queryKey: ['players', playerId, 'heatmap', tournament],
    queryFn: () => playersApi.getHeatmap(playerId, tournament),
    enabled: !!playerId,
    staleTime: 1000 * 60 * 60 * 24,
  });
};

export const usePlayerShotmap = (playerId: number, tournament: TournamentFilter = 'all') => {
  return useQuery({
    queryKey: ['players', playerId, 'shotmap', tournament],
    queryFn: () => playersApi.getShotmap(playerId, tournament),
    enabled: !!playerId,
    staleTime: 1000 * 60 * 60 * 24,
  });
};

export const usePlayerShots = usePlayerShotmap;

export const usePlayerPasses = (
  playerId: number,
  matchId?: number,
  tournament: TournamentFilter = 'all'
) => {
  return useQuery({
    queryKey: ['players', playerId, 'passes', matchId, tournament],
    queryFn: () => playersApi.getPasses(playerId, matchId, tournament),
    enabled: !!playerId,
    staleTime: 1000 * 60 * 60 * 24,
  });
};

export const usePlayerDefending = (playerId: number, tournament: TournamentFilter = 'all') => {
  return useQuery({
    queryKey: ['players', playerId, 'defending', tournament],
    queryFn: () => playersApi.getDefending(playerId, tournament),
    enabled: !!playerId,
    staleTime: 1000 * 60 * 60 * 24,
  });
};

export const usePlayerDefensiveActions = usePlayerDefending;

export const useLeagueRankings = (
  stat: string,
  limit: number = 100,
  positionGroup?: string,
  minMinutes?: number,
  roleGroup?: string,
  tournament: TournamentFilter = 'all',
  excludeGoalkeepers?: boolean
) => {
  return useQuery({
    queryKey: ['rankings', stat, limit, positionGroup, minMinutes, roleGroup, tournament, excludeGoalkeepers],
    queryFn: () =>
      rankingsApi.getTopPlayers(
        stat,
        limit,
        positionGroup,
        minMinutes,
        roleGroup,
        tournament,
        excludeGoalkeepers
      ),
    enabled: !!stat,
    staleTime: 1000 * 60 * 30,
  });
};

export const useTeamNextMatch = (teamId: number | undefined) => {
  return useQuery({
    queryKey: ['teams', teamId, 'nextMatch'],
    queryFn: () => teamsApi.getNextMatch(teamId!),
    enabled: !!teamId,
    retry: false,
  });
};

export const useSimilarPlayers = (
  playerId: number,
  limit: number = 10,
  sameRole?: boolean,
  percentileBasis?: 'group' | 'role',
  tournament: TournamentFilter = 'all'
) => {
  return useQuery({
    queryKey: ['players', playerId, 'similar', limit, sameRole, percentileBasis, tournament],
    queryFn: () => playersApi.getSimilarPlayers(playerId, limit, sameRole, percentileBasis, tournament),
    enabled: !!playerId,
    staleTime: 1000 * 60 * 30,
  });
};
