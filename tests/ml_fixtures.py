"""
SYNTHETIC race results for testing the ML pipeline only.

These numbers are generated, not real F1 data. They exist so the pipeline
(features, split, training, artifacts, API) can be tested offline. No model
trained on them is ever shipped.
"""

import numpy as np
import pandas as pd



def synthetic_results(seasons=(2020, 2021, 2022, 2023), races=10, seed=7):
    rng = np.random.default_rng(seed)
    codes = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ",
             "KKK", "LLL", "MMM", "NNN", "OOO", "PPP", "QQQ", "RRR", "SSS", "TTT"]
    skill = {c: 20 - i + rng.normal(0, 1) for i, c in enumerate(codes)}
    rows = []
    for year in seasons:
        for rnd in range(1, races + 1):
            date = pd.Timestamp(f"{year}-03-01", tz="UTC") + pd.Timedelta(days=14 * rnd)
            quali = sorted(codes, key=lambda c: -(skill[c] + rng.normal(0, 2)))
            race = sorted(codes, key=lambda c: -(skill[c] + rng.normal(0, 3) - 0.3 * quali.index(c)))
            for c in codes:
                pos = race.index(c) + 1
                rows.append({"year": year, "round": rnd, "date": date.isoformat(), "event": f"GP{rnd}",
                             "driver": c, "team": f"T{codes.index(c) // 2}", "grid": quali.index(c) + 1,
                             "position": pos, "points": {1: 25, 2: 18, 3: 15, 4: 12, 5: 10, 6: 8, 7: 6,
                                                         8: 4, 9: 2, 10: 1}.get(pos, 0)})
    return pd.DataFrame(rows)
