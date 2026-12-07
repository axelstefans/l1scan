import argparse
import logging
import os
import sys

# Setup logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)

from scraper.db import get_connection, run_migrations
from scraper.config import DB_PATH
from scraper.http_client import SofaScoreAPIClient

# Import pipeline steps
from scraper.sources.teams import scrape_and_store_teams
from scraper.sources.squads import scrape_and_store_squads
from scraper.sources.season_stats import scrape_and_store_season_stats
from scraper.sources.matches import scrape_and_store_matches
from scraper.sources.match_stats import scrape_and_store_match_stats
from scraper.sources.transfermarkt import scrape_and_store_market_values
from scraper.sources.spatial import scrape_and_store_spatial_events
from scraper.sources.shotmap import scrape_and_store_shotmaps
from scraper.sources.percentiles import compute_and_store_percentiles
from scraper.sources.role_percentiles import compute_and_store_role_percentiles
from scraper.sources.xt_aggregation import compute_and_store_xt
from scraper.sources.xt_percentiles import compute_and_store_xt_percentiles
from scraper.sources.tournament_stats import compute_all_tournament_tables
from api.core.roles import (
    refresh_player_role_groups,
    refresh_player_tournament_role_groups,
)
from scraper.sources.heatmap import scrape_and_store_heatmaps
from scraper.sources.match_period_stats import scrape_and_store_match_period_stats
from scraper.sources.team_metrics import recompute_all_team_metrics, recompute_match_team_metrics
from scraper.sources.referees import scrape_and_store_referees
from scripts.sync_discovered_matches import run_sync, print_summary_report

import LanusStats as ls

logger = logging.getLogger("scraper.run")

def main(argv=None):
    parser = argparse.ArgumentParser(description="Liga 1 Peruana Data Pipeline")
    parser.add_argument("--teams-only", action="store_true", help="Run only the teams pipeline step")
    parser.add_argument("--squads-only", action="store_true", help="Run only the squads pipeline step")
    parser.add_argument("--season-stats-only", action="store_true", help="Run only the season stats pipeline step")
    parser.add_argument("--matches-only", action="store_true", help="Run only the matches pipeline step")
    parser.add_argument("--match-stats-only", action="store_true", help="Run only the match stats pipeline step")
    parser.add_argument("--rematch-stats", action="store_true", help="Clear existing match stats and re-scrape them")
    parser.add_argument("--transfermarkt-only", action="store_true", help="Run only the transfermarkt pipeline step")
    parser.add_argument("--spatial-only", action="store_true", help="Run only the spatial events (passes) pipeline step")
    parser.add_argument("--shotmap-only", action="store_true", help="Run only the shotmap pipeline step")
    parser.add_argument("--percentiles-only", action="store_true", help="Run only the percentiles calculation pipeline step")
    parser.add_argument("--xt-only", action="store_true", help="Run only the Expected Threat (xT) calculation pipeline step")
    parser.add_argument("--tournament-stats-only", action="store_true", help="Run only the Apertura/Clausura tournament stats, xT, and percentiles step")
    parser.add_argument("--heatmaps-only", action="store_true", help="Run only the heatmaps pipeline step")
    parser.add_argument("--period-stats-only", action="store_true", help="Run only the match period stats pipeline step")
    parser.add_argument("--team-metrics-only", action="store_true", help="Run only the team match metrics calculation pipeline step")
    parser.add_argument("--referees-only", action="store_true", help="Run only the referee ingestion pipeline step")
    parser.add_argument("--flashscore-only", action="store_true", help="Run only the Flashscore match team stats synchronization step")
    parser.add_argument("--flashscore-limit", type=int, default=None, help="Maximum number of Flashscore matches to process in this run")
    parser.add_argument("--flashscore-dry-run", action="store_true", help="Run Flashscore discovery and check pending matches without downloading stats")
    parser.add_argument("--flashscore-discover-teams", action="store_true", help="Discover historical Liga 1 2026 Flashscore matches by scanning all 18 club results pages")
    parser.add_argument("--test-mode", action="store_true", help="Run step in test mode (e.g. process only 1 match)")
    parser.add_argument("--target-match", type=int, help="Optional match ID to target for single match runs")
    parser.add_argument("--full", action="store_true", help="Run the full pipeline")
    
    args = parser.parse_args(argv)
    
    if not any(vars(args).values()):
        parser.print_help()
        sys.exit(1)

    logger.info("Starting Liga 1 Data Pipeline...")
    
    # Ensure migrations are run
    migrations_dir = os.path.join(os.path.dirname(__file__), '..', 'migrations')
    if not os.path.exists(migrations_dir):
        logger.error(f"Migrations directory not found at {migrations_dir}")
        sys.exit(1)
        
    conn = get_connection(DB_PATH)
    run_migrations(conn, migrations_dir)
    
    api_client = SofaScoreAPIClient()
    
    # We fetch teams upfront if needed by subsequent steps
    teams = []
    matches = []
    
    if args.teams_only or args.full or args.squads_only or args.transfermarkt_only:
        teams = scrape_and_store_teams(conn, api_client)
        
    if args.squads_only or args.full:
        scrape_and_store_squads(conn, api_client, teams)
        
    if args.season_stats_only or args.full:
        scrape_and_store_season_stats(conn, api_client)
        
    if args.matches_only or args.full or args.match_stats_only or args.rematch_stats or args.spatial_only or args.shotmap_only or args.period_stats_only:
        matches = scrape_and_store_matches(conn, api_client)
        if args.target_match:
            matches = [m for m in matches if m["match_id"] == args.target_match]
        
    if args.rematch_stats:
        logger.info("Clearing existing match stats data for re-scraping...")
        conn.execute("DELETE FROM player_match_stats")
        conn.execute("DELETE FROM scrape_log WHERE resource_type = 'match_stats'")
        args.match_stats_only = True
        
    if args.match_stats_only or args.full:
        scrape_and_store_match_stats(conn, api_client.sofascore, matches)
        refresh_player_role_groups(conn)
        refresh_player_tournament_role_groups(conn)

    if args.period_stats_only or args.full:
        scrape_and_store_match_period_stats(conn, api_client, matches, test_mode=args.test_mode)
            
    if args.referees_only or args.full:
        logger.info("Starting referee assignment and officials synchronization...")
        scrape_and_store_referees(conn, api_client=api_client)

    if args.transfermarkt_only or args.full:
        logger.info("Initialising LanusStats Transfermarkt module...")
        tm_lanus = ls.Transfermarkt()
        scrape_and_store_market_values(conn, tm_lanus, teams)
        
    if args.spatial_only or args.full:
        scrape_and_store_spatial_events(conn, api_client, matches)
        refresh_player_role_groups(conn)
        refresh_player_tournament_role_groups(conn)

    if args.shotmap_only or args.full:
        scrape_and_store_shotmaps(conn, api_client, test_mode=False)

    if args.team_metrics_only or args.full:
        if args.target_match:
            recompute_match_team_metrics(conn, args.target_match)
        else:
            recompute_all_team_metrics(conn)

    if args.xt_only or args.full or args.team_metrics_only:
        compute_and_store_xt(conn)

    if args.percentiles_only or args.full:
        compute_and_store_percentiles(conn)
        compute_and_store_role_percentiles(conn)
        compute_and_store_xt_percentiles(conn)
    elif args.xt_only:
        compute_and_store_xt_percentiles(conn)

    if args.tournament_stats_only or args.full:
        compute_all_tournament_tables(
            conn,
            require_lineups_cache=bool(args.tournament_stats_only),
        )

    if args.heatmaps_only or args.full:
        scrape_and_store_heatmaps(conn, api_client)

    if args.flashscore_only or args.flashscore_dry_run or args.flashscore_discover_teams or args.full:
        logger.info("Starting Flashscore match team statistics synchronization...")
        sync_kwargs = {
            "db_path": DB_PATH,
            "limit": args.flashscore_limit,
            "dry_run": args.flashscore_dry_run,
            "auto_discover": True,
        }
        if args.flashscore_discover_teams:
            sync_kwargs["discover_teams"] = True
        summary = run_sync(**sync_kwargs)
        print_summary_report(summary)

    logger.info("Pipeline run complete.")
    conn.close()
    api_client.close()

if __name__ == "__main__":
    main()
