from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class TeamRef(BaseModel):
    id: int
    name: str
    short_name: Optional[str] = None
    logo_url: Optional[str] = None


class YellowCardsSplit(BaseModel):
    total: int
    first_half: Optional[int] = None
    second_half: Optional[int] = None


class RefereeSummary(BaseModel):
    referee_id: int
    name: str
    slug: Optional[str] = None
    country: str = "Peru"
    category: Optional[str] = "FIFA / CONAR"
    matches_count: int
    stats_matches_count: Optional[int] = None  # matches with match_period_stats available
    stats_1t_matches_count: Optional[int] = None  # matches with 1ST period stats available
    yellow_cards_total: int
    yellow_cards_avg: Optional[float] = None
    red_cards_total: int
    red_cards_avg: Optional[float] = None
    cards_avg: Optional[float] = None  # (yellow + red per match with mps)
    cards_1t_avg: Optional[float] = None  # cards in first half per match with 1ST mps
    cards_2t_avg: Optional[float] = None  # cards in second half per match with 2ND mps
    over_1_5_cards_1t_pct: Optional[float] = None  # percentage of matches with > 1.5 cards in 1T
    over_1_5_cards_1t_count: int = 0  # matches with > 1.5 cards in 1T
    penalties_total: int
    penalties_avg: Optional[float] = None
    fouls_avg: Optional[float] = None
    over_4_5_cards_pct: Optional[float] = None  # percentage of matches with > 4.5 total cards
    home_cards_pct: Optional[float] = None  # cards shown to home team vs total (Bayesian smoothed; None when stats_matches_count == 0)
    sample_label: str = "Suficiente"  # "Suficiente" (>= 3 PJ) o "Muestra en construcción" (< 3 PJ)
    is_sample_sufficient: bool = True  # True si matches_count >= 3


class RefereeMatchItem(BaseModel):
    match_id: int
    date: str
    tournament: str
    round: Optional[int] = None
    home_team: TeamRef
    away_team: TeamRef
    home_score: Optional[int] = None
    away_score: Optional[int] = None
    yellow_cards: Optional[int] = None
    yellow_cards_split: Optional[YellowCardsSplit] = None
    red_cards: Optional[int] = None
    fouls: Optional[int] = None
    penalties: int
    over_4_5_cards: Optional[bool] = None


class RefereeDetailResponse(BaseModel):
    referee: RefereeSummary
    recent_matches: List[RefereeMatchItem]
    total_matches: int
