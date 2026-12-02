# 🏀 BasketOps AI — NBA Shot Analytics Platform

[![CI](https://github.com/lnrdmnc/BasketOps/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/lnrdmnc/BasketOps/actions/workflows/ci-cd.yml)

BasketOps is a containerized analytics platform for NBA shot data: a **FastAPI** backend over **PostgreSQL**, a **Streamlit** dashboard with shot charts and heatmaps, and a **scikit-learn** model that estimates the probability that a shot goes in.

**At a glance**
- Full 2023-24 NBA regular season: **218,701 shots from 568 players**.
- Shot-make model evaluated with a game-level split: **AUC 0.654** vs **0.638** for a zone-average baseline.
- **46 pytest tests, 90% coverage**, run in GitHub Actions against a real Postgres, plus a Docker Compose smoke test.

![Shot chart for Stephen Curry, 2023-24](docs/img/shot-chart.png)

---

## Architecture

```text
┌──────────────┐  HTTP + X-API-Key  ┌──────────────────┐   SQL   ┌──────────────┐
│  Streamlit   │ ─────────────────▶ │     FastAPI      │ ──────▶ │  PostgreSQL  │
│  dashboard   │                    │ analytics + model│         │ players/shots│
└──────────────┘                    └──────────────────┘         └──────────────┘
```

Three Docker services on an isolated network, orchestrated by Docker Compose:

1. **Frontend (Streamlit)**: pick a player, explore shot chart and heatmap, simulate a shot.
2. **Backend (FastAPI)**: REST API, advanced stats (eFG%, points per shot), heatmap binning, and the prediction model, loaded once at startup.
3. **Database (PostgreSQL 15)**: `players` and `shots` tables, indexed on `player_id`, with a persistent volume.

| Heatmap | Shot simulator |
|---|---|
| ![Heatmap](docs/img/heatmap.png) | ![Simulator](docs/img/simulator.png) |

---

## Tech stack

- **API**: Python 3.11, FastAPI, Uvicorn, Pydantic
- **Data & ML**: pandas, NumPy, scikit-learn (gradient boosting, compared with a baseline and logistic regression)
- **Frontend**: Streamlit, Plotly
- **Database**: PostgreSQL 15, psycopg2
- **Testing & CI**: pytest, pytest-cov, FastAPI TestClient, GitHub Actions (Postgres service container, Docker Compose smoke test)
- **DevOps**: Docker, Docker Compose, Bash

---

## Quick start

```bash
cp .env.example .env          # set API_KEY and DB credentials
./start.sh                    # build, start, create schema, load data, train the model
```

- Dashboard: http://localhost:8501
- API docs: http://localhost:8000/docs

`start.sh` loads six players through the NBA stats API (`populate_db.py`). To load a **whole season** without calling the API (stats.nba.com often blocks cloud IPs), download a season file from the public [NBA_Shots_04_25](https://github.com/DomSamangy/NBA_Shots_04_25) dataset (NBA.com data) and run:

```bash
python import_season_csv.py NBA_2024_Shots.csv   # 2023-24 season, bulk insert
python -m ai.predictor                           # retrain and print the evaluation table
```

### API

All data endpoints require the `X-API-Key` header.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Service status and whether the model is loaded |
| GET | `/api/v1/players` | List of players |
| GET | `/api/v1/shots/{player_id}` | All shots for a player |
| GET | `/api/v1/analytics/stats/{player_id}` | eFG% and points per shot |
| GET | `/api/v1/analytics/heatmap/{player_id}` | Shots binned in 2×2 ft cells |
| POST | `/api/v1/predict-shot` | Make probability for a shot (position + game clock) |

---

## Model evaluation

Data: 2023-24 regular season, 218,701 shots. The train/test split is **by game** (80/20, `GroupShuffleSplit`), so shots from the same game never appear on both sides. Test set: 43,963 shots, 47.2% made.

| Model | AUC ↑ | Brier ↓ | Log loss ↓ | Accuracy |
|---|---|---|---|---|
| Baseline: average make rate of the court zone | 0.638 | 0.232 | 0.656 | 62.6% |
| Logistic regression on the 6 raw features (original model) | 0.647 | 0.235 | 0.662 | 60.3% |
| **Gradient boosting on geometric features (deployed)** | **0.654** | **0.228** | **0.647** | 62.8% |

Over 5 different random splits the mean AUC is 0.646 (gradient boosting) vs 0.631 (baseline), with a standard deviation of about 0.002. The gain is small but consistent.

**Why AUC and not only accuracy:** 47% of shots go in, so a model that always predicts "miss" already gets 53% accuracy. AUC measures whether the model ranks shots from easy to hard; Brier score and log loss measure whether the probabilities are calibrated, which matters because the app shows a percentage.

**Limitation:** position and game clock explain only part of a shot's outcome. The model does not know the shooter, the defender or the shot type, which is why AUC stays around 0.65.

---

## Performance and correctness

- **Index on `shots(player_id)`**: every endpoint filters by player. On 218,701 shots, fetching Stephen Curry's shots went from ~13 ms (sequential scan) to ~0.5 ms (index scan), measured with `EXPLAIN ANALYZE`.
- **Model loaded once at startup** (FastAPI lifespan) instead of unpickling it on every request: a prediction went from 3.6 ms to 2.8 ms (median of 300 calls). If the model is missing the API returns 503 instead of a made-up value.
- **Three-pointers detected from court geometry** (22 ft in the corners, 23.75 ft on the arc) instead of `distance >= 23.75`. The old rule misclassified 8.7% of the season's shots (19,012 of 86,355 threes counted as twos); the new one gets 21 wrong out of 218,701. Stephen Curry's eFG% is now 57.34%, matching the official figure (previously 56.09%).

## Security

- Every data endpoint requires `X-API-Key`, compared in constant time (`secrets.compare_digest`). If `API_KEY` is not configured, access is denied.
- Database errors are logged server-side and never returned to the client.
- Prediction input is validated (court coordinates, period, clock): out-of-range values get a 422.
- Credentials come only from environment variables (`.env`, not committed).

---

## Tests and CI

```bash
pip install -r requirements-dev.txt
pytest                          # unit tests + coverage (fails below 80%)
TEST_DB_HOST=localhost pytest   # also runs integration tests against a real Postgres
```

- **46 tests** covering stats and court geometry (`analytics/engine.py`), model and baseline (`ai/predictor.py`), every API route via `TestClient` (auth, 404, DB errors, input validation), the CSV importer and a Postgres integration test (schema, index, real queries).
- **Coverage**: 90% with the integration tests, 86% without.
- **GitHub Actions** (`.github/workflows/ci-cd.yml`):
  1. `tests`: runs `pytest` with Postgres as a service container. A failing test or coverage under 80% fails the pipeline.
  2. `docker`: builds the images, starts the stack, checks `/health`, creates the schema and makes a real authenticated request (403 without the key, 200 with it).

---

## Project structure

```text
BasketOps/
├── ai/predictor.py           # features, baseline, training, evaluation, ShotPredictor
├── analytics/engine.py       # eFG%, points per shot, heatmap, 3-pt line geometry
├── backend/                  # FastAPI app + Dockerfile
├── frontend/                 # Streamlit app + Dockerfile
├── tests/                    # pytest: engine, model, API, CSV import, Postgres integration
├── docs/img/                 # screenshots
├── init_db.py                # schema and index
├── populate_db.py            # load players through the NBA stats API
├── import_season_csv.py      # bulk import a full season from CSV
├── docker-compose.yml        # db + backend + frontend, with health checks
├── start.sh                  # one-command setup
├── requirements.txt / requirements-dev.txt
└── .github/workflows/ci-cd.yml
```
