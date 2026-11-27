import { useEffect, useState } from 'react';
import axios from 'axios';
import { apiClient } from '../../../services/api/apiClient';
import type { TournamentFilter } from '../tournamentFilter';
import type { GoalkeeperProfile } from './gkTypes';

export interface UseGoalkeeperScoutingDataResult {
  gkProfile: GoalkeeperProfile | null;
  loading: boolean;
  error: string | null;
}

export function useGoalkeeperScoutingData(
  playerId: number | null | undefined,
  isGoalkeeper: boolean,
  tournament: TournamentFilter = 'all'
): UseGoalkeeperScoutingDataResult {
  const [gkProfile, setGkProfile] = useState<GoalkeeperProfile | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isGoalkeeper || !playerId) {
      setGkProfile(null);
      setLoading(false);
      setError(null);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    apiClient
      .get<GoalkeeperProfile>(`/players/${playerId}/goalkeeper-profile`, {
        params: tournament !== 'all' ? { tournament } : undefined,
        signal: controller.signal,
      })
      .then((res) => {
        if (!controller.signal.aborted) {
          setGkProfile(res.data);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || axios.isCancel(err)) {
          return;
        }
        const message = err instanceof Error ? err.message : 'Failed to load goalkeeper profile';
        setGkProfile(null);
        setError(message);
        setLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [playerId, isGoalkeeper, tournament]);

  return { gkProfile, loading, error };
}
