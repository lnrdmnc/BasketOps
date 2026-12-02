import pandas as pd

from import_season_csv import read_season_csv


def test_read_season_csv_converts_units(tmp_path):
    csv = tmp_path / "s.csv"
    pd.DataFrame([{
        "PLAYER_ID": 201939, "PLAYER_NAME": "Stephen Curry", "TEAM_ID": 1610612744,
        "TEAM_NAME": "Golden State Warriors", "GAME_ID": 22300001,
        "LOC_X": -22.5, "LOC_Y": 6.25, "SHOT_DISTANCE": 22, "SHOT_MADE": True,
        "QUARTER": 4, "MINS_LEFT": 0, "SECS_LEFT": 3, "ACTION_TYPE": "Jump Shot",
    }]).to_csv(csv, index=False)

    row = read_season_csv(csv).iloc[0]
    # piedi -> decimi di piede, canestro spostato in (0, 0)
    assert row["x"] == -225.0
    assert row["y"] == 10.0
    assert row["game_id"] == "22300001"
    assert bool(row["made"]) is True
