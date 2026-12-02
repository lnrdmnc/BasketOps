"""
Importa un'intera stagione NBA nel DB da file CSV, senza chiamare l'API NBA.

populate_db.py scarica i tiri giocatore per giocatore da stats.nba.com: è lento
e l'API blocca spesso le richieste dai server cloud. Questo script legge invece
il CSV di una stagione intera (formato del dataset pubblico
https://github.com/DomSamangy/NBA_Shots_04_25, dati NBA.com), per esempio
NBA_2024_Shots.csv = stagione 2023-24.

Uso:
    python import_season_csv.py NBA_2024_Shots.csv
"""
import os
import sys

import pandas as pd

# Nel CSV le coordinate sono in piedi, con il canestro a 5.25 ft dalla linea di fondo.
# Nel DB (come nell'API NBA) sono in decimi di piede con il canestro in (0, 0).
HOOP_Y_FEET = 5.25


def read_season_csv(path):
    """Legge il CSV e lo converte nelle colonne/unità della tabella shots."""
    raw = pd.read_csv(path)
    return pd.DataFrame({
        "player_id": raw["PLAYER_ID"].astype(int),
        "player_name": raw["PLAYER_NAME"],
        "team_id": raw["TEAM_ID"].astype(int),
        "team_name": raw["TEAM_NAME"],
        "game_id": raw["GAME_ID"].astype(str),
        "x": (raw["LOC_X"] * 10).round(2),
        "y": ((raw["LOC_Y"] - HOOP_Y_FEET) * 10).round(2),
        "distance": raw["SHOT_DISTANCE"].astype(float),
        "made": raw["SHOT_MADE"].astype(bool),
        "period": raw["QUARTER"].astype(int),
        "minutes_remaining": raw["MINS_LEFT"].astype(int),
        "seconds_remaining": raw["SECS_LEFT"].astype(int),
        "shot_type": raw["ACTION_TYPE"],
    })


def import_to_db(df, conn):
    """Inserisce giocatori e tiri. Un solo INSERT per blocco di righe (execute_values)."""
    from psycopg2.extras import execute_values

    # Un giocatore può aver cambiato squadra: teniamo l'ultima
    players = df.groupby("player_id").agg(
        player_name=("player_name", "last"), team_id=("team_id", "last"),
        team_name=("team_name", "last")).reset_index()
    shot_cols = ["player_id", "game_id", "x", "y", "distance", "made", "period",
                 "minutes_remaining", "seconds_remaining", "shot_type"]

    with conn.cursor() as cur:
        execute_values(
            cur,
            "INSERT INTO players (player_id, player_name, team_id, team_name) VALUES %s "
            "ON CONFLICT (player_id) DO NOTHING",
            list(players.itertuples(index=False, name=None)),
        )
        execute_values(
            cur,
            f"INSERT INTO shots ({', '.join(shot_cols)}) VALUES %s",
            list(df[shot_cols].astype(object).itertuples(index=False, name=None)),
            page_size=5000,
        )
    conn.commit()
    return len(players), len(df)


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 1
    import psycopg2

    df = read_season_csv(argv[1])
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        database=os.getenv("DB_NAME", "basketops_db"),
        user=os.getenv("DB_USER", "basketadmin"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT", "5432"),
    )
    try:
        n_players, n_shots = import_to_db(df, conn)
    finally:
        conn.close()
    print(f"Importati {n_shots} tiri di {n_players} giocatori.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
