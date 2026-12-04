import sqlite3
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query

from ..core.database import get_db
from ..core.tournaments import TournamentParam, resolve_min_minutes
from ..schemas.ranking import PlayerRankingEntry
from ..repositories import ranking_repo

router = APIRouter(prefix="/rankings", tags=["Rankings"])

@router.get("/players", response_model=List[PlayerRankingEntry])
def get_player_rankings(
    stat: str = Query(..., description="The statistic to rank by (e.g. goals, rating)"),
    limit: int = Query(10, ge=1, le=500, description="Number of players to return"),
    position_group: Optional[str] = Query(None, description="Filter by position group (e.g. Defender, Midfielder, Forward, Goalkeeper)"),
    min_minutes: Optional[int] = Query(None, ge=0, description="Minimum minutes played threshold (defaults to 450 all, 225 Apertura, 225 Clausura)"),
    role_group: Optional[str] = Query(None, description="Filter by tactical role group (e.g. 'Full Back', 'Centre Back', 'Defensive Mid', 'Central Mid', 'Attacking Mid')"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    exclude_goalkeepers: bool = Query(False, description="Exclude goalkeepers from rankings (default: False)"),
    db: sqlite3.Connection = Depends(get_db)
):
    """Get league-wide player rankings for a specific statistic with qualification threshold and per-90 normalization."""
    effective_min = resolve_min_minutes(tournament, min_minutes)
    try:
        return ranking_repo.get_player_rankings(
            db=db,
            stat=stat,
            limit=limit,
            position_group=position_group,
            min_minutes=effective_min,
            role_group=role_group,
            tournament=tournament,
            exclude_goalkeepers=exclude_goalkeepers,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
