"""
Modello che stima la probabilità che un tiro vada a segno.

Cosa fa questo file:
- prepara le feature a partire da coordinate e tempo di gioco;
- divide i dati in train/test per PARTITA (così tiri della stessa partita
  non finiscono sia nel train che nel test);
- confronta tre modelli sullo stesso test set con AUC, Brier score e log loss:
    1. baseline: percentuale media della zona di campo (calcolata sul train);
    2. la regressione logistica originale sulle 6 feature grezze;
    3. il modello che usiamo: gradient boosting su feature geometriche;
- salva il modello e le metriche;
- espone ShotPredictor, che il backend carica UNA volta all'avvio.

Uso:
    python -m ai.predictor                      # allena con i tiri nel DB
    python -m ai.predictor --csv NBA_2024_Shots.csv   # allena da file stagione
"""
import argparse
import json
import os
import pickle

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from analytics.engine import is_three_pointer, shot_zone

AI_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.getenv("MODEL_PATH", os.path.join(AI_DIR, "shot_model.pkl"))
METRICS_PATH = os.path.join(AI_DIR, "model_metrics.json")

# Input che arrivano dall'API (e dal DB)
RAW_FEATURES = ["x", "y", "distance", "period", "minutes_remaining", "seconds_remaining"]
# Feature costruite da quelle grezze, usate dal modello finale
MODEL_FEATURES = ["x", "y", "abs_x", "true_distance", "angle", "is_three",
                  "period", "seconds_left_in_period"]


def build_features(df):
    """Aggiunge le feature derivate. Non modifica il DataFrame passato."""
    out = df[RAW_FEATURES].astype(float).copy()
    out["abs_x"] = out["x"].abs()
    # La colonna distance dell'NBA è arrotondata ai piedi: la ricalcoliamo dalle coordinate
    out["true_distance"] = np.hypot(out["x"], out["y"]) / 10
    # Angolo rispetto al canestro: 0 = frontale, 90° = dalla linea di fondo
    out["angle"] = np.degrees(np.arctan2(out["abs_x"], out["y"]))
    out["is_three"] = is_three_pointer(out["x"], out["y"]).astype(int)
    out["seconds_left_in_period"] = out["minutes_remaining"] * 60 + out["seconds_remaining"]
    return out


class ZoneBaseline:
    """
    Modello "stupido" di riferimento: per ogni zona del campo predice la
    percentuale realizzativa media di quella zona nel train set.
    Se il modello vero non batte questo, non sta imparando niente di utile.
    """

    def fit(self, df, y):
        zones = shot_zone(df["x"], df["y"])
        stats = pd.DataFrame({"zone": zones, "made": np.asarray(y)}).groupby("zone")["made"].mean()
        self.zone_pct_ = stats.to_dict()
        self.global_pct_ = float(np.mean(y))
        return self

    def predict_proba(self, df):
        zones = shot_zone(df["x"], df["y"])
        p = np.array([self.zone_pct_.get(z, self.global_pct_) for z in zones])
        return np.column_stack([1 - p, p])


def split_by_game(df, test_size=0.2, seed=42):
    """Train/test split. Se c'è game_id, una partita sta tutta da una parte sola."""
    if "game_id" in df and df["game_id"].nunique() > 1:
        splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed)
        train_idx, test_idx = next(splitter.split(df, groups=df["game_id"]))
        return df.iloc[train_idx], df.iloc[test_idx]
    return train_test_split(df, test_size=test_size, random_state=seed)


def _metrics(y_true, proba):
    proba = np.clip(proba, 1e-6, 1 - 1e-6)
    return {
        "auc": round(float(roc_auc_score(y_true, proba)), 4),
        "brier": round(float(brier_score_loss(y_true, proba)), 4),
        "log_loss": round(float(log_loss(y_true, proba)), 4),
        "accuracy": round(float(accuracy_score(y_true, proba >= 0.5)), 4),
    }


def make_model(seed=42):
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, random_state=seed)


def train_and_evaluate(df, seed=42):
    """
    Allena baseline, logistica originale e modello finale sullo stesso split.
    Ritorna (modello finale allenato sul train, dizionario di metriche).
    """
    df = df.reset_index(drop=True)
    train, test = split_by_game(df, seed=seed)
    y_train = train["made"].astype(int).to_numpy()
    y_test = test["made"].astype(int).to_numpy()

    baseline = ZoneBaseline().fit(train, y_train)

    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    logistic.fit(train[RAW_FEATURES].astype(float), y_train)

    model = make_model(seed)
    model.fit(build_features(train)[MODEL_FEATURES], y_train)

    results = {
        "n_shots": int(len(df)),
        "n_train": int(len(train)),
        "n_test": int(len(test)),
        "test_make_rate": round(float(y_test.mean()), 4),
        "models": {
            "zone_baseline": _metrics(y_test, baseline.predict_proba(test)[:, 1]),
            "logistic_raw_features": _metrics(
                y_test, logistic.predict_proba(test[RAW_FEATURES].astype(float))[:, 1]),
            "gradient_boosting": _metrics(
                y_test, model.predict_proba(build_features(test)[MODEL_FEATURES])[:, 1]),
        },
    }
    return model, results


def save_model(model, metrics, model_path=MODEL_PATH, metrics_path=METRICS_PATH):
    with open(model_path, "wb") as f:
        pickle.dump({"model": model, "features": MODEL_FEATURES, "metrics": metrics}, f)
    with open(metrics_path, "w") as f:
        json.dump(metrics, f, indent=2)


class ShotPredictor:
    """Modello già in memoria: si carica una volta e si usa per ogni richiesta."""

    def __init__(self, model, features=MODEL_FEATURES):
        self.model = model
        self.features = features

    @classmethod
    def load(cls, path=MODEL_PATH):
        """Ritorna None se il modello non è ancora stato allenato."""
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            bundle = pickle.load(f)
        return cls(bundle["model"], bundle["features"])

    def predict_pct(self, x, y, distance, period, minutes_remaining, seconds_remaining):
        row = pd.DataFrame([{
            "x": x, "y": y, "distance": distance, "period": period,
            "minutes_remaining": minutes_remaining, "seconds_remaining": seconds_remaining,
        }])
        proba = self.model.predict_proba(build_features(row)[self.features])[0, 1]
        return round(float(proba) * 100, 1)


def load_shots_from_db():
    import psycopg2

    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        database=os.getenv("DB_NAME", "basketops_db"),
        user=os.getenv("DB_USER", "basketadmin"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT", "5432"),
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT game_id, x, y, distance, period, minutes_remaining, "
                        "seconds_remaining, made FROM shots;")
            cols = [c.name for c in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        conn.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Allena e valuta il modello dei tiri")
    parser.add_argument("--csv", help="file stagione (formato NBA_Shots_04_25) al posto del DB")
    args = parser.parse_args(argv)

    if args.csv:
        from import_season_csv import read_season_csv
        df = read_season_csv(args.csv)
    else:
        df = load_shots_from_db()

    if df.empty:
        print("Dataset vuoto: niente da allenare.")
        return 1

    print(f"Tiri: {len(df)}. Allenamento in corso...")
    model, metrics = train_and_evaluate(df)
    save_model(model, metrics)

    print(f"\nTest set: {metrics['n_test']} tiri, realizzati {metrics['test_make_rate']:.1%}")
    print(f"{'modello':<24}{'AUC':>8}{'Brier':>8}{'LogLoss':>9}{'Acc':>8}")
    for name, m in metrics["models"].items():
        print(f"{name:<24}{m['auc']:>8.4f}{m['brier']:>8.4f}{m['log_loss']:>9.4f}{m['accuracy']:>8.4f}")
    print(f"\nModello salvato in {MODEL_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
