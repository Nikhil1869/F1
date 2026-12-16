"""
Run the app's real standings calculation over official classifications from
F1DB and compare with F1DB's official tables, season by season.

    python -m verification.standings_check --source .f1db --years 2010-2026

The provider is replaced by F1DB rows shaped like FastF1 results; the
calculation (routes.season_routes.build_standings) is the production code.
"""

import argparse
import json
import sys

import pandas as pd

from routes import season_routes
from verification import compare
from verification.f1db import F1DB


class _Session:
    def __init__(self, rows):
        self.results = pd.DataFrame({
            "Abbreviation": [r["code"] for r in rows],
            "TeamName": [r["team"] for r in rows],
            "Points": [r["points"] for r in rows],
            "ClassifiedPosition": [str(r["position"]) if r["position"] else "R" for r in rows],
        })


def check_year(db, year):
    rounds = db.completed_rounds(year)
    sprint_rounds = {r for r in rounds if db.sprint_classification(year, r)}

    def loader(_year, wanted, session_type="R", **_kw):
        get = db.race_classification if session_type == "R" else db.sprint_classification
        return {r: _Session(get(year, r)) for r in wanted}

    original = season_routes.load_sessions_concurrent
    season_routes.load_sessions_concurrent = loader
    try:
        events = [{"RoundNumber": r, "EventName": f"Round {r}",
                   "EventFormat": "sprint_qualifying" if r in sprint_rounds else "conventional"} for r in rounds]
        result = season_routes.build_standings(year, events)
    finally:
        season_routes.load_sessions_concurrent = original
    return compare.compare_standings(result, db.standings_after(year, rounds[-1]))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=".f1db")
    parser.add_argument("--years", default="2010-2026")
    args = parser.parse_args(argv)
    start, _, end = args.years.partition("-")
    db = F1DB(args.source)
    report = {}
    for year in range(int(start), int(end or start) + 1):
        result = check_year(db, year)
        report[year] = result
        print(f"{year}: {result['status']}  {'; '.join(result['details'][:4])}")
    print(json.dumps({"match": sum(r["status"] == "MATCH" for r in report.values()),
                      "differ": sum(r["status"] == "DIFF" for r in report.values())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
