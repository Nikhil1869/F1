"""
Inference with a trained artifact — no training happens here.

Features for a race are built exactly as in training: the race's entry list
(with grid) is appended to the historical results and ``build_features`` is
run, so the race's own result can never leak into its features.
"""

import glob
import os

import numpy as np
import pandas as pd

from ml.features import FEATURES, build_features, feature_matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.getenv("F1LAB_ML_DATA_DIR", os.path.join(ROOT, "data", "ml"))

_history_cache = {"key": None, "frame": None}


def load_history(data_dir=None):
    data_dir = data_dir or DATA_DIR
    files = sorted(glob.glob(os.path.join(data_dir, "results_*.csv")))
    key = tuple((f, os.path.getmtime(f)) for f in files)
    if _history_cache["key"] != key:
        frame = pd.concat([pd.read_csv(f) for f in files], ignore_index=True) if files else pd.DataFrame()
        _history_cache.update(key=key, frame=frame)
    return _history_cache["frame"]


def score_entries(history, entries, year, round_num, event, race_date, model):
    """
    ``entries``: rows with driver, team, grid. Returns a DataFrame with the
    features and ``probability`` for each entry, highest first.
    """
    hist = history.copy()
    if not hist.empty:
        hist_dates = pd.to_datetime(hist["date"], utc=True, errors="coerce")
        hist = hist[hist_dates < pd.Timestamp(race_date)]
    target = pd.DataFrame([{
        "year": year, "round": round_num, "date": pd.Timestamp(race_date).isoformat(), "event": event,
        "driver": e["driver"], "team": e["team"], "grid": e.get("grid"), "position": np.nan, "points": 0.0,
    } for e in entries])
    feats = build_features(pd.concat([hist, target], ignore_index=True))
    race_id = f"{int(year)}-{str(int(round_num)).zfill(2)}"
    rows = feats[feats["race_id"] == race_id].copy()
    rows["probability"] = model.predict_proba(feature_matrix(rows))[:, 1]
    return rows.sort_values("probability", ascending=False).reset_index(drop=True)


def feature_dict(row):
    return {f: (None if pd.isna(row[f]) else round(float(row[f]), 3)) for f in FEATURES}
