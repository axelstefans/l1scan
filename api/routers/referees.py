"""
FastAPI router for referee statistics and profile analytics.
"""

import sqlite3
from typing import List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..core.database import get_db
from ..schemas.referee import RefereeSummary, RefereeMatchItem, RefereeDetailResponse
from ..repositories.referee_repo import (
    ACTIVE_SEASON_ID,
    get_referees_summary,
    get_referee_matches,
    get_referee_detail,
)

router = APIRouter(prefix="/referees", tags=["Referees"])
RefereeScope = Literal["season", "all"]


@router.get("", response_model=List[RefereeSummary])
def list_referees(
    tournament: Optional[str] = Query(None, description="Filter by tournament ('all', 'Apertura', or 'Clausura')"),
    min_matches: int = Query(default=3, ge=1, description="Minimum matches directed to include referee in summary"),
    db: sqlite3.Connection = Depends(get_db)
):
    """
    Get summary list of referees with aggregate disciplinary and match statistics.
    """
    return get_referees_summary(db=db, tournament=tournament, min_matches=min_matches)


@router.get("/{referee_id}", response_model=RefereeDetailResponse)
def get_referee(
    referee_id: int,
    limit: Optional[int] = Query(5, description="Number of recent matches to return (use 0 or null for all)"),
    tournament: Optional[str] = Query(None, description="Filter by tournament ('all', 'Apertura', or 'Clausura')"),
    scope: RefereeScope = Query("season", description="Aggregation scope: 'season' (season_id=88529, default) or 'all'"),
    db: sqlite3.Connection = Depends(get_db)
):
    """
    Get referee profile, aggregate averages, and recent match details synchronized with RefereeTable filters.
    """
    detail = get_referee_detail(
        db=db,
        referee_id=referee_id,
        limit=limit,
        tournament=tournament,
        scope=scope,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Referee with ID {referee_id} not found",
        )
    return detail


@router.get("/{referee_id}/matches", response_model=List[RefereeMatchItem])
def get_referee_match_history(
    referee_id: int,
    limit: Optional[int] = Query(None, description="Limit number of matches returned"),
    tournament: Optional[str] = Query(None, description="Filter by tournament ('all', 'Apertura', or 'Clausura')"),
    scope: RefereeScope = Query("season", description="Filter scope: 'season' (season_id=88529, default) or 'all'"),
    db: sqlite3.Connection = Depends(get_db)
):
    """
    Get full or paginated match history for a specific referee.
    """
    season_id = ACTIVE_SEASON_ID if scope == "season" else None
    return get_referee_matches(
        db=db,
        referee_id=referee_id,
        limit=limit,
        season_id=season_id,
        tournament=tournament,
    )
