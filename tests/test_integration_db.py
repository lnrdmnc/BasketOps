"""
Test con un Postgres vero: schema, import, query delle API.
Girano solo se è impostata TEST_DB_HOST (in CI c'è un container Postgres),
altrimenti vengono saltati.
"""
import os

import pandas as pd
import psycopg2
import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_HOST"), reason="serve un Postgres (TEST_DB_HOST)")


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv("DB_HOST", os.environ["TEST_DB_HOST"])
    monkeypatch.setenv("DB_PORT", os.getenv("TEST_DB_PORT", "5432"))
    monkeypatch.setenv("DB_NAME", os.getenv("TEST_DB_NAME", "basketops_db"))
    monkeypatch.setenv("DB_USER", os.getenv("TEST_DB_USER", "basketadmin"))
    monkeypatch.setenv("DB_PASSWORD", os.getenv("TEST_DB_PASSWORD", "basketpassword"))
    monkeypatch.setenv("API_KEY", "k")

    from init_db import initialize_database
    initialize_database()  # DROP + CREATE: database pulito a ogni test

    from backend.main import get_db_connection
    conn = get_db_connection()
    yield conn
    conn.close()


def test_schema_has_player_index(pg):
    with pg.cursor() as cur:
        cur.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'shots';")
        assert "idx_shots_player_id" in {r["indexname"] for r in cur.fetchall()}


def test_import_and_query_through_api(pg, monkeypatch):
    from import_season_csv import import_to_db

    df = pd.DataFrame({
        "player_id": [1, 1, 2], "player_name": ["A", "A", "B"], "team_id": [10, 10, 20],
        "team_name": ["TA", "TA", "TB"], "game_id": ["g1", "g1", "g2"],
        "x": [0.0, 225.0, 0.0], "y": [10.0, 10.0, 150.0], "distance": [1.0, 22.0, 15.0],
        "made": [True, True, False], "period": [1, 2, 3], "minutes_remaining": [5, 5, 5],
        "seconds_remaining": [0, 0, 0], "shot_type": ["Layup", "Jump Shot", "Jump Shot"],
    })
    assert import_to_db(df, pg) == (2, 3)

    from backend import main
    monkeypatch.setattr(main.ShotPredictor, "load", classmethod(lambda cls: None))
    with TestClient(main.app) as client:
        auth = {"X-API-Key": "k"}
        assert [p["player_name"] for p in client.get("/api/v1/players", headers=auth).json()] == ["A", "B"]
        stats = client.get("/api/v1/analytics/stats/1", headers=auth).json()
        # layup + tripla dall'angolo a 22.5 ft: eFG = (2 + 0.5) / 2
        assert stats["efg_pct"] == 125.0
        assert client.get("/api/v1/shots/999", headers=auth).status_code == 404
