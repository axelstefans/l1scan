"""
Synthetic in-memory unit tests for Similarity Engine v2 (M3b: 100 - RMSE, 15 metrics
with xt_carry_pos_pct, unlocked cross-position_group role cohort, homogeneous psp/psrp
basis, and min_minutes=450 candidate threshold).

No dependency on `liga1.db`.
"""

import os
import sys
import sqlite3
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.main import app
from api.core.database import get_db
from api.repositories import player_repo, similarity_repo


EXPECTED_KEYS = {
    "player_id",
    "name",
    "team_name",
    "team_id",
    "position",
    "role_group",
    "similarity_pct",
    "minutes_played",
    "shirt_number",
    "date_of_birth",
    "age",
    "shared_metrics_count",
    "effective_cohort",
}


class _SyntheticSimDB:
    """Helper wrapping an in-memory SQLite database with the minimal similarity schema."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        pct_cols_ddl = ",\n            ".join(f"{m} REAL" for m in similarity_repo.SIMILARITY_METRICS)
        self.conn.executescript(
            f"""
            CREATE TABLE teams (
                team_id INTEGER PRIMARY KEY,
                name TEXT
            );

            CREATE TABLE players (
                player_id INTEGER PRIMARY KEY,
                name TEXT,
                position TEXT,
                position_group TEXT,
                shirt_number INTEGER,
                date_of_birth TEXT,
                team_id INTEGER
            );

            CREATE TABLE player_season_stats (
                player_id INTEGER PRIMARY KEY,
                minutes_played INTEGER
            );

            CREATE TABLE player_role_groups (
                player_id INTEGER PRIMARY KEY,
                role_group TEXT,
                classified_minutes INTEGER
            );

            CREATE TABLE player_season_percentiles (
                player_id INTEGER PRIMARY KEY,
                {pct_cols_ddl}
            );

            CREATE TABLE player_season_role_percentiles (
                player_id INTEGER PRIMARY KEY,
                role_group TEXT,
                cohort_size INTEGER,
                {pct_cols_ddl}
            );

            INSERT INTO teams VALUES (1, 'Club Norte');
            INSERT INTO teams VALUES (2, 'Club Sur');
            """
        )

    def insert_player(
        self,
        pid: int,
        name: str,
        pos: str,
        pos_group: str,
        role_group: str | None,
        mins: int,
        team_id: int,
        role_vec: list[float] | None,
        group_vec: list[float],
    ) -> None:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT INTO players VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, name, pos, pos_group, 10, "2000-01-15", team_id),
        )
        cur.execute("INSERT INTO player_season_stats VALUES (?, ?)", (pid, mins))
        cur.execute("INSERT INTO player_role_groups VALUES (?, ?, ?)", (pid, role_group, mins))

        placeholders = ", ".join(["?"] * len(similarity_repo.SIMILARITY_METRICS))
        cur.execute(
            f"INSERT INTO player_season_percentiles VALUES (?, {placeholders})",
            [pid] + group_vec,
        )
        if role_vec is not None:
            cur.execute(
                f"INSERT INTO player_season_role_percentiles VALUES (?, ?, ?, {placeholders})",
                [pid, role_group, 30] + role_vec,
            )
        self.conn.commit()

    def seed_qualified_cohort(self, role_group: str, pos_group: str, count: int, start_pid: int, vec: list[float]) -> None:
        for offset in range(count):
            self.insert_player(
                start_pid + offset,
                f"Filler {role_group} {offset}",
                "D" if pos_group == "Defender" else "M",
                pos_group,
                role_group,
                900,
                1,
                vec,
                vec,
            )

    def close(self) -> None:
        self.conn.close()


def test_reexport_and_15_metrics_vector():
    assert player_repo.SIMILARITY_METRICS is similarity_repo.SIMILARITY_METRICS
    assert player_repo.get_similar_players is similarity_repo.get_similar_players
    assert len(similarity_repo.SIMILARITY_METRICS) == 15
    assert similarity_repo.SIMILARITY_METRICS[-1] == "xt_carry_pos_pct"


def test_magnitude_sensitivity_80_vs_20_is_40_pct():
    db = _SyntheticSimDB()
    try:
        vec_80 = [80.0] * 15
        vec_20 = [20.0] * 15
        db.insert_player(1, "Target 80", "M", "Midfielder", "Winger", 1800, 1, vec_80, vec_80)
        db.insert_player(2, "Peer 20", "M", "Midfielder", "Winger", 1600, 2, vec_20, vec_20)
        db.seed_qualified_cohort("Winger", "Midfielder", 24, 100, [5.0] * 15)

        res = similarity_repo.get_similar_players(
            db.conn, player_id=1, limit=25, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert res is not None
        peer_20 = next(x for x in res if x["player_id"] == 2)
        assert peer_20["similarity_pct"] == 40.0
    finally:
        db.close()


def test_xt_carry_pos_pct_breaks_ties_in_exact_rmse_order():
    db = _SyntheticSimDB()
    try:
        base_14 = [70.0] * 14
        db.insert_player(1, "Target Carry", "M", "Midfielder", "Winger", 1800, 1, base_14 + [90.0], base_14 + [90.0])
        # Same 14 base metrics; diff on 15th metric:
        # P2: |90 - 90| = 0 -> RMSE = 0.0 -> 100.0%
        # P3: |90 - 60| = 30 -> RMSE = sqrt(900 / 15) = sqrt(60) ~= 7.745966 -> 92.3%
        # P4: |90 - 10| = 80 -> RMSE = sqrt(6400 / 15) ~= 20.6559 -> 79.3%
        db.insert_player(2, "Peer Carry 90", "M", "Midfielder", "Winger", 1500, 2, base_14 + [90.0], base_14 + [90.0])
        db.insert_player(3, "Peer Carry 60", "M", "Midfielder", "Winger", 1500, 2, base_14 + [60.0], base_14 + [60.0])
        db.insert_player(4, "Peer Carry 10", "M", "Midfielder", "Winger", 1500, 2, base_14 + [10.0], base_14 + [10.0])
        db.seed_qualified_cohort("Winger", "Midfielder", 22, 100, [0.0] * 15)

        res = similarity_repo.get_similar_players(
            db.conn, player_id=1, limit=5, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert res is not None
        assert [(x["player_id"], x["similarity_pct"]) for x in res[:3]] == [
            (2, 100.0),
            (3, 92.3),
            (4, 79.3),
        ]
        for item in res:
            assert set(item.keys()) == EXPECTED_KEYS
    finally:
        db.close()


def test_cross_position_group_role_unlock_when_same_role_true():
    db = _SyntheticSimDB()
    try:
        vec = [75.0] * 15
        db.insert_player(1, "Target Mid FB", "RM", "Midfielder", "Full Back", 1200, 1, vec, vec)
        # Candidate is Defender / Full Back -> was amputated in v1, must match in v2
        db.insert_player(2, "Cross Def FB", "RB", "Defender", "Full Back", 1600, 2, vec, vec)
        # Candidate is Midfielder / Central Mid -> must be excluded when same_role=True
        db.insert_player(3, "Same Group CM", "CM", "Midfielder", "Central Mid", 1700, 2, vec, vec)
        db.seed_qualified_cohort("Full Back", "Defender", 24, 100, [10.0] * 15)

        res_role = similarity_repo.get_similar_players(
            db.conn, player_id=1, limit=10, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert res_role is not None
        role_ids = [x["player_id"] for x in res_role]
        assert 2 in role_ids
        assert 3 not in role_ids
        assert res_role[0]["player_id"] == 2
        assert res_role[0]["similarity_pct"] == 100.0

        # When same_role=False, position_group='Midfielder' filter applies cleanly
        res_group = similarity_repo.get_similar_players(
            db.conn, player_id=1, limit=10, min_minutes=450, same_role=False, percentile_basis="group"
        )
        assert res_group is not None
        group_ids = [x["player_id"] for x in res_group]
        assert 3 in group_ids
        assert 2 not in group_ids
    finally:
        db.close()


def test_homogeneous_psp_basis_when_target_role_is_null():
    db = _SyntheticSimDB()
    try:
        target_psp = [60.0] * 15
        # Target has role_group=None (unclassified Midfielder, like Piero Quispe)
        db.insert_player(1, "Unclassified Mid", "M", "Midfielder", None, 400, 1, None, target_psp)

        # P2 matches target on psp (100%), while psrp is far away ([0]*15)
        db.insert_player(2, "True Group Twin", "CM", "Midfielder", "Central Mid", 1800, 2, [0.0] * 15, target_psp)
        # P3 matches target on psrp (100%), while psp is far away ([0]*15)
        db.insert_player(3, "False Role Illusion", "CM", "Midfielder", "Central Mid", 1800, 2, target_psp, [0.0] * 15)
        db.seed_qualified_cohort("Central Mid", "Midfielder", 24, 100, [10.0] * 15)

        res = similarity_repo.get_similar_players(
            db.conn, player_id=1, limit=30, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert res is not None
        scores = {x["player_id"]: x["similarity_pct"] for x in res}
        assert res[0]["player_id"] == 2
        assert scores[2] == 100.0
        assert scores[3] == 40.0
    finally:
        db.close()


def test_default_min_minutes_450_for_candidates_and_low_minute_target_allowed_http():
    db = _SyntheticSimDB()
    vec = [65.0] * 15
    # Target plays 350 minutes (< 450) — must still return results
    db.insert_player(1, "Low Min Target", "RM", "Midfielder", "Full Back", 350, 1, vec, vec)
    # Candidate with 350 minutes — excluded by default min_minutes=450, included if query min_minutes=300
    db.insert_player(2, "Cand 350 Min", "RB", "Defender", "Full Back", 350, 2, vec, vec)
    # Candidate with 500 minutes — included by default
    db.insert_player(3, "Cand 500 Min", "RB", "Defender", "Full Back", 500, 2, vec, vec)
    db.seed_qualified_cohort("Full Back", "Defender", 24, 100, [10.0] * 15)

    def _override_get_db():
        yield db.conn

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)

        # Default min_minutes=450 excludes P2 (350m) and keeps P3 (500m) for P1 (350m target)
        resp_default = client.get("/api/players/1/similar?limit=10&same_role=true&percentile_basis=role")
        assert resp_default.status_code == 200
        ids_default = [x["player_id"] for x in resp_default.json()]
        assert 3 in ids_default
        assert 2 not in ids_default

        # Explicit query param min_minutes=300 overrides default and includes P2
        resp_300 = client.get("/api/players/1/similar?limit=10&min_minutes=300&same_role=true&percentile_basis=role")
        assert resp_300.status_code == 200
        ids_300 = [x["player_id"] for x in resp_300.json()]
        assert 2 in ids_300 and 3 in ids_300

        # Error contracts preserved
        assert client.get("/api/players/999999/similar").status_code == 404
        assert client.get("/api/players/1/similar?percentile_basis=invalid").status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()
