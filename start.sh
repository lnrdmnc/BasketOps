#!/bin/bash

# Blocco l'esecuzione se un comando fallisce
set -e

echo "🚀 [DevOps] Avvio dell'ecosistema BasketOps in corso..."

# 1. Spegni eventuali container residui e riaccendi tutto in background
echo "📦 Configurazione e avvio dei container Docker..."
docker compose down
docker compose up --build -d

echo "⏳ Attesa che il database (PostgreSQL) sia pronto a ricevere connessioni..."
# pg_isready va lanciato nel container di Postgres: l'immagine python del backend non ce l'ha
# (prima questo ciclo girava nel backend e non finiva mai)
until docker compose exec -T postgres_db pg_isready > /dev/null 2>&1; do
  echo "   ...il database si sta inizializzando, attendo 2 secondi..."
  sleep 2
done

echo "✅ Database pronto!"

# 2. Gli script init_db.py, populate_db.py e import_season_csv.py sono già nell'immagine (vedi backend/Dockerfile)

# 3. Inizializza le tabelle del Database
echo "📐 Inizializzazione delle tabelle SQL..."
docker exec basketops_backend_container python3 init_db.py

# 4. Popola il database con i dati NBA
# (per la stagione intera senza API NBA vedi import_season_csv.py nel README)
echo "🏀 Scaricamento e popolamento dei dati NBA (API)..."
docker exec basketops_backend_container python3 populate_db.py

# 5. Addestra il modello predittivo e stampa il confronto con la baseline
echo "🧠 Addestramento del modello AI (scikit-learn)..."
docker exec basketops_backend_container python3 -m ai.predictor

echo "--------------------------------------------------------"
echo "🎉 [COMPLETATO] BasketOps AI è online e configurato!"
echo "📺 Frontend Streamlit: http://localhost:8501"
echo "🔌 Backend FastAPI API Docs: http://localhost:8000/docs"
echo "--------------------------------------------------------"

# Mostra i log in tempo reale per monitorare l'infrastruttura
docker compose logs -f