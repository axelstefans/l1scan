import sqlite3
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, status, Query

from ..core.database import get_db
from ..core.tournaments import TournamentParam, resolve_heatmap_source, resolve_min_minutes
from ..schemas.player import (
    PlayerProfile,
    PlayerSeasonStats,
    PlayerMatchStats,
    PlayerSearchResult,
    PlayerHeatmapPoint,
    PlayerPass,
    PlayerShot,
    SimilarPlayer,
    PlayerXtZonesResponse,
)
from ..repositories import player_repo, gk_repo

router = APIRouter(prefix="/players", tags=["Players"])

@router.get("/search", response_model=List[PlayerSearchResult])
def search_players(q: str, db: sqlite3.Connection = Depends(get_db)):
    """Search for players by name."""
    if not q or len(q) < 2:
        return []
    return player_repo.search_players(db, q)

@router.get("/{player_id}", response_model=PlayerProfile)
def get_player(
    player_id: int,
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get player profile and current team info."""
    profile = player_repo.get_player_profile(db, player_id, tournament=tournament)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")
    return profile

@router.get("/{player_id}/season-stats", response_model=PlayerSeasonStats)
def get_player_season_stats(
    player_id: int,
    percentile_basis: str = Query("group", description="Percentile basis: 'group' (default) or 'role'"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db)
):
    """Get player's season aggregate statistics."""
    if percentile_basis not in ("group", "role"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="percentile_basis must be 'group' or 'role'")
    stats = player_repo.get_player_season_stats(
        db, player_id, percentile_basis=percentile_basis, tournament=tournament
    )
    if not stats:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Season stats not found for player")
    return stats

@router.get("/{player_id}/match-stats", response_model=List[PlayerMatchStats])
def get_player_match_stats(
    player_id: int,
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get player's match-by-match statistics."""
    profile = player_repo.get_player_profile(db, player_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    return player_repo.get_player_match_stats(db, player_id, tournament=tournament)

@router.get("/{player_id}/heatmap", response_model=List[PlayerHeatmapPoint])
def get_player_heatmap(
    player_id: int,
    response: Response,
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get player's season/tournament heatmap coordinates with provenance (`source` + `X-Heatmap-Source`)."""
    profile = player_repo.get_player_profile(db, player_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    response.headers["X-Heatmap-Source"] = resolve_heatmap_source(tournament)
    return player_repo.get_player_heatmap(db, player_id, tournament=tournament)

@router.get("/{player_id}/shotmap", response_model=List[PlayerShot])
def get_player_shotmap(
    player_id: int,
    season_id: Optional[int] = None,
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get player's shot map with coordinates and precalculated expected goals (xG)."""
    profile = player_repo.get_player_profile(db, player_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    return player_repo.get_player_shotmap(db, player_id, season_id, tournament=tournament)

@router.get("/{player_id}/passes", response_model=List[PlayerPass])
def get_player_passes(
    player_id: int,
    match_id: Optional[int] = None,
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get player's spatial pass data."""
    profile = player_repo.get_player_profile(db, player_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    return player_repo.get_player_passes(db, player_id, match_id, tournament=tournament)

@router.get("/{player_id}/xt-zones", response_model=PlayerXtZonesResponse)
def get_player_xt_zones(
    player_id: int,
    match_id: Optional[int] = Query(None, description="Optional match ID filter"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get precalculated Markovian xT season summary and 12x8 origin-cell breakdown."""
    zones = player_repo.get_player_xt_zones(db, player_id, match_id=match_id, tournament=tournament)
    if not zones:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")
    return zones

@router.get("/{player_id}/defending", response_model=Dict[str, List[Dict[str, Any]]])
def get_player_defending(
    player_id: int,
    season_id: Optional[int] = Query(None, description="Filter by season ID (defaults to latest)"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db)
):
    """Get player's spatial defensive actions and dribbles."""
    profile = player_repo.get_player_profile(db, player_id)
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    return player_repo.get_player_defending_stats(db, player_id, season_id, tournament=tournament)

@router.get("/{player_id}/similar", response_model=List[SimilarPlayer])
def get_similar_players(
    player_id: int,
    limit: int = Query(10, ge=1, le=50, description="Maximum number of similar players to return"),
    min_minutes: Optional[int] = Query(None, ge=0, description="Minimum minutes played for candidates (defaults to 450 all, 225 Apertura, 225 Clausura)"),
    same_role: bool = Query(False, description="Filter candidates by the same tactical role group if qualified"),
    percentile_basis: str = Query("group", description="Percentile basis: 'group' (default) or 'role'"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db)
):
    """Find players with the most similar percentile performance profiles."""
    if percentile_basis not in ("group", "role"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="percentile_basis must be 'group' or 'role'")
    effective_min = resolve_min_minutes(tournament, min_minutes)
    similar = player_repo.get_similar_players(
        db,
        player_id,
        limit=limit,
        min_minutes=effective_min,
        same_role=same_role,
        percentile_basis=percentile_basis,
        tournament=tournament,
    )
    if similar is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")
    return similar


@router.get("/{player_id}/goalkeeper-profile", response_model=Dict[str, Any])
def get_goalkeeper_profile(
    player_id: int,
    season_id: Optional[int] = Query(None, description="Optional season ID filter (defaults to latest)"),
    tournament: TournamentParam = Query("all", description="Tournament filter: 'all', 'Apertura', or 'Clausura'"),
    db: sqlite3.Connection = Depends(get_db),
):
    """Get dedicated 7-section goalkeeper scouting profile."""
    try:
        profile = gk_repo.get_goalkeeper_profile(
            db, player_id, season_id=season_id, tournament=tournament
        )
    except gk_repo.NotGoalkeeperError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goalkeeper profile not found")
    return profile
