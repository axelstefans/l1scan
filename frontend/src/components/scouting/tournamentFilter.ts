export type TournamentFilter = 'all' | 'Apertura' | 'Clausura';

export const LEAGUE_KEY_ALL = 'liga1_2026';
export const LEAGUE_KEY_APERTURA = 'liga1_apertura';
export const LEAGUE_KEY_CLAUSURA = 'liga1_clausura';

export const TOURNAMENT_MIN_MINUTES: Record<TournamentFilter, number> = {
  all: 450,
  Apertura: 225,
  Clausura: 225,
};

/**
 * Clean state transition for the 3 tournament checkboxes (`Liga 1 (2026)`,
 * `Torneo Apertura`, `Torneo Clausura`) without ever leaving an empty selection:
 * - Selecting `Liga 1 (2026)` -> `['liga1_2026']` (full season).
 * - Selecting only Apertura -> `['liga1_apertura']`.
 * - Selecting only Clausura -> `['liga1_clausura']`.
 * - Selecting BOTH Apertura and Clausura, or unchecking the last active box -> `['liga1_2026']`.
 */
export function resolveNextSelectedLeagues(prev: string[], clicked: string): string[] {
  if (clicked === LEAGUE_KEY_ALL) {
    return [LEAGUE_KEY_ALL];
  }

  if (clicked === LEAGUE_KEY_APERTURA || clicked === LEAGUE_KEY_CLAUSURA) {
    const activeSplits = new Set(
      prev.filter((k) => k === LEAGUE_KEY_APERTURA || k === LEAGUE_KEY_CLAUSURA)
    );
    if (activeSplits.has(clicked)) {
      activeSplits.delete(clicked);
    } else {
      activeSplits.add(clicked);
    }

    if (activeSplits.size === 0 || activeSplits.size === 2) {
      return [LEAGUE_KEY_ALL];
    }
    return Array.from(activeSplits);
  }

  return prev.length > 0 ? prev : [LEAGUE_KEY_ALL];
}

export function deriveTournamentParam(selectedLeagues: string[]): TournamentFilter {
  const hasAll = selectedLeagues.includes(LEAGUE_KEY_ALL);
  const hasApertura = selectedLeagues.includes(LEAGUE_KEY_APERTURA);
  const hasClausura = selectedLeagues.includes(LEAGUE_KEY_CLAUSURA);

  if (!hasAll && hasApertura && !hasClausura) return 'Apertura';
  if (!hasAll && hasClausura && !hasApertura) return 'Clausura';
  return 'all';
}

export function getTournamentMinMinutes(tournament: TournamentFilter): number {
  return TOURNAMENT_MIN_MINUTES[tournament];
}
