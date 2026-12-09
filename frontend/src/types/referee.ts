export interface TeamRef {
  id: number;
  name: string;
  short_name?: string | null;
  logo_url?: string | null;
}

export interface YellowCardsSplit {
  total: number;
  first_half: number | null;
  second_half: number | null;
}

export interface RefereeSummary {
  referee_id: number;
  name: string;
  slug?: string | null;
  country: string;
  category?: string | null;
  matches_count: number;
  stats_matches_count?: number | null;
  stats_1t_matches_count?: number | null;
  yellow_cards_total: number;
  yellow_cards_avg: number | null;
  red_cards_total: number;
  red_cards_avg: number | null;
  cards_avg: number | null;
  cards_1t_avg: number | null;
  cards_2t_avg: number | null;
  over_1_5_cards_1t_pct: number | null;
  over_1_5_cards_1t_count: number;
  penalties_total: number;
  penalties_avg: number | null;
  fouls_avg: number | null;
  over_4_5_cards_pct: number | null;
  home_cards_pct: number | null;
  sample_label?: string;
  is_sample_sufficient?: boolean;
}

export interface RefereeMatchItem {
  match_id: number;
  date: string;
  tournament: string;
  round?: number | null;
  home_team: TeamRef;
  away_team: TeamRef;
  home_score: number | null;
  away_score: number | null;
  yellow_cards: number | null;
  yellow_cards_split?: YellowCardsSplit | null;
  red_cards: number | null;
  fouls: number | null;
  penalties: number;
  over_4_5_cards: boolean | null;
}

export interface RefereeDetailResponse {
  referee: RefereeSummary;
  recent_matches: RefereeMatchItem[];
  total_matches: number;
}
