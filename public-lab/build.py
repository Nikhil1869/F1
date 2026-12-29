"""Build the static results explorer from F1DB-derived CSVs already in Git."""
import argparse
import csv
import json
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "ml"
ASSETS = ROOT / "public-lab" / "site"


def optional_int(value):
    return int(float(value)) if value else None


def build(output):
    seasons = {}
    for path in sorted(SOURCE.glob("results_*.csv")):
        year = int(path.stem.removeprefix("results_"))
        races = defaultdict(lambda: {"entries": []})
        with path.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source):
                assert int(row["year"]) == year
                race = races[int(row["round"])]
                race.update(name=row["event"], date=row["date"][:10])
                race["entries"].append({
                    "driver": row["driver"], "team": row["team"],
                    "grid": optional_int(row["grid"]), "position": optional_int(row["position"]),
                    "points": float(row["points"] or 0),
                })
        for race in races.values():
            race["entries"].sort(key=lambda entry: entry["position"] or 999)
            if sum(e["position"] == 1 for e in race["entries"]) != 1:
                raise ValueError(f"Missing unique winner: {year} {race['name']}")
        seasons[year] = dict(sorted(races.items()))
    if not seasons:
        raise ValueError("No checked-in results files")
    shutil.copytree(ASSETS, output, dirs_exist_ok=True)
    (output / "results.json").write_text(
        json.dumps(seasons, separators=(",", ":"), allow_nan=False), encoding="utf-8"
    )
    print(f"Built {len(seasons)} seasons and {sum(map(len, seasons.values()))} race results")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
