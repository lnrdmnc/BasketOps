import logging
import os
import secrets
from contextlib import asynccontextmanager

import psycopg2
from fastapi import Depends, FastAPI, HTTPException, Request, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field

from ai.predictor import ShotPredictor
from analytics.engine import calculate_advanced_stats, generate_heatmap_data

logger = logging.getLogger("basketops")


class ShotPredictionRequest(BaseModel):
    """Dati che il frontend manda per simulare un tiro (coordinate in decimi di piede)."""
    x: float = Field(ge=-250, le=250)
    y: float = Field(ge=-52, le=900)
    distance: float = Field(ge=0, le=95)
    period: int = Field(ge=1, le=8)  # 4 quarti + supplementari
    minutes_remaining: int = Field(ge=0, le=12)
    seconds_remaining: int = Field(ge=0, le=59)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Il modello si carica UNA volta all'avvio, non a ogni richiesta.
    # Prima veniva riletto dal disco con pickle per ogni previsione.
    app.state.predictor = ShotPredictor.load()
    if app.state.predictor is None:
        logger.warning("Modello non trovato: lanciare `python -m ai.predictor` per allenarlo")
    yield


app = FastAPI(
    title="BasketOps AI API",
    description="Backend per l'analisi dei tiri e statistiche avanzate NBA",
    version="1.1.0",
    lifespan=lifespan,
)

# CORS: permette al frontend Streamlit di chiamare il backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


def get_db_connection():
    # In Docker DB_HOST è 'postgres_db', in locale 'localhost'
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        database=os.getenv("DB_NAME", "basketops_db"),
        user=os.getenv("DB_USER", "basketadmin"),
        password=os.getenv("DB_PASSWORD"),  # niente default: se manca, deve fallire
        port=os.getenv("DB_PORT", "5432"),
        cursor_factory=RealDictCursor,  # righe come dict: il frontend legge p['player_name']
    )


def query(sql, params=()):
    """Esegue una SELECT e chiude sempre la connessione, anche in caso di errore."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(key: str = Security(api_key_header)):
    expected = os.getenv("API_KEY")
    # compare_digest: confronto a tempo costante (niente timing attack sulla chiave).
    # Se API_KEY non è configurata, si nega tutto invece di lasciare aperto.
    if not expected or not key or not secrets.compare_digest(key, expected):
        raise HTTPException(status_code=403, detail="Accesso negato")


def db_error(e):
    # Il dettaglio va nei log, non al client: un messaggio d'errore del DB
    # può rivelare nomi di tabelle, host o query.
    logger.error("Errore DB: %s", e, exc_info=True)
    return HTTPException(status_code=500, detail="Errore interno del server")


protected = [Depends(verify_api_key)]


@app.get("/")
def read_root():
    return {"status": "online", "message": "Benvenuto su BasketOps AI API Engine"}


@app.get("/health")
def health(request: Request):
    return {"status": "ok", "model_loaded": request.app.state.predictor is not None}


@app.get("/api/v1/players", dependencies=protected)
def get_players():
    try:
        return query("SELECT player_id, player_name, team_name FROM players ORDER BY player_name;")
    except psycopg2.Error as e:
        raise db_error(e)


@app.get("/api/v1/shots/{player_id}", dependencies=protected)
def get_player_shots(player_id: int):
    try:
        player = query("SELECT player_name FROM players WHERE player_id = %s;", (player_id,))
        if not player:
            raise HTTPException(status_code=404, detail="Giocatore non trovato nel database")
        shots = query("""
            SELECT id, x, y, distance, made, period, minutes_remaining, seconds_remaining, shot_type
            FROM shots WHERE player_id = %s;
        """, (player_id,))
    except psycopg2.Error as e:
        raise db_error(e)

    return {
        "player_id": player_id,
        "player_name": player[0]["player_name"],
        "total_shots": len(shots),
        "shots": shots,
    }


@app.get("/api/v1/analytics/stats/{player_id}", dependencies=protected)
def get_advanced_player_stats(player_id: int):
    try:
        shots = query("SELECT x, y, distance, made FROM shots WHERE player_id = %s;", (player_id,))
    except psycopg2.Error as e:
        raise db_error(e)
    return calculate_advanced_stats(shots)


@app.get("/api/v1/analytics/heatmap/{player_id}", dependencies=protected)
def get_player_heatmap(player_id: int):
    try:
        shots = query("SELECT x, y, made FROM shots WHERE player_id = %s;", (player_id,))
    except psycopg2.Error as e:
        raise db_error(e)
    return generate_heatmap_data(shots)


@app.post("/api/v1/predict-shot", dependencies=protected)
def predict_shot(request: Request, shot: ShotPredictionRequest):
    predictor = request.app.state.predictor
    if predictor is None:
        # Il modello può essere stato allenato dopo l'avvio (start.sh lo allena
        # col backend già acceso): riproviamo a caricarlo.
        predictor = request.app.state.predictor = ShotPredictor.load()
    if predictor is None:
        # Prima si restituiva un 45% inventato: meglio dire chiaramente che manca il modello
        raise HTTPException(status_code=503, detail="Modello non ancora allenato")

    probability = predictor.predict_pct(**shot.model_dump())
    return {
        "status": "success",
        "shot_probability_pct": probability,
        "message": f"Questo tiro ha il {probability}% di probabilità di andare a segno.",
    }
