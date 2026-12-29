"""Build or install the noncommercial Jolpica-based lap replay package."""

import argparse
import os
import shutil
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from scripts import prepare_replay_archive as replay
from scripts.replay_bundle import digest

PACKAGE = replay.ROOT / "data" / "replay" / "jolpica-laps.zip"
NOTICES = ("README.md", "Bacinger.txt", "TracingInsights-2020.txt")
DUMP_SHA256 = "b4fc072e765a13570d19c21d75652a28d7d53e140897d357359681d7b60926b3"
ATTRIBUTION = "Jolpica F1 · CC BY-NC-SA 4.0"
LAYOUTS = {
    "albert_park": "au-1953",
    "americas": "us-2012",
    "bahrain": "bh-2002",
    "baku": "az-2016",
    "catalunya": "es-1991",
    "hockenheimring": "de-1932",
    "hungaroring": "hu-1986",
    "imola": "it-1953",
    "interlagos": "br-1940",
    "istanbul": "tr-2005",
    "jeddah": "sa-2021",
    "losail": "qa-2004",
    "madring": "es-2026",
    "marina_bay": "sg-2008",
    "miami": "us-2022",
    "monaco": "mc-1929",
    "monza": "it-1922",
    "mugello": "it-1914",
    "nurburgring": "de-1927",
    "portimao": "pt-2008",
    "red_bull_ring": "at-1969",
    "ricard": "fr-1969",
    "rodriguez": "mx-1962",
    "sepang": "my-1999",
    "shanghai": "cn-2004",
    "silverstone": "gb-1948",
    "sochi": "ru-2014",
    "spa": "be-1925",
    "suzuka": "jp-1962",
    "vegas": "us-2023",
    "villeneuve": "ca-1978",
    "yas_marina": "ae-2009",
    "zandvoort": "nl-1948",
}


def milliseconds(value):
    hours, minutes, seconds = value.split(":")
    return int((int(hours) * 3600 + int(minutes) * 60 + Decimal(seconds)) * 1000)


def race_records(archive):
    def rows(table):
        return replay.csv_rows(archive, f"formula_one_{table}")

    seasons = {
        r["id"]: int(r["year"])
        for r in rows("season")
        if int(r["year"]) in replay.SEASON_COUNTS
    }
    rounds = {
        r["id"]: r
        for r in rows("round")
        if r["season_id"] in seasons and r["race_number"] and r["is_cancelled"] == "f"
    }
    sessions = {
        r["id"]: r
        for r in rows("session")
        if r["round_id"] in rounds and r["type"] == "R" and r["is_cancelled"] == "f"
    }
    entries = {r["id"]: r for r in rows("sessionentry") if r["session_id"] in sessions}
    round_entries = {r["id"]: r for r in rows("roundentry") if r["round_id"] in rounds}
    team_drivers = {r["id"]: r for r in rows("teamdriver") if r["season_id"] in seasons}
    people, teams, circuits = [
        {r["id"]: r for r in rows(table)} for table in ("driver", "team", "circuit")
    ]
    times = defaultdict(dict)
    for lap in rows("lap"):
        if (
            lap["session_entry_id"] in entries
            and lap["time"]
            and lap["number"]
            and lap["is_deleted"] == "f"
        ):
            times[lap["session_entry_id"]][int(lap["number"])] = milliseconds(
                lap["time"]
            )

    fields = defaultdict(dict)
    for key, row in entries.items():
        member = team_drivers[round_entries[row["round_entry_id"]]["team_driver_id"]]
        team = teams[member["team_id"]]["name"]
        code = people[member["driver_id"]]["abbreviation"]
        session_id = row["session_id"]
        if (
            code == "RSS"
            and seasons[rounds[sessions[session_id]["round_id"]]["season_id"]] == 2015
        ):
            code = "RSI"  # Match the existing F1DB display code for Alexander Rossi.
        if not code or code in fields[session_id]:
            raise ValueError(f"Invalid driver code in session {session_id}")
        position = (
            int(row["position"])
            if row["is_classified"] == "t" and row["position"]
            else None
        )
        info = replay.driver(team, position, int(row["grid"] or 0))
        elapsed = 0
        for lap in range(1, int(row["laps_completed"] or 0) + 1):
            duration = times[key].get(lap, 0)
            if duration <= 0:
                break
            info["spans"].append([lap, elapsed, elapsed + duration])
            elapsed += duration
        if position == 1 and len(info["spans"]) != int(row["laps_completed"]):
            raise ValueError(f"Incomplete winner timing for session {session_id}")
        fields[session_id][code] = info

    # Round numbers can include cancelled events. Keep the app's existing numbering
    # over races that actually ran, and compare podiums to its independent snapshot.
    for year in replay.SEASON_COUNTS:
        completed = sorted(
            (
                (s, rounds[r["round_id"]])
                for s, r in sessions.items()
                if seasons[rounds[r["round_id"]]["season_id"]] == year
            ),
            key=lambda item: int(item[1]["number"]),
        )
        reference = replay.results(year)
        for round_num, (session_id, event) in enumerate(completed, 1):
            circuit = circuits[event["circuit_id"]]
            layout = (
                "sakhir"
                if event["name"] == "Sakhir Grand Prix"
                else LAYOUTS[circuit["reference"]]
            )
            known = reference.get(round_num, {})
            expected = next(
                (code for code, row in known.items() if row["position"] == "1.0"), None
            )
            race_date = known[expected]["date"][:10] if expected else event["date"]
            # Some late starts use a circuit-local date in Jolpica and UTC in F1DB.
            if expected and (
                abs(
                    (
                        date.fromisoformat(race_date)
                        - date.fromisoformat(event["date"])
                    ).days
                )
                > 1
                or fields[session_id].get(expected, {}).get("position") != 1
            ):
                raise ValueError(f"Classification mismatch in {year} round {round_num}")
            yield (
                year,
                round_num,
                race_date,
                event["name"],
                circuit["country"],
                layout,
                fields[session_id],
                ATTRIBUTION,
            )


def names():
    for year, count in replay.SEASON_COUNTS.items():
        yield f"{year}.json"
        for round_num in range(1, count + 1):
            yield f"{year}-{round_num}.json"


def build(dump):
    if digest(dump) != DUMP_SHA256:
        raise ValueError(
            "Unexpected Jolpica dump. Verify the published SHA-256 before updating."
        )
    for name in ("circuits.geojson", "sakhir.json"):
        if digest(replay.RAW / name) != replay.FILES[name][1]:
            raise ValueError(f"Unexpected circuit source {name}")
    PACKAGE.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(dump) as source, TemporaryDirectory() as working:
        root = Path(working)
        replay.publish(
            race_records(source), replay.tracks(), replay.SEASON_COUNTS, out_dir=root
        )
        with ZipFile(PACKAGE, "w", compression=ZIP_DEFLATED) as output:
            for name in names():
                output.writestr(name, (root / name).read_bytes())
            for name in NOTICES:
                output.writestr(name, (PACKAGE.parent / name).read_bytes())


def install(package=PACKAGE):
    target = (
        Path(os.environ.get("F1LAB_PRECOMPUTED_DIR", replay.ROOT / "precomputed"))
        / "lap_replays"
    )
    target.mkdir(parents=True, exist_ok=True)
    # Install only the expected names. Never overwrite an operator's local files.
    with ZipFile(package) as source:
        if (
            sorted(source.namelist()) != sorted((*names(), *NOTICES))
            or source.testzip() is not None
        ):
            raise ValueError("Incomplete or corrupt public lap replay package")
        for name in names():
            dest = target / name
            if not dest.exists():
                temporary = dest.with_suffix(".tmp")
                with source.open(name) as stream, temporary.open("wb") as output:
                    shutil.copyfileobj(stream, output)
                temporary.replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", type=Path, metavar="JOLPICA_ZIP")
    mode.add_argument("--install", action="store_true")
    args = parser.parse_args()
    if args.install:
        install()
    else:
        build(args.build)
