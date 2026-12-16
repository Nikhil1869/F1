"""
Build the training dataset from F1DB's official race classifications.

    python -m verification.f1db download --dest .f1db
    python -m ml.dataset_f1db --source .f1db --seasons 2014-2026 [--out data/ml]

Writes data/ml/results_<year>.csv in the same format as ml/dataset.py (which
reads FastF1), plus data/ml/SOURCE.json recording the source and its hash.
F1DB (https://github.com/f1db/f1db) is an open dataset under CC BY 4.0; only
completed Grands Prix are written, and only pre-race information (grid) and
the official result are used.
"""

import argparse
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ml.dataset import COLUMNS  # noqa: E402
from verification.f1db import ATTRIBUTION, F1DB  # noqa: E402


def season_rows(db, year):
    races = db.table("races")
    races = races[races["year"] == year].set_index("round")
    names = pd.read_csv(os.path.join(db.directory, "f1db-grands-prix.csv")).set_index("id")["fullName"]
    res = db.table("results")
    res = res[res["year"] == year]
    rows = []
    for rnd, group in res.groupby("round"):
        race = races.loc[rnd]
        clock = race["time"] if isinstance(race["time"], str) else "12:00:00"
        clock = clock if clock.count(":") == 2 else f"{clock}:00"
        when = f"{race['date']}T{clock}Z"
        for _, r in group.iterrows():
            grid_text = str(r["gridPositionText"])
            grid = 0 if grid_text == "PL" else (None if pd.isna(r["gridPositionNumber"]) else int(r["gridPositionNumber"]))
            rows.append({
                "year": year, "round": int(rnd), "date": when,
                "event": names.get(race["grandPrixId"], race["grandPrixId"]),
                "driver": db.driver_code(r["driverId"]), "team": db.constructor_name(r["constructorId"]),
                "grid": grid,
                "position": None if pd.isna(r["positionNumber"]) else int(r["positionNumber"]),
                "points": 0.0 if pd.isna(r["points"]) else float(r["points"]),
                "status": r["reasonRetired"] if isinstance(r["reasonRetired"], str) else str(r["positionText"]),
            })
    return pd.DataFrame(rows, columns=COLUMNS)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=".f1db")
    parser.add_argument("--seasons", default="2014-2026")
    parser.add_argument("--out", default=os.path.join(ROOT, "data", "ml"))
    args = parser.parse_args(argv)
    start, _, end = args.seasons.partition("-")
    db = F1DB(args.source)
    os.makedirs(args.out, exist_ok=True)
    written = {}
    for year in range(int(start), int(end or start) + 1):
        df = season_rows(db, year)
        if df.empty:
            continue
        path = os.path.join(args.out, f"results_{year}.csv")
        df.to_csv(path, index=False)
        written[year] = {"races": int(df["round"].nunique()), "rows": len(df)}
        print(f"{year}: {written[year]['races']} races, {len(df)} rows -> {path}")
    meta_path = os.path.join(args.source, "SOURCE.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
    with open(os.path.join(args.out, "SOURCE.json"), "w", encoding="utf-8") as fh:
        json.dump({"builder": "ml.dataset_f1db", "f1db": meta, "seasons": written, "attribution": ATTRIBUTION},
                  fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
