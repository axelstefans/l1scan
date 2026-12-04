"""Integration tests for `tournament` query parameter ('all' | 'Apertura' | 'Clausura')
across all `/scouting` backend endpoints against `liga1.db` (read-only).
"""

import os
import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

ZUBCZUK_ID = 846373       # Goalkeeper — Deportivo Garcilaso (17 Ap + 17 Cl = 34)
LLIUYA_ID = 846742        # Outfield (CAM) — full-season 2026
ONLY_APERTURA_ID = 932098 # Alexis Rodas — played Apertura only
ONLY_CLAUSURA_ID = 147368 # Gianluca Lapadula — played Clausura only
CLUB_SWITCHER_ID = 973682 # Ricardo Lagos — switched club between Apertura & Clausura

requires_db = pytest.mark.skipif(
    not os.path.exists("liga1.db"),
    reason="liga1.db not available in test environment",
)


@requires_db
@pytest.mark.parametrize(
    "path",
    [
        f"/api/players/{ZUBCZUK_ID}",
        f"/api/players/{ZUBCZUK_ID}/season-stats",
        f"/api/players/{ZUBCZUK_ID}/match-stats",
        f"/api/players/{ZUBCZUK_ID}/heatmap",
        f"/api/players/{ZUBCZUK_ID}/shotmap",
        f"/api/players/{ZUBCZUK_ID}/passes",
        f"/api/players/{ZUBCZUK_ID}/xt-zones",
        f"/api/players/{ZUBCZUK_ID}/defending",
        f"/api/players/{ZUBCZUK_ID}/similar",
        f"/api/players/{ZUBCZUK_ID}/goalkeeper-profile",
        "/api/rankings/players?stat=goals",
    ],
)
def test_invalid_tournament_returns_422(path: str):
    sep = "&" if "?" in path else "?"
    res = client.get(f"{path}{sep}tournament=InvalidCup")
    assert res.status_code == 422


@requires_db
def test_tournament_all_matches_default_for_gk_and_outfield():
    endpoints = [
        f"/api/players/{ZUBCZUK_ID}",
        f"/api/players/{ZUBCZUK_ID}/season-stats",
        f"/api/players/{ZUBCZUK_ID}/season-stats?percentile_basis=role",
        f"/api/players/{ZUBCZUK_ID}/match-stats",
        f"/api/players/{ZUBCZUK_ID}/heatmap",
        f"/api/players/{ZUBCZUK_ID}/passes",
        f"/api/players/{ZUBCZUK_ID}/xt-zones",
        f"/api/players/{ZUBCZUK_ID}/defending",
        f"/api/players/{ZUBCZUK_ID}/similar",
        f"/api/players/{ZUBCZUK_ID}/goalkeeper-profile",
        f"/api/players/{LLIUYA_ID}",
        f"/api/players/{LLIUYA_ID}/season-stats",
        f"/api/players/{LLIUYA_ID}/season-stats?percentile_basis=role",
        f"/api/players/{LLIUYA_ID}/match-stats",
        f"/api/players/{LLIUYA_ID}/heatmap",
        f"/api/players/{LLIUYA_ID}/shotmap",
        f"/api/players/{LLIUYA_ID}/passes",
        f"/api/players/{LLIUYA_ID}/xt-zones",
        f"/api/players/{LLIUYA_ID}/defending",
        f"/api/players/{LLIUYA_ID}/similar",
        "/api/rankings/players?stat=goals&limit=10",
        "/api/rankings/players?stat=goals_prevented_p90&position_group=Goalkeeper&limit=50",
    ]
    for path in endpoints:
        sep = "&" if "?" in path else "?"
        r_default = client.get(path)
        r_all = client.get(f"{path}{sep}tournament=all")
        assert r_default.status_code == 200, f"Default failed on {path}: {r_default.text}"
        assert r_all.status_code == 200, f"All failed on {path}: {r_all.text}"
        assert r_all.json() == r_default.json(), f"Mismatch between default and tournament=all on {path}"


@requires_db
def test_zubczuk_apertura_clausura_consistency():
    # 1. Season stats
    st_ap = client.get(f"/api/players/{ZUBCZUK_ID}/season-stats?tournament=Apertura").json()
    st_cl = client.get(f"/api/players/{ZUBCZUK_ID}/season-stats?tournament=Clausura").json()
    assert st_ap["appearances"] == 17
    assert st_ap["minutes_played"] == 1530
    assert st_ap["saves"] == 52
    assert st_ap["high_claims"] == 14
    assert st_ap["punches"] == 10
    assert st_ap["runs_out"] == 4
    assert st_ap["saved_shots_outside_box"] is None  # Strict NULL semantics

    assert st_cl["appearances"] == 17
    assert st_cl["minutes_played"] == 1530
    assert st_cl["saves"] == 51
    assert st_cl["high_claims"] == 11
    assert st_cl["punches"] == 11
    assert st_cl["runs_out"] == 3
    assert st_cl["saved_shots_outside_box"] is None  # Strict NULL semantics

    # 2. Match stats
    ms_all = client.get(f"/api/players/{ZUBCZUK_ID}/match-stats?tournament=all").json()
    ms_ap = client.get(f"/api/players/{ZUBCZUK_ID}/match-stats?tournament=Apertura").json()
    ms_cl = client.get(f"/api/players/{ZUBCZUK_ID}/match-stats?tournament=Clausura").json()
    assert len(ms_ap) == 17
    assert len(ms_cl) == 17
    assert len(ms_ap) + len(ms_cl) == len(ms_all)

    # 3. Goalkeeper profile (KPIs, shots_faced, sweeper_actions, club_minutes)
    gk_all = client.get(f"/api/players/{ZUBCZUK_ID}/goalkeeper-profile?tournament=all").json()
    gk_ap = client.get(f"/api/players/{ZUBCZUK_ID}/goalkeeper-profile?tournament=Apertura").json()
    gk_cl = client.get(f"/api/players/{ZUBCZUK_ID}/goalkeeper-profile?tournament=Clausura").json()

    assert gk_ap["meta"]["appearances"] == 17
    assert gk_ap["meta"]["minutes_played"] == 1530
    assert gk_ap["meta"]["qualified_gk_count"] == 26
    assert gk_ap["exits_aerial"]["high_claims"] == 14
    assert gk_ap["sweeper_actions"]["summary"]["outside_box_sweeper"] == 7
    assert gk_ap["box_breakdown"]["saves_outside_box"] is None
    assert gk_ap["box_breakdown"]["save_pct_outside_box"] is None

    assert gk_cl["meta"]["appearances"] == 17
    assert gk_cl["meta"]["minutes_played"] == 1530
    assert gk_cl["meta"]["qualified_gk_count"] == 25
    assert gk_cl["exits_aerial"]["high_claims"] == 11
    assert gk_cl["sweeper_actions"]["summary"]["outside_box_sweeper"] == 6
    assert gk_cl["box_breakdown"]["saves_outside_box"] is None

    # Exact additive partitioning: Apertura + Clausura == all
    assert (
        gk_ap["shots_faced"]["summary"]["total_sot"] + gk_cl["shots_faced"]["summary"]["total_sot"]
        == gk_all["shots_faced"]["summary"]["total_sot"]
    )
    assert (
        gk_ap["shots_faced"]["summary"]["saved"] + gk_cl["shots_faced"]["summary"]["saved"]
        == gk_all["shots_faced"]["summary"]["saved"]
    )
    assert (
        gk_ap["shots_faced"]["summary"]["goals_conceded"]
        + gk_cl["shots_faced"]["summary"]["goals_conceded"]
        == gk_all["shots_faced"]["summary"]["goals_conceded"]
    )
    assert (
        len(gk_ap["shots_faced"]["shots"]) + len(gk_cl["shots_faced"]["shots"])
        == len(gk_all["shots_faced"]["shots"])
    )
    assert (
        gk_ap["sweeper_actions"]["summary"]["total_raw"]
        + gk_cl["sweeper_actions"]["summary"]["total_raw"]
        == gk_all["sweeper_actions"]["summary"]["total_raw"]
    )
    assert (
        gk_ap["sweeper_actions"]["summary"]["outside_box_sweeper"]
        + gk_cl["sweeper_actions"]["summary"]["outside_box_sweeper"]
        == gk_all["sweeper_actions"]["summary"]["outside_box_sweeper"]
        == 13
    )

    # 4. Passes additive partitioning
    p_all = client.get(f"/api/players/{ZUBCZUK_ID}/passes?tournament=all").json()
    p_ap = client.get(f"/api/players/{ZUBCZUK_ID}/passes?tournament=Apertura").json()
    p_cl = client.get(f"/api/players/{ZUBCZUK_ID}/passes?tournament=Clausura").json()
    assert len(p_ap) > 0 and len(p_cl) > 0
    assert len(p_ap) + len(p_cl) == len(p_all)

    # 5. Similarity for GK uses proportional minute thresholds (153/306 -> 225 min)
    sim_ap = client.get(f"/api/players/{ZUBCZUK_ID}/similar?tournament=Apertura").json()
    sim_cl = client.get(f"/api/players/{ZUBCZUK_ID}/similar?tournament=Clausura").json()
    assert len(sim_ap) > 0 and len(sim_cl) > 0
    assert all(p["minutes_played"] >= 225 for p in sim_ap)
    assert all(p["minutes_played"] >= 225 for p in sim_cl)


@requires_db
def test_outfield_apertura_clausura_consistency_and_rankings():
    st_ap = client.get(f"/api/players/{LLIUYA_ID}/season-stats?tournament=Apertura").json()
    st_cl = client.get(f"/api/players/{LLIUYA_ID}/season-stats?tournament=Clausura").json()
    st_all = client.get(f"/api/players/{LLIUYA_ID}/season-stats?tournament=all").json()
    assert st_ap["minutes_played"] != st_cl["minutes_played"]
    assert st_ap["minutes_played"] + st_cl["minutes_played"] == st_all["minutes_played"]
    assert st_ap["goals"] + st_cl["goals"] == st_all["goals"]

    # Spatial additive checks
    for ep in ("shotmap", "passes"):
        d_all = client.get(f"/api/players/{LLIUYA_ID}/{ep}?tournament=all").json()
        d_ap = client.get(f"/api/players/{LLIUYA_ID}/{ep}?tournament=Apertura").json()
        d_cl = client.get(f"/api/players/{LLIUYA_ID}/{ep}?tournament=Clausura").json()
        assert len(d_ap) > 0 and len(d_cl) > 0
        assert len(d_ap) + len(d_cl) == len(d_all)

    def_all = client.get(f"/api/players/{LLIUYA_ID}/defending?tournament=all").json()
    def_ap = client.get(f"/api/players/{LLIUYA_ID}/defending?tournament=Apertura").json()
    def_cl = client.get(f"/api/players/{LLIUYA_ID}/defending?tournament=Clausura").json()
    for key in ("defensive_actions", "dribbles", "ball_carries"):
        assert len(def_ap[key]) + len(def_cl[key]) == len(def_all[key])

    xt_all = client.get(f"/api/players/{LLIUYA_ID}/xt-zones?tournament=all").json()
    xt_ap = client.get(f"/api/players/{LLIUYA_ID}/xt-zones?tournament=Apertura").json()
    xt_cl = client.get(f"/api/players/{LLIUYA_ID}/xt-zones?tournament=Clausura").json()
    assert abs((xt_ap["xt_total_pos"] + xt_cl["xt_total_pos"]) - xt_all["xt_total_pos"]) < 1e-6
    assert xt_ap["minutes_played"] + xt_cl["minutes_played"] == xt_all["minutes_played"]

    # Rankings proportional thresholds & GK goals_prevented_p90 (153/306 -> 225 min)
    rk_ap = client.get("/api/rankings/players?stat=goals&tournament=Apertura&limit=20").json()
    rk_cl = client.get("/api/rankings/players?stat=goals&tournament=Clausura&limit=20").json()
    assert len(rk_ap) == 20 and len(rk_cl) == 20
    assert all(r["minutes_played"] >= 225 for r in rk_ap)
    assert all(r["minutes_played"] >= 225 for r in rk_cl)
    assert [r["player_id"] for r in rk_ap] != [r["player_id"] for r in rk_cl]

    gk_rk_ap = client.get(
        "/api/rankings/players?stat=goals_prevented_p90&position_group=Goalkeeper&tournament=Apertura&limit=50"
    ).json()
    gk_rk_cl = client.get(
        "/api/rankings/players?stat=goals_prevented_p90&position_group=Goalkeeper&tournament=Clausura&limit=50"
    ).json()
    assert len(gk_rk_ap) == 26
    assert len(gk_rk_cl) == 25
    assert all(r["minutes_played"] >= 225 for r in gk_rk_ap)
    assert all(r["minutes_played"] >= 225 for r in gk_rk_cl)


@requires_db
def test_tournament_heatmap_synthesis_schema_and_bounds():
    for pid in (ZUBCZUK_ID, LLIUYA_ID):
        r_all = client.get(f"/api/players/{pid}/heatmap?tournament=all")
        r_ap = client.get(f"/api/players/{pid}/heatmap?tournament=Apertura")
        r_cl = client.get(f"/api/players/{pid}/heatmap?tournament=Clausura")
        assert r_all.headers.get("X-Heatmap-Source") == "sofascore_heatmap"
        assert r_ap.headers.get("X-Heatmap-Source") == "event_aggregate"
        assert r_cl.headers.get("X-Heatmap-Source") == "event_aggregate"
        hm_all = r_all.json()
        hm_ap = r_ap.json()
        hm_cl = r_cl.json()
        assert len(hm_all) > 0 and len(hm_ap) > 0 and len(hm_cl) > 0
        expected_keys = {"x", "y", "count", "source"}
        for pt in hm_all[:20]:
            assert set(pt.keys()) == expected_keys
            assert pt["source"] == "sofascore_heatmap"
        for pt in hm_ap[:20] + hm_cl[:20]:
            assert set(pt.keys()) == expected_keys
            assert pt["source"] == "event_aggregate"
            assert isinstance(pt["x"], int) and 0 <= pt["x"] <= 100
            assert isinstance(pt["y"], int) and 0 <= pt["y"] <= 100
            assert isinstance(pt["count"], int) and pt["count"] >= 1


@requires_db
def test_single_tournament_players_and_club_switcher_never_500():
    # Played Apertura only -> querying Clausura must return clean 200 with 0 minutes / empty arrays
    for pid, missing_t in ((ONLY_APERTURA_ID, "Clausura"), (ONLY_CLAUSURA_ID, "Apertura")):
        r_prof = client.get(f"/api/players/{pid}?tournament={missing_t}")
        assert r_prof.status_code == 200

        r_stats = client.get(f"/api/players/{pid}/season-stats?tournament={missing_t}")
        assert r_stats.status_code == 200
        body = r_stats.json()
        assert body["minutes_played"] == 0
        assert body["appearances"] == 0
        assert body["goals"] is None
        assert body["rating"] is None

        for ep in ("match-stats", "heatmap", "shotmap", "passes", "similar"):
            r = client.get(f"/api/players/{pid}/{ep}?tournament={missing_t}")
            assert r.status_code == 200, f"Failed {ep} for {pid} in {missing_t}: {r.text}"
            assert r.json() == []

        r_def = client.get(f"/api/players/{pid}/defending?tournament={missing_t}")
        assert r_def.status_code == 200
        assert r_def.json() == {"defensive_actions": [], "dribbles": [], "ball_carries": []}

        r_xt = client.get(f"/api/players/{pid}/xt-zones?tournament={missing_t}")
        assert r_xt.status_code == 200
        assert r_xt.json()["minutes_played"] == 0
        assert r_xt.json()["xt_total_pos"] == 0.0

    # Single-tournament GK (Carlos Mosquera 894214: Apertura only) querying Clausura -> clean 200
    r_gk_empty = client.get("/api/players/894214/goalkeeper-profile?tournament=Clausura")
    assert r_gk_empty.status_code == 200
    gk_empty = r_gk_empty.json()
    assert gk_empty["meta"]["minutes_played"] == 0
    assert gk_empty["meta"]["appearances"] == 0
    assert gk_empty["box_breakdown"]["saves_inside_box"] is None
    assert gk_empty["shots_faced"]["shots"] == []
    assert gk_empty["sweeper_actions"]["events"] == []

    # Club switcher returns distinct clubs per tournament
    p_ap = client.get(f"/api/players/{CLUB_SWITCHER_ID}?tournament=Apertura").json()
    p_cl = client.get(f"/api/players/{CLUB_SWITCHER_ID}?tournament=Clausura").json()
    assert p_ap["team"]["team_id"] != p_cl["team"]["team_id"]
