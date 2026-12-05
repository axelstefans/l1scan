import { useQuery } from '@tanstack/react-query';
import {
  teamsApi,
  TeamFlashscoreSummaryResponse,
  type VenueFilter,
  type ContextFilter,
} from '../services/api';

/**
 * Custom hook to fetch aggregated Flashscore team statistics (1T vs 2T splits,
 * territorial metrics, and goalkeeper shot-stopping efficiency).
 *
 * @param teamId Internal team ID (or null/undefined when unselected).
 * @param tournament Optional tournament filter ('all', 'Apertura', or 'Clausura').
 * @param venue Optional venue filter ('all', 'home', or 'away').
 * @param contextFilter Optional competitive context filter.
 * @returns TanStack React Query result containing TeamFlashscoreSummaryResponse.
 */
export const useTeamFlashscoreSummary = (
  teamId: number | null | undefined,
  tournament?: string,
  venue: VenueFilter = 'all',
  contextFilter: ContextFilter = 'all'
) => {
  return useQuery<TeamFlashscoreSummaryResponse>({
    queryKey: ['teamFlashscoreSummary', teamId, tournament ?? 'all', venue, contextFilter],
    queryFn: () => teamsApi.getTeamFlashscoreSummary(teamId!, tournament, venue, contextFilter),
    enabled: Boolean(teamId),
    staleTime: 1000 * 60 * 15, // 15 minutes
  });
};

export default useTeamFlashscoreSummary;
