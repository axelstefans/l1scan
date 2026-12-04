import sqlite3
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.config import settings
from .core.roles import init_roles_schema
from .routers import players, teams, rankings, matches, referees

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Data API for L1Scan Dashboard"
)

@app.on_event("startup")
def on_startup():
    try:
        conn = sqlite3.connect(settings.DB_PATH)
        init_roles_schema(conn)
        conn.close()
    except Exception as e:
        logger.warning(f"Could not initialize roles schema on startup: {e}")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"], # Dashboard is read-only + POST for simulate
    allow_headers=["*"],
    expose_headers=["X-Heatmap-Source"],
)

# Include routers
app.include_router(players.router, prefix="/api/v1")
app.include_router(teams.router, prefix="/api/v1")
app.include_router(rankings.router, prefix="/api/v1")
app.include_router(matches.router, prefix="/api/v1")
app.include_router(referees.router, prefix="/api/v1")

# Also mount under /api prefix for convenient direct routing
app.include_router(players.router, prefix="/api")
app.include_router(teams.router, prefix="/api")
app.include_router(rankings.router, prefix="/api")
app.include_router(matches.router, prefix="/api")
app.include_router(referees.router, prefix="/api")


@app.get("/health")
def health_check():
    """Basic health check endpoint."""
    return {"status": "ok", "version": settings.VERSION}
