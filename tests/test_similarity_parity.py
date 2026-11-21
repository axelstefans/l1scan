"""
Synthetic in-memory parity and contract tests for the pure extraction of
`SIMILARITY_METRICS` and `get_similar_players` into `api/repositories/similarity_repo.py`
(re-exported by `api/repositories/player_repo.py`).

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
}


def _create_synthetic_similarity_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    pct_cols_ddl = ",\n            ".join(f"{m} REAL" for m in similarity_repo.SIMILARITY_METRICS)
    cur.executescript(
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

    def _insert_player(
        pid: int,
        name: str,
        pos: str,
        pos_group: str,
        role_group: str | None,
        mins: int,
        team_id: int,
        shirt: int,
        dob: str,
        role_vec: list[float] | None,
        group_vec: list[float],
    ) -> None:
        cur.execute(
            "INSERT INTO players VALUES (?, ?, ?, ?, ?, ?, ?)",
            (pid, name, pos, pos_group, shirt, dob, team_id),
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

    zeros12 = [0.0] * 12

    # Hand-calculated cosine similarities against Target P1:
    # u = [80, 60, 0, ..., 0] -> ||u|| = sqrt(80^2 + 60^2) = 100.0
    # P2: [40, 30, 0, ..., 0] -> ||v|| = 50.0, dot = 5000 -> cos = 1.000 -> 100.0%
    # P3: [80,  0, 0, ..., 0] -> ||v|| = 80.0, dot = 6400 -> cos = 0.800 ->  80.0%
    # P4: [ 0, 60, 0, ..., 0] -> ||v|| = 60.0, dot = 3600 -> cos = 0.600 ->  60.0%
    _insert_player(1, "Target Winger Mid", "M", "Midfielder", "Winger", 1800, 1, 10, "2000-01-15", [80.0, 60.0] + zeros12, [80.0, 60.0] + zeros12)
    _insert_player(2, "Peer Identical Dir", "M", "Midfielder", "Winger", 1500, 2, 7, "1999-05-20", [40.0, 30.0] + zeros12, [40.0, 30.0] + zeros12)
    _insert_player(3, "Peer Eighty Pct", "M", "Midfielder", "Winger", 1400, 2, 11, "2001-03-10", [80.0, 0.0] + zeros12, [80.0, 0.0] + zeros12)
    _insert_player(4, "Peer Sixty Pct", "M", "Midfielder", "Winger", 1200, 1, 20, "1998-11-02", [0.0, 60.0] + zeros12, [0.0, 60.0] + zeros12)

    # P5: Same role_group ('Winger') and identical direction (100%), BUT position_group='Forward'.
    # Under preserved v1 behavior, p.position_group = ? excludes P5 when target is Midfielder.
    _insert_player(5, "Cross Group Forward Winger", "F", "Forward", "Winger", 1900, 2, 9, "2000-06-01", [80.0, 60.0] + zeros12, [80.0, 60.0] + zeros12)

    # P6: Below min_minutes=450 -> excluded
    _insert_player(6, "Low Minutes Winger", "M", "Midfielder", "Winger", 250, 1, 30, "2003-04-01", [80.0, 60.0] + zeros12, [80.0, 60.0] + zeros12)

    # P7: Same position_group ('Midfielder') but different role_group ('Central Mid') -> excluded when same_role=True
    _insert_player(7, "Same Group Central Mid", "M", "Midfielder", "Central Mid", 1700, 2, 8, "1997-08-19", [80.0, 60.0] + zeros12, [80.0, 60.0] + zeros12)

    # Insert 22 orthogonal filler Wingers (total >= 25 qualified Wingers so get_cohort_role_group returns 'Winger')
    # Vector [0, 0, ..., 0, 50.0] -> dot(u, v) = 0 -> similarity_pct = 0.0%
    ortho_vec = [0.0] * 13 + [50.0]
    for idx in range(100, 122):
        _insert_player(idx, f"Ortho Winger {idx}", "M", "Midfielder", "Winger", 900, 1, 50, "2000-02-02", ortho_vec, ortho_vec)

    conn.commit()
    return conn


def test_reexport_identity_and_no_circular_import():
    assert player_repo.SIMILARITY_METRICS is similarity_repo.SIMILARITY_METRICS
    assert player_repo.get_similar_players is similarity_repo.get_similar_players
    assert len(similarity_repo.SIMILARITY_METRICS) == 14


def test_similarity_hand_calculated_order_exclusion_and_preserved_position_group_filter():
    conn = _create_synthetic_similarity_db()

    res_direct = similarity_repo.get_similar_players(
        conn, player_id=1, limit=5, min_minutes=450, same_role=True, percentile_basis="role"
    )
    res_reexport = player_repo.get_similar_players(
        conn, player_id=1, limit=5, min_minutes=450, same_role=True, percentile_basis="role"
    )
    assert res_direct == res_reexport
    assert res_direct is not None
    assert len(res_direct) == 5

    # Output structure check
    for item in res_direct:
        assert set(item.keys()) == EXPECTED_KEYS

    # Target exclusion
    returned_ids = [item["player_id"] for item in res_direct]
    assert 1 not in returned_ids

    # Exact hand-calculated scores & descending order
    assert [(item["player_id"], item["similarity_pct"]) for item in res_direct[:3]] == [
        (2, 100.0),
        (3, 80.0),
        (4, 60.0),
    ]
    sims = [item["similarity_pct"] for item in res_direct]
    assert sims == sorted(sims, reverse=True)

    # Preserved v1 behavior: cross-position_group Winger (P5, Forward) is excluded despite same role_group='Winger'
    assert 5 not in returned_ids
    # Low-minutes peer (P6) and different role_group peer (P7) excluded
    assert 6 not in returned_ids
    assert 7 not in returned_ids

    # When same_role=False, P7 (Midfielder / Central Mid) enters at 100.0%, while P5 (Forward) remains excluded
    res_group = similarity_repo.get_similar_players(
        conn, player_id=1, limit=5, min_minutes=450, same_role=False, percentile_basis="group"
    )
    assert res_group is not None
    group_ids = [item["player_id"] for item in res_group]
    assert 7 in group_ids
    assert 5 not in group_ids

    conn.close()


def test_similar_players_endpoint_contract_parity():
    conn = _create_synthetic_similarity_db()

    def _override_get_db():
        yield conn

    app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(app)
        resp = client.get("/api/players/1/similar?limit=5&min_minutes=450&same_role=true&percentile_basis=role")
        assert resp.status_code == 200
        payload = resp.json()

        expected = similarity_repo.get_similar_players(
            conn, player_id=1, limit=5, min_minutes=450, same_role=True, percentile_basis="role"
        )
        assert payload == expected

        # Error contracts preserved
        assert client.get("/api/players/999999/similar").status_code == 404
        assert client.get("/api/players/1/similar?percentile_basis=invalid").status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)
        conn.close()
