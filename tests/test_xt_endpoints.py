import os
import sys
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from api.main import app

client = TestClient(app)


def test_1_player_xt_zones_souza_200_and_exact_sum():
    """1. GET /api/v1/players/924895/xt-zones responde 200, 96 celdas, p90≈0.519 y suma exacta."""
    resp = client.get("/api/v1/players/924895/xt-zones")
    assert resp.status_code == 200
    data = resp.json()

    assert data["player_id"] == 924895
    assert data["model_version"] == "v1.0-xt"
    assert len(data["cells"]) == 96
    assert abs(data["xt_total_pos_p90"] - 0.519) <= 0.001

    cells_sum_pos = sum(c["xt_total_pos"] for c in data["cells"])
    assert abs(cells_sum_pos - data["xt_total_pos"]) < 1e-6

    cells_sum_net = sum(c["xt_total_net"] for c in data["cells"])
    assert abs(cells_sum_net - data["xt_total_net"]) < 1e-6

    # Ordered by (col_idx, row_idx)
    coords = [(c["col_idx"], c["row_idx"]) for c in data["cells"]]
    assert coords == sorted(coords)


def test_2_player_xt_zones_nonexistent_returns_404():
    """2. GET /api/v1/players/999999999/xt-zones responde 404."""
    resp = client.get("/api/v1/players/999999999/xt-zones")
    assert resp.status_code == 404


def test_3_player_season_stats_includes_xt_fields_and_percentiles():
    """3. GET /api/v1/players/924895/season-stats?percentile_basis=role incluye xt_total_pos_p90 y xt_total_pos_pct."""
    resp = client.get("/api/v1/players/924895/season-stats?percentile_basis=role")
    assert resp.status_code == 200
    data = resp.json()

    assert data["xt_total_pos_p90"] is not None
    assert abs(data["xt_total_pos_p90"] - 0.519) <= 0.001
    assert data["xt_pass_pos_p90"] is not None
    assert data["xt_carry_pos_p90"] is not None
    assert data["xt_total_net_p90"] is not None
    assert data["xt_total_pos_pct"] is not None
    assert data["xt_pass_pos_pct"] is not None
    assert data["xt_carry_pos_pct"] is not None
    assert 0.0 <= data["xt_total_pos_pct"] <= 100.0


def test_4_rankings_players_xt_total_pos_p90_souza_first():
    """4. GET /api/v1/rankings/players?stat=xt_total_pos_p90&min_minutes=450&limit=5 lidera Cristian Souza."""
    resp = client.get("/api/v1/rankings/players?stat=xt_total_pos_p90&min_minutes=450&limit=5")
    assert resp.status_code == 200
    data = resp.json()

    assert len(data) == 5
    top = data[0]
    assert top["rank"] == 1
    assert top["player_id"] == 924895
    assert abs(float(top["value"]) - 0.519) <= 0.001

    # Verify supporting xT ranking stats also respond 200
    for stat in ("xt_pass_pos_p90", "xt_carry_pos_p90", "xt_total_net_p90"):
        r2 = client.get(f"/api/v1/rankings/players?stat={stat}&min_minutes=450&limit=5")
        assert r2.status_code == 200
        assert len(r2.json()) == 5


def test_5_teams_metrics_includes_non_null_xt_for_2026_clubs():
    """5. GET /api/v1/teams/metrics incluye xt_total_pos y xt_against_pos no nulos para los clubes de 2026."""
    resp = client.get("/api/v1/teams/metrics")
    assert resp.status_code == 200
    data = resp.json()

    assert len(data) == 18
    for team in data:
        assert team["xt_total_pos"] is not None
        assert team["xt_against_pos"] is not None
        assert team["xt_pass_pos"] is not None
        assert team["xt_carry_pos"] is not None
        assert team["xt_total_net"] is not None
        assert team["xt_against_net"] is not None
        assert team["xt_total_pos"] > 0.0
        assert team["xt_against_pos"] > 0.0

    # Check Golden Set clubs average over 33 spatial matches
    uni = next(t for t in data if t["team_id"] == 2305)
    assert abs(uni["xt_total_pos_pg"] - 1.946) <= 0.002
    al = next(t for t in data if t["team_id"] == 2311)
    assert abs(al["xt_total_pos_pg"] - 1.934) <= 0.002
