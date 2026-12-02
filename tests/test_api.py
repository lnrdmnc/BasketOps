from decimal import Decimal

import psycopg2
import pytest
from fastapi.testclient import TestClient

from backend import main

KEY = "test-key"
AUTH = {"X-API-Key": KEY}

PLAYERS = [{"player_id": 201939, "player_name": "Stephen Curry", "team_name": "Golden State Warriors"}]
SHOTS = [
    {"id": 1, "x": Decimal("0"), "y": Decimal("10"), "distance": Decimal("1"), "made": True,
     "period": 1, "minutes_remaining": 10, "seconds_remaining": 0, "shot_type": "Layup"},
    {"id": 2, "x": Decimal("0"), "y": Decimal("250"), "distance": Decimal("25"), "made": True,
     "period": 1, "minutes_remaining": 9, "seconds_remaining": 0, "shot_type": "Jump Shot"},
    {"id": 3, "x": Decimal("0"), "y": Decimal("260"), "distance": Decimal("26"), "made": False,
     "period": 2, "minutes_remaining": 5, "seconds_remaining": 0, "shot_type": "Jump Shot"},
]


class FakeDB:
    """Al posto di Postgres: risponde in base alla query e registra se è stata chiusa."""

    def __init__(self, fail=False):
        self.fail = fail
        self.closed = 0

    def connect(self):
        db = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=()):
                if db.fail:
                    raise psycopg2.OperationalError("connection to 10.0.0.5 refused")
                self.sql, self.params = sql, params

            def fetchall(self):
                if "FROM players WHERE" in self.sql:
                    return [{"player_name": "Stephen Curry"}] if self.params[0] == 201939 else []
                if "FROM players" in self.sql:
                    return PLAYERS
                return SHOTS if self.params[0] == 201939 else []

        class Conn:
            def cursor(self):
                return Cursor()

            def close(self):
                db.closed += 1

        return Conn()


class FakePredictor:
    def predict_pct(self, **kwargs):
        return 42.0


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(main, "get_db_connection", fake.connect)
    monkeypatch.setenv("API_KEY", KEY)
    return fake


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(main.ShotPredictor, "load", classmethod(lambda cls: FakePredictor()))
    with TestClient(main.app) as c:
        yield c


def test_root_and_health(client):
    assert client.get("/").json()["status"] == "online"
    assert client.get("/health").json() == {"status": "ok", "model_loaded": True}


@pytest.mark.parametrize("path", ["/api/v1/players", "/api/v1/shots/201939",
                                  "/api/v1/analytics/stats/201939", "/api/v1/analytics/heatmap/201939"])
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_protected_routes_need_api_key(client, path, headers):
    assert client.get(path, headers=headers).status_code == 403


def test_no_api_key_configured_denies_everything(client, monkeypatch):
    monkeypatch.delenv("API_KEY")
    assert client.get("/api/v1/players", headers={"X-API-Key": ""}).status_code == 403


def test_players(client, db):
    r = client.get("/api/v1/players", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == PLAYERS
    assert db.closed == 1


def test_shots(client):
    body = client.get("/api/v1/shots/201939", headers=AUTH).json()
    assert body["player_name"] == "Stephen Curry"
    assert body["total_shots"] == 3
    assert body["shots"][1]["x"] == 0.0


def test_shots_unknown_player_404(client, db):
    assert client.get("/api/v1/shots/1", headers=AUTH).status_code == 404
    assert db.closed == 1


def test_stats(client):
    stats = client.get("/api/v1/analytics/stats/201939", headers=AUTH).json()
    assert stats == {"total_shots": 3, "made_shots": 2, "efg_pct": 83.33,
                     "expected_points_per_shot": 1.67}


def test_heatmap(client):
    cells = client.get("/api/v1/analytics/heatmap/201939", headers=AUTH).json()
    assert sum(c["tiri_tentati"] for c in cells) == 3


def test_db_error_is_500_without_leaking_details(client, db):
    db.fail = True
    r = client.get("/api/v1/players", headers=AUTH)
    assert r.status_code == 500
    assert "10.0.0.5" not in r.text
    assert db.closed == 1  # la connessione si chiude anche se la query fallisce


PAYLOAD = {"x": 0, "y": 150, "distance": 15, "period": 1,
           "minutes_remaining": 5, "seconds_remaining": 30}


def test_predict(client):
    r = client.post("/api/v1/predict-shot", json=PAYLOAD, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["shot_probability_pct"] == 42.0


def test_predict_needs_api_key(client):
    assert client.post("/api/v1/predict-shot", json=PAYLOAD).status_code == 403


@pytest.mark.parametrize("field, value", [("period", 0), ("seconds_remaining", 75), ("x", 9999)])
def test_predict_rejects_invalid_input(client, field, value):
    r = client.post("/api/v1/predict-shot", json={**PAYLOAD, field: value}, headers=AUTH)
    assert r.status_code == 422


def test_predict_without_model_is_503(db, monkeypatch):
    monkeypatch.setattr(main.ShotPredictor, "load", classmethod(lambda cls: None))
    with TestClient(main.app) as c:
        assert c.get("/health").json()["model_loaded"] is False
        r = c.post("/api/v1/predict-shot", json=PAYLOAD, headers=AUTH)
        assert r.status_code == 503
