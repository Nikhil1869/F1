"""
Independent reference data from F1DB (https://github.com/f1db/f1db).

F1DB is an open-source Formula 1 database (CC BY 4.0) built from official
classifications. The app never serves it; we use it only to check what the
app computes from FastF1/OpenF1 against an independent source.

Usage:
    python -m verification.f1db download --dest .f1db            # latest CSV release
    python -m verification.f1db extract --source .f1db --years 2024 2025 2026 \
        --out tests/data/f1db                                     # small test fixture

Reading the CSVs needs only pandas. Files are parsed as data (never executed).
"""

import argparse
import hashlib
import io
import json
import os
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone

import pandas as pd

RELEASE_URL = "https://github.com/f1db/f1db/releases/latest/download/f1db-csv.zip"
ATTRIBUTION = ("Reference data: F1DB (https://github.com/f1db/f1db), licensed CC BY 4.0. "
               "Used only to verify this app's calculations; not served to users.")

_TABLES = {
    "races": "f1db-races.csv",
    "results": "f1db-races-race-results.csv",
    "sprint": "f1db-races-sprint-race-results.csv",
    "pit_stops": "f1db-races-pit-stops.csv",
    "fastest_laps": "f1db-races-fastest-laps.csv",
    "driver_standings_round": "f1db-races-driver-standings.csv",
    "constructor_standings_round": "f1db-races-constructor-standings.csv",
    "drivers": "f1db-drivers.csv",
    "constructors": "f1db-constructors.csv",
}


class F1DB:
    """Read-only access to an extracted F1DB CSV release."""

    def __init__(self, directory):
        if not os.path.isdir(directory):
            raise FileNotFoundError(f"F1DB directory not found: {directory}")
        self.directory = directory
        self._frames = {}

    def table(self, name):
        if name not in self._frames:
            path = os.path.join(self.directory, _TABLES[name])
            self._frames[name] = pd.read_csv(path, low_memory=False)
        return self._frames[name]

    # -- lookups -----------------------------------------------------------
    def driver_code(self, driver_id):
        if not hasattr(self, "_codes"):
            d = self.table("drivers")
            self._codes = dict(zip(d["id"], d["abbreviation"]))
        return self._codes.get(driver_id, driver_id)

    def constructor_name(self, constructor_id):
        if not hasattr(self, "_teams"):
            c = self.table("constructors")
            self._teams = dict(zip(c["id"], c["name"]))
        return self._teams.get(constructor_id, constructor_id)

    def race(self, year, rnd):
        r = self.table("races")
        row = r[(r["year"] == year) & (r["round"] == rnd)]
        if row.empty:
            return None
        row = row.iloc[0]
        return {
            "year": int(year), "round": int(rnd), "grandPrixId": row["grandPrixId"],
            "officialName": row["officialName"], "date": row["date"],
            "direction": row["direction"], "courseLengthKm": float(row["courseLength"]),
            "laps": None if pd.isna(row["laps"]) else int(row["laps"]),
        }

    def completed_rounds(self, year):
        res = self.table("results")
        return sorted(int(r) for r in res[res["year"] == year]["round"].unique())

    # -- classifications ---------------------------------------------------
    def _classification(self, table, year, rnd):
        t = self.table(table)
        t = t[(t["year"] == year) & (t["round"] == rnd)].sort_values("positionDisplayOrder")
        rows = []
        for _, r in t.iterrows():
            rows.append({
                "position": None if pd.isna(r["positionNumber"]) else int(r["positionNumber"]),
                "positionText": str(r["positionText"]),
                "code": self.driver_code(r["driverId"]),
                "team": self.constructor_name(r["constructorId"]),
                "laps": None if pd.isna(r["laps"]) else int(r["laps"]),
                "points": 0.0 if pd.isna(r["points"]) else float(r["points"]),
                "grid": None if pd.isna(r["gridPositionNumber"]) else int(r["gridPositionNumber"]),
                "reasonRetired": None if pd.isna(r["reasonRetired"]) else str(r["reasonRetired"]),
            })
        return rows

    def race_classification(self, year, rnd):
        return self._classification("results", year, rnd)

    def sprint_classification(self, year, rnd):
        return self._classification("sprint", year, rnd)

    def pit_stop_counts(self, year, rnd):
        p = self.table("pit_stops")
        p = p[(p["year"] == year) & (p["round"] == rnd)]
        return {self.driver_code(d): int(n) for d, n in p.groupby("driverId").size().items()}

    def fastest_laps_ms(self, year, rnd):
        f = self.table("fastest_laps")
        f = f[(f["year"] == year) & (f["round"] == rnd)]
        return {self.driver_code(r["driverId"]): int(r["timeMillis"])
                for _, r in f.iterrows() if not pd.isna(r["timeMillis"])}

    def standings_after(self, year, rnd):
        """Official driver and constructor standings after a given round."""
        d = self.table("driver_standings_round")
        d = d[(d["year"] == year) & (d["round"] == rnd)].sort_values("positionDisplayOrder")
        c = self.table("constructor_standings_round")
        c = c[(c["year"] == year) & (c["round"] == rnd)].sort_values("positionDisplayOrder")
        return {
            "drivers": [{"position": int(r["positionNumber"]), "code": self.driver_code(r["driverId"]),
                         "points": float(r["points"])} for _, r in d.iterrows()],
            "constructors": [{"position": int(r["positionNumber"]), "team": self.constructor_name(r["constructorId"]),
                              "points": float(r["points"])} for _, r in c.iterrows()],
        }


# -- CLI -----------------------------------------------------------------------

def download(dest, url=RELEASE_URL):
    os.makedirs(dest, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 - fixed https URL
        blob = resp.read()
    digest = hashlib.sha256(blob).hexdigest()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for member in zf.namelist():
            # Flat CSV archive: refuse anything that is not a plain file name.
            if os.path.basename(member) != member or not member.endswith(".csv"):
                continue
            with zf.open(member) as src, open(os.path.join(dest, member), "wb") as out:
                out.write(src.read())
    meta = {"source": url, "sha256": digest, "downloadedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with open(os.path.join(dest, "SOURCE.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    return meta


def extract_fixture(source, years, out):
    """Write the small CSV fixture used by tests/test_reference_standings.py."""
    db = F1DB(source)
    os.makedirs(out, exist_ok=True)
    results, standings = [], []
    for year in years:
        rounds = db.completed_rounds(year)
        for rnd in rounds:
            for session, rows in (("R", db.race_classification(year, rnd)), ("S", db.sprint_classification(year, rnd))):
                for r in rows:
                    results.append({"year": year, "round": rnd, "session": session, "code": r["code"],
                                    "team": r["team"], "classified": r["position"] if r["position"] else "R",
                                    "points": r["points"]})
        final = db.standings_after(year, rounds[-1])
        for r in final["drivers"]:
            standings.append({"year": year, "afterRound": rounds[-1], "kind": "driver", "position": r["position"],
                              "entry": r["code"], "points": r["points"]})
        for r in final["constructors"]:
            standings.append({"year": year, "afterRound": rounds[-1], "kind": "constructor",
                              "position": r["position"], "entry": r["team"], "points": r["points"]})
    pd.DataFrame(results).to_csv(os.path.join(out, "results.csv"), index=False)
    pd.DataFrame(standings).to_csv(os.path.join(out, "standings.csv"), index=False)
    meta_path = os.path.join(source, "SOURCE.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
    meta.update({"years": list(years), "attribution": ATTRIBUTION})
    with open(os.path.join(out, "SOURCE.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    return len(results), len(standings)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--dest", default=".f1db")
    e = sub.add_parser("extract")
    e.add_argument("--source", default=".f1db")
    e.add_argument("--years", type=int, nargs="+", required=True)
    e.add_argument("--out", default=os.path.join("tests", "data", "f1db"))
    args = parser.parse_args(argv)
    if args.cmd == "download":
        print(json.dumps(download(args.dest), indent=2))
    else:
        n_res, n_st = extract_fixture(args.source, args.years, args.out)
        print(f"wrote {n_res} result rows and {n_st} standings rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
