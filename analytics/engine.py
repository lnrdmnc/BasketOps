"""
Statistiche sui tiri (eFG%, punti per tiro, heatmap) e geometria del campo.

Unità di misura: le coordinate x, y sono quelle dell'API NBA, in decimi di piede,
con il canestro in (0, 0). `distance` è in piedi.
"""
import numpy as np
import pandas as pd

# Geometria della linea da 3 NBA (in decimi di piede, canestro in 0,0)
THREE_PT_RADIUS = 237.5      # 23.75 ft: arco "above the break"
CORNER_THREE_X = 220.0       # 22 ft: tiro dall'angolo
CORNER_THREE_MAX_Y = 87.5    # l'angolo è dritto fino a 14 ft dalla linea di fondo (14 - 5.25 = 8.75 ft)


def is_three_pointer(x, y):
    """
    True se il tiro da (x, y) vale 3 punti.

    Prima si usava `distance >= 23.75`: sbagliava tutti i tiri dall'angolo, che
    sono da 3 già a 22 piedi. Qui si usano le due parti della linea vera:
    il tratto dritto negli angoli e l'arco sopra.
    Funziona sia con numeri singoli sia con array/Series.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    in_corner = y <= CORNER_THREE_MAX_Y
    return np.where(in_corner, np.abs(x) >= CORNER_THREE_X, np.hypot(x, y) >= THREE_PT_RADIUS)


def shot_zone(x, y):
    """
    Zona del campo, simile alle BASIC_ZONE dell'NBA. Serve al modello baseline
    ("percentuale media per zona") e come feature.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    dist = np.hypot(x, y)
    three = is_three_pointer(x, y)
    corner = y <= CORNER_THREE_MAX_Y
    conditions = [
        y > 470,                                  # oltre metà campo (47 ft)
        three & corner,                           # tripla dall'angolo
        three,                                    # tripla frontale
        dist < 40,                                # area ristretta (4 ft)
        (np.abs(x) < 80) & (y < 143),             # pitturato (16 ft di larghezza, 19 ft dal fondo)
    ]
    choices = ["backcourt", "corner_3", "above_break_3", "restricted_area", "paint"]
    return np.select(conditions, choices, default="mid_range")


def _shots_dataframe(shots_list):
    df = pd.DataFrame(shots_list)
    # Dal DB arrivano Decimal (colonne NUMERIC): li portiamo a float
    for col in ("x", "y", "distance"):
        if col in df:
            df[col] = df[col].astype(float)
    df["made"] = df["made"].astype(bool)
    return df


def calculate_advanced_stats(shots_list):
    """
    Calcola eFG% e punti per tiro partendo dalla lista dei tiri.
    Ogni tiro è un dict con almeno x, y, made.
    """
    if not shots_list:
        return {"total_shots": 0, "made_shots": 0, "efg_pct": 0.0, "expected_points_per_shot": 0.0}

    df = _shots_dataframe(shots_list)
    df["is_three"] = is_three_pointer(df["x"], df["y"])

    total_shots = len(df)
    made_shots = int(df["made"].sum())
    three_made = int((df["made"] & df["is_three"]).sum())

    # Effective Field Goal %: (canestri + 0.5 * triple segnate) / tentativi
    efg_pct = (made_shots + 0.5 * three_made) / total_shots * 100
    total_points = (made_shots - three_made) * 2 + three_made * 3

    return {
        "total_shots": total_shots,
        "made_shots": made_shots,
        "efg_pct": round(efg_pct, 2),
        "expected_points_per_shot": round(total_points / total_shots, 2),
    }


def generate_heatmap_data(shots_list, bin_size=20):
    """
    Raggruppa i tiri in "mattonelle" di bin_size x bin_size (default 2x2 piedi)
    e conta tentati, segnati e percentuale per ognuna.
    """
    if not shots_list:
        return []

    df = _shots_dataframe(shots_list)
    df["x_bin"] = (df["x"] // bin_size) * bin_size
    df["y_bin"] = (df["y"] // bin_size) * bin_size

    heatmap_df = df.groupby(["x_bin", "y_bin"]).agg(
        tiri_tentati=("made", "count"),
        tiri_segnati=("made", "sum"),
    ).reset_index()
    heatmap_df["tiri_segnati"] = heatmap_df["tiri_segnati"].astype(int)
    heatmap_df["pct"] = heatmap_df["tiri_segnati"] / heatmap_df["tiri_tentati"] * 100

    return heatmap_df.to_dict(orient="records")
