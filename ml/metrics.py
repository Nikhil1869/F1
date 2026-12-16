"""Evaluation metrics for podium probabilities."""

import numpy as np
from sklearn.metrics import (
    accuracy_score, brier_score_loss, f1_score, log_loss, precision_score, recall_score, roc_auc_score,
)


def calibration_table(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows, ece = [], 0.0
    for b in range(bins):
        mask = idx == b
        if not mask.any():
            continue
        mean_p, rate = float(p[mask].mean()), float(y[mask].mean())
        ece += mask.mean() * abs(mean_p - rate)
        rows.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "count": int(mask.sum()),
                     "meanPredicted": round(mean_p, 4), "observedRate": round(rate, 4)})
    return rows, round(float(ece), 4)


def top3_hit_rate(y, p, race_ids):
    """Per race, call the 3 highest probabilities the podium; share of real podium finishers found."""
    hits = total = 0
    for race in np.unique(race_ids):
        mask = race_ids == race
        yr, pr = y[mask], p[mask]
        if yr.sum() == 0:
            continue
        top = np.argsort(-pr, kind="stable")[:3]
        hits += int(yr[top].sum())
        total += int(yr.sum())
    return round(hits / total, 4) if total else None


def evaluate(y, p, race_ids, seasons=None, threshold=0.5):
    y = np.asarray(y, dtype=int)
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    race_ids = np.asarray(race_ids)
    pred = (p >= threshold).astype(int)
    table, ece = calibration_table(y, p)
    out = {
        "rows": int(len(y)),
        "races": int(len(np.unique(race_ids))),
        "positiveRate": round(float(y.mean()), 4),
        "accuracy": round(float(accuracy_score(y, pred)), 4),
        "precision": round(float(precision_score(y, pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y, pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y, pred, zero_division=0)), 4),
        "macroF1": round(float(f1_score(y, pred, average="macro", zero_division=0)), 4),
        "logLoss": round(float(log_loss(y, p, labels=[0, 1])), 4),
        "brier": round(float(brier_score_loss(y, p)), 4),
        "rocAuc": round(float(roc_auc_score(y, p)), 4) if len(np.unique(y)) > 1 else None,
        "top3HitRate": top3_hit_rate(y, p, race_ids),
        "expectedCalibrationError": ece,
        "calibration": table,
        "threshold": threshold,
    }
    if seasons is not None:
        seasons = np.asarray(seasons)
        out["bySeason"] = {
            str(int(s)): {
                "rows": int((seasons == s).sum()),
                "logLoss": round(float(log_loss(y[seasons == s], p[seasons == s], labels=[0, 1])), 4),
                "brier": round(float(brier_score_loss(y[seasons == s], p[seasons == s])), 4),
                "top3HitRate": top3_hit_rate(y[seasons == s], p[seasons == s], race_ids[seasons == s]),
            }
            for s in np.unique(seasons)
        }
    return out


def paired_bootstrap(y, p_model, p_base, race_ids, n_boot=2000, seed=0):
    """
    Model minus baseline log loss and Brier score, resampling whole races.

    Races (not rows) are resampled because the three podium places in a race
    are not independent. Returns the observed difference and a 95% interval;
    an interval that contains 0 means the test set cannot tell them apart.
    """
    y, p_model, p_base = (np.asarray(a, dtype=float) for a in (y, p_model, p_base))
    race_ids = np.asarray(race_ids)
    eps = 1e-12

    def per_row(p):
        p = np.clip(p, eps, 1 - eps)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p)), (p - y) ** 2

    ll_m, br_m = per_row(p_model)
    ll_b, br_b = per_row(p_base)
    races = np.unique(race_ids)
    index = {r: np.flatnonzero(race_ids == r) for r in races}
    rng = np.random.default_rng(seed)
    diffs = {"logLoss": [], "brier": []}
    for _ in range(n_boot):
        rows = np.concatenate([index[r] for r in rng.choice(races, size=len(races), replace=True)])
        diffs["logLoss"].append(ll_m[rows].mean() - ll_b[rows].mean())
        diffs["brier"].append(br_m[rows].mean() - br_b[rows].mean())
    out = {"races": int(len(races)), "resamples": n_boot}
    for key, (m, b) in {"logLoss": (ll_m, ll_b), "brier": (br_m, br_b)}.items():
        lo, hi = np.percentile(diffs[key], [2.5, 97.5])
        out[key] = {"modelMinusBaseline": round(float(m.mean() - b.mean()), 5),
                    "ci95": [round(float(lo), 5), round(float(hi), 5)],
                    "modelBetter": bool(hi < 0), "baselineBetter": bool(lo > 0)}
    return out
