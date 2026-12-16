"""
Train and evaluate the podium model, then write a versioned artifact.

    python -m ml.dataset --seasons 2018-2025          # collect results (needs internet)
    python -m ml.train --data data/ml --test-seasons 2025

Procedure
1. Build leakage-safe features (ml/features.py).
2. Chronological split: train < validation season < test season(s).
3. Fit candidates on train: grid-slot baseline, logistic regression,
   gradient boosting. Constant "no podium" is reported for reference.
4. Calibrate each candidate with Platt scaling on the validation season and
   choose the one with the lowest validation log loss.
5. Report every metric on the untouched test season(s).
6. Save model + metadata (data hash, feature schema, metrics, versions).

No step ever uses test-season results for fitting, calibration or selection.
"""

import argparse
import glob
import hashlib
import json
import os
import platform
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.features import FEATURE_DESCRIPTIONS, FEATURES, build_features, chronological_split, feature_matrix
from ml.metrics import evaluate, paired_bootstrap
# Model classes live in ml.models so pickled artifacts always reference
# "ml.models.<Class>". Defined here, `python -m ml.train` pickled them as
# "__main__.<Class>" and the API could not load any CLI-trained artifact.
from ml.models import GridBaseline, PlattCalibrated, _logit  # noqa: F401 - re-exported

ARTIFACT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "artifacts")
SCHEMA_VERSION = 1


def candidates(random_state=42):
    return {
        "grid_baseline": GridBaseline(),
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000)),
        "gradient_boosting": HistGradientBoostingClassifier(
            max_depth=3, learning_rate=0.05, max_iter=300, l2_regularization=1.0, random_state=random_state),
    }


def load_dataset(path):
    files = sorted(glob.glob(os.path.join(path, "results_*.csv"))) if os.path.isdir(path) else [path]
    if not files:
        raise FileNotFoundError(f"no results_*.csv files in {path} — run `python -m ml.dataset` first")
    frames = [pd.read_csv(f) for f in files]
    digest = hashlib.sha256()
    for f in files:
        with open(f, "rb") as fh:
            digest.update(fh.read())
    return pd.concat(frames, ignore_index=True), files, digest.hexdigest()


def train(results, test_seasons, validation_season=None, data_files=(), data_hash=None, random_state=42):
    df = build_features(results)
    train_df, val_df, test_df = chronological_split(df, test_seasons, validation_season)
    X_tr, y_tr = feature_matrix(train_df), train_df["podium"].to_numpy()
    X_va, y_va = feature_matrix(val_df), val_df["podium"].to_numpy()
    X_te, y_te = feature_matrix(test_df), test_df["podium"].to_numpy()

    report, fitted = {}, {}
    for name, model in candidates(random_state).items():
        model.fit(X_tr, y_tr)
        calibrator = LogisticRegression().fit(_logit(model.predict_proba(X_va)[:, 1]).reshape(-1, 1), y_va)
        wrapped = PlattCalibrated(model, calibrator)
        fitted[name] = wrapped
        report[name] = {
            "validation": evaluate(y_va, wrapped.predict_proba(X_va)[:, 1], val_df["race_id"].to_numpy()),
            "test": evaluate(y_te, wrapped.predict_proba(X_te)[:, 1], test_df["race_id"].to_numpy(),
                             seasons=test_df["year"].to_numpy()),
        }
    constant = np.full(len(y_te), y_tr.mean())
    report["constant_rate"] = {"test": evaluate(y_te, constant, test_df["race_id"].to_numpy())}

    chosen = min(fitted, key=lambda n: report[n]["validation"]["logLoss"])
    # Is the chosen model distinguishable from "the top of the grid makes the
    # podium" on the test races? Paired bootstrap over races.
    comparison = paired_bootstrap(
        y_te, fitted[chosen].predict_proba(X_te)[:, 1], fitted["grid_baseline"].predict_proba(X_te)[:, 1],
        test_df["race_id"].to_numpy())
    trained_at = datetime.now(timezone.utc)
    version = f"podium-{trained_at:%Y%m%d%H%M%S}"
    metadata = {
        "modelVersion": version,
        "schemaVersion": SCHEMA_VERSION,
        "task": "Probability that a driver finishes on the podium (P1-P3), predicted after qualifying.",
        "chosenModel": chosen,
        "selection": "Lowest validation log loss after Platt calibration on the validation season.",
        "trainedAt": trained_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data": {
            "files": [os.path.basename(f) for f in data_files],
            "sha256": data_hash,
            "trainSeasons": sorted(int(s) for s in train_df["year"].unique()),
            "validationSeason": int(val_df["year"].iloc[0]),
            "testSeasons": sorted(int(s) for s in test_df["year"].unique()),
            "rows": {"train": int(len(train_df)), "validation": int(len(val_df)), "test": int(len(test_df))},
            "lastRaceInData": {"year": int(df["year"].iloc[-1]), "round": int(df["round"].iloc[-1])},
        },
        "features": [{"name": f, "description": FEATURE_DESCRIPTIONS[f]} for f in FEATURES],
        "metrics": report,
        "comparisonToGridBaseline": comparison,
        "calibration": {"method": "Platt scaling on the validation season", "evaluated": True,
                        "testExpectedCalibrationError": report[chosen]["test"]["expectedCalibrationError"]},
        "dependencies": {"python": platform.python_version(), "scikit-learn": sklearn.__version__,
                         "pandas": pd.__version__, "numpy": np.__version__},
        "limitations": [
            "Uses the qualifying grid; grid penalties applied after qualifying are not reflected.",
            "Does not know about weather, reliability, safety cars or strategy.",
            "New drivers and teams have little history; their predictions lean on grid position.",
            "Probabilities are calibrated on one season and can drift as the sport changes (e.g. 2026 rules).",
        ],
    }
    return fitted[chosen], metadata


def save_artifact(model, metadata, directory=ARTIFACT_DIR):
    os.makedirs(directory, exist_ok=True)
    version = metadata["modelVersion"]
    model_path = os.path.join(directory, f"{version}.joblib")
    joblib.dump({"model": model, "features": FEATURES, "schemaVersion": SCHEMA_VERSION}, model_path)
    # The registry refuses to unpickle a file whose hash does not match.
    with open(model_path, "rb") as fh:
        metadata = {**metadata, "artifactSha256": hashlib.sha256(fh.read()).hexdigest()}
    with open(os.path.join(directory, f"{version}.json"), "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    with open(os.path.join(directory, "LATEST"), "w", encoding="utf-8") as f:
        f.write(version + "\n")
    return version


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default="data/ml")
    parser.add_argument("--test-seasons", default="2025", help="comma-separated, e.g. 2024,2025")
    parser.add_argument("--validation-season", type=int, default=None)
    parser.add_argument("--out", default=ARTIFACT_DIR)
    args = parser.parse_args(argv)
    results, files, digest = load_dataset(args.data)
    model, meta = train(results, [int(s) for s in args.test_seasons.split(",")], args.validation_season,
                        files, digest)
    version = save_artifact(model, meta, args.out)
    chosen = meta["chosenModel"]
    test = meta["metrics"][chosen]["test"]
    print(f"Saved {version} ({chosen}). Test log loss {test['logLoss']}, Brier {test['brier']}, "
          f"top-3 hit rate {test['top3HitRate']}, ECE {test['expectedCalibrationError']}")
    for name, rep in meta["metrics"].items():
        t = rep["test"]
        print(f"  {name:20} logloss={t['logLoss']:.4f} brier={t['brier']:.4f} top3={t['top3HitRate']} "
              f"acc={t['accuracy']:.3f} macroF1={t['macroF1']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
