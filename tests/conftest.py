import os
import sys

import numpy as np
import pandas as pd
import pytest

# Permette `import backend`, `import ai`, ... lanciando pytest dalla root del repo
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


@pytest.fixture
def synthetic_shots():
    """
    Tiri finti ma realistici: più sei lontano, meno segni. Così i test
    possono controllare che il modello impari qualcosa, senza DB né rete.
    """
    rng = np.random.default_rng(0)
    n = 3000
    dist_ft = rng.uniform(0, 30, n)
    angle = rng.uniform(-np.pi / 2, np.pi / 2, n)
    x = np.round(dist_ft * 10 * np.sin(angle), 1)
    y = np.round(dist_ft * 10 * np.cos(angle), 1)
    p_make = 0.85 - 0.025 * dist_ft
    return pd.DataFrame({
        "game_id": rng.integers(0, 60, n).astype(str),
        "x": x,
        "y": y,
        "distance": np.floor(dist_ft),
        "period": rng.integers(1, 5, n),
        "minutes_remaining": rng.integers(0, 12, n),
        "seconds_remaining": rng.integers(0, 60, n),
        "made": rng.random(n) < p_make,
    })
