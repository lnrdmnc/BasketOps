# 🏀 BasketOps AI — Advanced Basketball Analytics Platforms

BasketOps AI è una piattaforma integrata di pallacanestro analitica e predittiva. Il sistema raccoglie i dati sui tiri in tempo reale tramite le API NBA, modella le coordinate spaziali del campo da gioco attraverso un database relazionale, genera Shot Charts e Heatmaps di densità interattive, e utilizza un modello di Machine Learning per stimare la probabilità di successo di qualsiasi tiro in base alla posizione e alle condizioni di gioco.

L'intera applicazione è stata ingegnerizzata seguendo la filosofia **DevOps**, distribuendo i servizi attraverso container Docker isolati e orchestrati per garantire la massima portabilità e riproducibilità su qualsiasi ambiente (locale o cloud).

---

## 📐 Architettura del Sistema (Microservizi)

L'applicazione è suddivisa in tre macro-servizi indipendenti che comunicano all'interno di una rete virtuale isolata Docker:

1. **Frontend (Streamlit)**: Interfaccia utente reattiva che permette di visualizzare i dati storici dei giocatori, esplorare le mappe di tiro e simulare conclusioni a canestro.
2. **Backend (FastAPI)**: Il motore logico e analitico dell'applicazione. Espone le API REST per il frontend, elabora le metriche geometriche e ospita il predittore AI.
3. **Database (PostgreSQL)**: Il layer di persistenza dei dati, configurato con un volume Docker dedicato per garantire la conservazione dei dati storici anche in caso di spegnimento dei container.

---

## 🛠️ Tecnologie Utilizzate

- **Core & API**: Python 3.11, FastAPI, Uvicorn
- **Data Science & AI**: Scikit-Learn (Gradient Boosting, confrontato con baseline e regressione logistica), Pandas, NumPy
- **Testing & CI**: pytest, pytest-cov, GitHub Actions (Postgres come service container, smoke test Docker Compose)
- **Data Visualization**: Streamlit, Plotly (Shot Charts & Kernel Density Heatmaps)
- **Database**: PostgreSQL 15 (Alpine-based), Psycopg2
- **DevOps & Deployment**: Docker, Docker Compose, Bash Scripting Automation

---

## 📁 Struttura del Progetto

```text
BasketOps/
├── .basketops/               # Ambiente virtuale Python locale
├── ai/
│   ├── predictor.py          # Script di training dell'algoritmo di Machine Learning
│   └── shot_model.pkl        # Modello predittivo serializzato (generato post-training)
├── analytics/
│   └── engine.py             # Algoritmi di computazione geometrica per le mappe di tiro
├── backend/
│   ├── Dockerfile            # Configurazione Docker per il container FastAPI
│   └── main.py               # Entrypoint delle API REST (FastAPI)
├── frontend/
│   ├── Dockerfile            # Configurazione Docker per il container Streamlit
│   └── app.py                # Interfaccia grafica utente (Streamlit)
├── docker-compose.yml        # Orchestratore dei tre container e delle reti interne
├── init_db.py                # Script di inizializzazione dello schema SQL delle tabelle
├── populate_db.py            # Client API per l'estrazione e il caricamento dati NBA
├── import_season_csv.py      # Import di una stagione intera da CSV (senza API NBA)
├── tests/                    # Test pytest: engine, modello, API, integrazione con Postgres
├── requirements.txt          # Dipendenze centralizzate del progetto
├── requirements-dev.txt      # Dipendenze per i test
└── start.sh                  # Script DevOps di automazione e orchestrazione totale```

---

## 🧪 Test e CI

```bash
pip install -r requirements-dev.txt
pytest                                   # unit test + coverage (soglia minima 80%)
TEST_DB_HOST=localhost pytest            # aggiunge i test di integrazione su un Postgres vero
```

- **46 test**: statistiche e geometria del campo (`analytics/engine.py`), modello e baseline (`ai/predictor.py`), tutte le API con `TestClient` di FastAPI (autenticazione, 404, errori DB, validazione input), import dei dati e un test di integrazione con Postgres (schema, indice, query reali).
- **Coverage**: 90% con i test di integrazione, 86% senza.
- **GitHub Actions** (`.github/workflows/ci-cd.yml`):
  1. `tests`: lancia `pytest` con Postgres come service container. Se un test fallisce o la coverage scende sotto l'80% la pipeline è rossa.
  2. `docker`: build delle immagini, `docker compose up`, health check del backend, creazione dello schema e una richiesta autenticata vera (403 senza chiave, 200 con chiave). Nessun `|| echo`: se il backend non risponde, il job fallisce.

---

## 📊 Valutazione del modello

Dati: **stagione regolare NBA 2023-24 completa, 218.701 tiri di 568 giocatori** (dataset pubblico [NBA_Shots_04_25](https://github.com/DomSamangy/NBA_Shots_04_25), fonte NBA.com), importati con `import_season_csv.py`.

Split train/test **per partita** (80/20, `GroupShuffleSplit`): i tiri di una stessa partita stanno tutti nel train o tutti nel test. Test set: 43.963 tiri, 47,2% realizzati.

| Modello | AUC ↑ | Brier ↓ | Log loss ↓ | Accuracy |
|---|---|---|---|---|
| Baseline: % media della zona di campo | 0,638 | 0,232 | 0,656 | 62,6% |
| Regressione logistica sulle 6 feature grezze (modello originale) | 0,647 | 0,235 | 0,662 | 60,3% |
| **Gradient boosting su feature geometriche (in uso)** | **0,654** | **0,228** | **0,647** | 62,8% |

Ripetendo lo split con 5 seed diversi, l'AUC media è 0,646 (gradient boosting) contro 0,631 (baseline), con deviazione standard ≈0,002: il miglioramento è piccolo ma stabile.

Perché AUC e non solo accuracy: con il 47% di tiri segnati, un modello che dice sempre "sbagliato" ha già il 53% di accuracy. L'AUC misura se il modello ordina bene i tiri dal più facile al più difficile; Brier e log loss misurano se le probabilità sono calibrate (conta, perché l'app mostra una percentuale).

Limite onesto: posizione e tempo spiegano solo una parte del risultato di un tiro. Mancano tiratore, difensore, tipo di tiro: per questo l'AUC resta intorno a 0,65.

Allenare e stampare il confronto:

```bash
python -m ai.predictor                    # tiri presenti nel DB
python -m ai.predictor --csv NBA_2024_Shots.csv
```

---

## ⚡ Performance e correttezza

- **Indice su `shots(player_id)`**: tutte le API filtrano per giocatore. Sui 218.701 tiri, la query dei tiri di Stephen Curry passa da ~13 ms (sequential scan) a ~0,5 ms (index scan), misurato con `EXPLAIN ANALYZE`.
- **Modello caricato una volta all'avvio** (lifespan di FastAPI) invece di rileggere il file pickle a ogni richiesta: la previsione passa da 3,6 ms a 2,8 ms (mediana su 300 chiamate). Prima, se il file mancava, il modello veniva addirittura allenato dentro la richiesta HTTP; ora l'API risponde 503.
- **Tiri da 3 punti riconosciuti dalla geometria della linea** (angoli a 22 ft, arco a 23,75 ft) invece di `distance >= 23.75`: la regola vecchia classificava male l'8,7% dei tiri della stagione (19.012 triple su 86.355 contate come tiri da 2), la nuova ne sbaglia 21 su 218.701. L'eFG% di Stephen Curry ora è 57,34%, uguale a quello ufficiale (prima 56,09%); per i tiratori dall'angolo l'errore arrivava a 6 punti di eFG%.

## 🔐 Sicurezza

- Tutte le API dati richiedono l'header `X-API-Key`, confrontato a tempo costante (`secrets.compare_digest`). Se `API_KEY` non è configurata, l'accesso è negato.
- Gli errori del database vanno nei log, non nella risposta al client.
- Input della previsione validati (range di coordinate, quarto, minuti, secondi): valori fuori range ricevono 422.
- Credenziali solo da variabili d'ambiente (`.env`, non versionato).
