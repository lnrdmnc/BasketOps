from decimal import Decimal

import numpy as np
import pytest

from analytics.engine import (calculate_advanced_stats, generate_heatmap_data,
                              is_three_pointer, shot_zone)


def shot(x, y, made):
    return {"x": x, "y": y, "distance": np.hypot(x, y) / 10, "made": made}


@pytest.mark.parametrize("x, y, expected", [
    (0, 0, False),        # sotto canestro
    (0, 230, False),      # 23 ft frontale: ancora da 2
    (0, 240, True),       # 24 ft frontale: da 3
    (225, 10, True),      # angolo a 22.5 ft: da 3 (la vecchia regola diceva 2)
    (-225, 10, True),     # angolo opposto
    (215, 10, False),     # angolo a 21.5 ft: da 2
    (170, 170, True),     # 45 gradi, ~24 ft
])
def test_is_three_pointer(x, y, expected):
    assert bool(is_three_pointer(x, y)) is expected


def test_shot_zone():
    zones = shot_zone([0, 0, 120, 225, 0, 0], [10, 100, 120, 10, 260, 500])
    assert list(zones) == ["restricted_area", "paint", "mid_range",
                           "corner_3", "above_break_3", "backcourt"]


def test_stats_empty():
    assert calculate_advanced_stats([]) == {
        "total_shots": 0, "made_shots": 0, "efg_pct": 0.0, "expected_points_per_shot": 0.0}


def test_stats_efg_and_points():
    shots = [
        shot(0, 10, True),     # 2 punti
        shot(0, 250, True),    # 3 punti
        shot(225, 10, True),   # tripla dall'angolo: 3 punti
        shot(0, 100, False),
    ]
    stats = calculate_advanced_stats(shots)
    assert stats["total_shots"] == 4
    assert stats["made_shots"] == 3
    # eFG = (3 + 0.5 * 2) / 4 = 100%
    assert stats["efg_pct"] == 100.0
    # punti = 2 + 3 + 3 = 8 su 4 tiri
    assert stats["expected_points_per_shot"] == 2.0


def test_stats_accept_decimal_from_db():
    # psycopg2 restituisce le colonne NUMERIC come Decimal
    shots = [{"x": Decimal("0.00"), "y": Decimal("250.00"), "distance": Decimal("25.0"), "made": True}]
    assert calculate_advanced_stats(shots)["efg_pct"] == 150.0


def test_heatmap_empty():
    assert generate_heatmap_data([]) == []


def test_heatmap_bins_and_pct():
    shots = [shot(1, 1, True), shot(5, 15, False), shot(19, 19, True), shot(25, 3, True)]
    cells = {(c["x_bin"], c["y_bin"]): c for c in generate_heatmap_data(shots)}
    assert set(cells) == {(0, 0), (20, 0)}
    assert cells[(0, 0)]["tiri_tentati"] == 3
    assert cells[(0, 0)]["tiri_segnati"] == 2
    assert cells[(0, 0)]["pct"] == pytest.approx(200 / 3)
    assert cells[(20, 0)]["pct"] == 100.0
