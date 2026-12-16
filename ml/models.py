"""
Model classes stored inside artifacts.

Kept in their own module so a pickled artifact references ``ml.models``
whichever way training was started (``python -m ml.train`` runs train.py as
``__main__``, which made earlier artifacts unloadable by the API).
"""

import numpy as np

from ml.features import FEATURES


class GridBaseline:
    """P(podium) = smoothed historical podium rate for each grid slot."""

    def fit(self, X, y):
        grid = X[:, FEATURES.index("grid")].astype(int)
        self.rates_ = {}
        prior = float(np.mean(y))
        for slot in range(1, 22):
            mask = grid == slot
            self.rates_[slot] = float((y[mask].sum() + prior * 2) / (mask.sum() + 2))
        self.default_ = prior
        return self

    def predict_proba(self, X):
        grid = X[:, FEATURES.index("grid")].astype(int)
        p = np.array([self.rates_.get(int(g), self.default_) for g in grid])
        return np.column_stack([1 - p, p])


class PlattCalibrated:
    """A fitted model plus a sigmoid calibrator fit on held-out data."""

    def __init__(self, model, calibrator):
        self.model = model
        self.calibrator = calibrator

    def predict_proba(self, X):
        raw = self.model.predict_proba(X)[:, 1]
        return self.calibrator.predict_proba(_logit(raw).reshape(-1, 1))


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))
