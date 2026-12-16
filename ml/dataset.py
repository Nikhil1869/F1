"""
Collect Grand Prix classifications into CSV files for training.

    python -m ml.dataset --seasons 2018-2025 [--out data/ml]

One file per season (data/ml/results_<year>.csv). Only completed races are
written, and a season file is written only if every completed race loaded,
so a provider hiccup cannot silently produce a partial training set. Uses
FastF1 classification data (no laps or telemetry); FastF1 applies its own
limits for the Jolpica/Ergast backend (4 req/s, 500 req/h unauthenticated at
the time of writing).
"""

import argparse
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from services import fastf1_service  # noqa: E402

COLUMNS = ["year", "round", "date", "event", "driver", "team", "grid", "position", "points", "status"]


def season_rows(year, completed_events, loader=fastf1_service.get_session_results):
    rows, missing = [], []
    for event in completed_events:
        rnd = int(event["RoundNumber"])
        try:
            session = loader(year, rnd, "R")
        except Exception as exc:  # recorded, never silently skipped
            missing.append((rnd, str(exc)[:120]))
            continue
        race_date = event.get("Session5DateUtc") if pd.notna(event.get("Session5DateUtc")) else event["EventDate"]
        for _, r in session.results.iterrows():
            rows.append({
                "year": year, "round": rnd, "date": pd.Timestamp(race_date).isoformat(),
                "event": event["EventName"], "driver": r.get("Abbreviation"), "team": r.get("TeamName"),
                "grid": r.get("GridPosition"), "position": r.get("Position"),
                "points": r.get("Points"), "status": r.get("Status"),
            })
    return pd.DataFrame(rows, columns=COLUMNS), missing


def _parse_seasons(text):
    if "-" in text:
        a, b = (int(x) for x in text.split("-"))
        return list(range(a, b + 1))
    return [int(x) for x in text.split(",")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seasons", required=True, help="e.g. 2018-2025 or 2023,2024")
    parser.add_argument("--out", default=os.path.join(ROOT, "data", "ml"))
    args = parser.parse_args(argv)
    fastf1_service.init_cache()
    os.makedirs(args.out, exist_ok=True)
    status = 0
    for year in _parse_seasons(args.seasons):
        events = fastf1_service.get_completed_events(year)
        frame, missing = season_rows(year, events)
        if missing:
            status = 1
            print(f"{year}: NOT written — {len(missing)} race(s) failed to load: {missing[:3]}")
            continue
        path = os.path.join(args.out, f"results_{year}.csv")
        frame.to_csv(path, index=False)
        print(f"{year}: {len(events)} races, {len(frame)} rows → {path}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
