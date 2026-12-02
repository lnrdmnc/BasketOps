import numpy as np
import pytest

from ai import predictor
from ai.predictor import (MODEL_FEATURES, ShotPredictor, ZoneBaseline, build_features,
                          split_by_game, train_and_evaluate)


def test_build_features(synthetic_shots):
    feats = build_features(synthetic_shots.head(3))
    assert list(feats[MODEL_FEATURES].columns) == MODEL_FEATURES
    row = feats.iloc[0]
    assert row["true_distance"] == pytest.approx(np.hypot(row["x"], row["y"]) / 10)
    assert row["seconds_left_in_period"] == row["minutes_remaining"] * 60 + row["seconds_remaining"]


def test_split_keeps_games_together(synthetic_shots):
    train, test = split_by_game(synthetic_shots)
    assert set(train["game_id"]).isdisjoint(set(test["game_id"]))
    assert len(train) + len(test) == len(synthetic_shots)


def test_split_without_game_id(synthetic_shots):
    train, test = split_by_game(synthetic_shots.drop(columns="game_id"))
    assert len(test) == pytest.approx(0.2 * len(synthetic_shots), abs=1)


def test_zone_baseline_predicts_zone_average():
    import pandas as pd
    df = pd.DataFrame({"x": [0, 0, 0, 0], "y": [10, 10, 260, 260]})
    base = ZoneBaseline().fit(df, [1, 1, 0, 1])
    proba = base.predict_proba(df)[:, 1]
    assert list(proba) == [1.0, 1.0, 0.5, 0.5]


def test_train_and_evaluate_beats_chance(synthetic_shots):
    _, metrics = train_and_evaluate(synthetic_shots)
    assert metrics["n_train"] + metrics["n_test"] == len(synthetic_shots)
    assert set(metrics["models"]) == {"zone_baseline", "logistic_raw_features", "gradient_boosting"}
    for m in metrics["models"].values():
        assert 0.0 <= m["brier"] <= 1.0
    # nei dati finti la distanza conta davvero: il modello deve fare meglio del caso
    assert metrics["models"]["gradient_boosting"]["auc"] > 0.6


def test_save_load_and_predict(tmp_path, synthetic_shots):
    model, metrics = train_and_evaluate(synthetic_shots)
    model_path = tmp_path / "model.pkl"
    predictor.save_model(model, metrics, model_path, tmp_path / "metrics.json")

    loaded = ShotPredictor.load(model_path)
    near = loaded.predict_pct(0, 10, 1, 1, 10, 0)
    far = loaded.predict_pct(0, 280, 28, 1, 10, 0)
    assert 0 <= far < near <= 100


def test_load_missing_model_returns_none(tmp_path):
    assert ShotPredictor.load(tmp_path / "nope.pkl") is None


def test_main_with_csv(tmp_path, monkeypatch, synthetic_shots):
    # main() legge il CSV, allena e salva: verifichiamo il percorso completo
    csv = tmp_path / "season.csv"
    s = synthetic_shots
    s.assign(
        PLAYER_ID=1, PLAYER_NAME="Test", TEAM_ID=1, TEAM_NAME="T", GAME_ID=s["game_id"],
        LOC_X=s["x"] / 10, LOC_Y=s["y"] / 10 + 5.25, SHOT_DISTANCE=s["distance"],
        SHOT_MADE=s["made"], QUARTER=s["period"], MINS_LEFT=s["minutes_remaining"],
        SECS_LEFT=s["seconds_remaining"], ACTION_TYPE="Jump Shot",
    ).to_csv(csv, index=False)
    monkeypatch.setattr(predictor, "MODEL_PATH", str(tmp_path / "m.pkl"))
    monkeypatch.setattr(predictor, "METRICS_PATH", str(tmp_path / "m.json"))
    save = predictor.save_model
    monkeypatch.setattr(predictor, "save_model",
                        lambda m, met: save(m, met, tmp_path / "m.pkl", tmp_path / "m.json"))

    assert predictor.main(["--csv", str(csv)]) == 0
    assert (tmp_path / "m.pkl").exists()
