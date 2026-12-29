"""Prepare local, noncommercial lap replays without loading a whole season of telemetry.

Run python -m scripts.prepare_replay_archive [--download]. Existing source files
are reused. A year becomes visible only after every race in it validates.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import shutil
import time
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / ".local"
TIMING = RAW / "timing"
OUT = ROOT / "precomputed" / "lap_replays"
FILES = {
    "Bacinger.txt": (
        "https://raw.githubusercontent.com/bacinger/f1-circuits/fda4a2f74728fa033c81ba8d3b628966a4a095d2/LICENSE.md",
        "f093960027c8ebcc3220000b8316ec29cc6f9149b7625ebad02524bf44ebf2f3",
    ),
    "TracingInsights-2020.txt": (
        "https://raw.githubusercontent.com/TracingInsights-Archive/2020/main/LICENSE",
        "8eaea9798a53c0bb992e5f1a902f5725ca6e321ef7293f9a47e2dbdf79e91c13",
    ),
    "TracingInsights-2025.txt": (
        "https://raw.githubusercontent.com/TracingInsights-Archive/2025/main/LICENSE",
        "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
    ),
    "ergast.zip": (
        "https://www.kaggle.com/api/v1/datasets/download/rohanrao/formula-1-world-championship-1950-2020",
        "29b6cd6c318be56c9bf16ee53ed5b29a82d412079acf389e64a873a292731f21",
    ),
    "circuits.geojson": (
        "https://raw.githubusercontent.com/bacinger/f1-circuits/fda4a2f74728fa033c81ba8d3b628966a4a095d2/f1-circuits.geojson",
        "71b8ca6b456994c34320f39c1f5682a09cab87f632e4eb3f5b318106ba609c63",
    ),
    "sakhir.json": (
        "https://raw.githubusercontent.com/TracingInsights-Archive/2020/main/Sakhir%20Grand%20Prix/Race/PER/12_tel.json",
        "59c7e07313439c077ae62661811b87b2b2c498fd2a7603f29bfaf5a41e27277b",
    ),
}
CIRCUITS = {
    "1": "au-1953",
    "2": "my-1999",
    "3": "bh-2002",
    "4": "es-1991",
    "5": "tr-2005",
    "6": "mc-1929",
    "7": "ca-1978",
    "9": "gb-1948",
    "10": "de-1932",
    "11": "hu-1986",
    "13": "be-1925",
    "14": "it-1922",
    "15": "sg-2008",
    "17": "cn-2004",
    "18": "br-1940",
    "20": "de-1927",
    "21": "it-1953",
    "22": "jp-1962",
    "24": "ae-2009",
    "32": "mx-1962",
    "34": "fr-1969",
    "39": "nl-1948",
    "69": "us-2012",
    "70": "at-1969",
    "71": "ru-2014",
    "73": "az-2016",
    "75": "pt-2008",
    "76": "it-1914",
    "77": "sa-2021",
    "78": "qa-2004",
    "79": "us-2022",
    "80": "us-2023",
}
COLORS = {
    "Red Bull": "4986ff",
    "Mercedes": "2cd9c7",
    "Ferrari": "ff4141",
    "McLaren": "ff942c",
    "Alpine": "ff92ca",
    "Williams": "4ac9ff",
    "Haas": "b6b8c3",
    "Sauber": "6bd159",
    "Force India": "ff9bce",
    "Aston Martin": "24ad93",
    "Renault": "f4df36",
    "Toro Rosso": "9d90ff",
    "Racing Point": "f0a6dd",
    "Lotus": "e5bc64",
    "Caterham": "61b78c",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, allow_nan=False, separators=(",", ":")), encoding="utf-8"
    )
    os.replace(tmp, path)


def download():
    TIMING.mkdir(exist_ok=True, parents=True)
    with requests.Session() as client:
        for name, (url, digest) in FILES.items():
            path = RAW / name
            if not path.exists():
                response = client.get(url, timeout=90)
                response.raise_for_status()
                if hashlib.sha256(response.content).hexdigest() != digest:
                    raise ValueError(
                        f"Unexpected content for {name}. Review the source revision."
                    )
                path.write_bytes(response.content)

        def fetch(endpoint, params, filename):
            path = TIMING / filename
            if path.exists():
                return read(path)
            for attempt in range(4):
                time.sleep(2.25)
                response = client.get(
                    "https://api.openf1.org/v1/" + endpoint, params=params, timeout=40
                )
                if response.status_code != 429 and response.status_code < 500:
                    break
                delay = max(
                    10 * 2**attempt, float(response.headers.get("Retry-After", 0))
                )
                if delay > 120:
                    break
                time.sleep(delay)
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"Missing data in {filename}")
            save(path, rows)
            return rows

        for year in (2025, 2026):
            events = fetch(
                "sessions", {"year": year, "session_name": "Race"}, f"{year}.json"
            )
            for event in events:
                if event.get("is_cancelled"):
                    continue
                key = event["session_key"]
                for endpoint in ["laps", "drivers"] + (
                    ["session_result"] if key == 11436 else []
                ):
                    fetch(endpoint, {"session_key": key}, f"{key}-{endpoint}.json")
                if key == 10033:
                    for d in read(TIMING / "10033-drivers.json"):
                        code = d["name_acronym"]
                        path = TIMING / f"miami-{code}.json"
                        if not path.exists():
                            if not code.isalpha() or len(code) != 3:
                                raise ValueError("Invalid driver code")
                            time.sleep(0.5)
                            response = client.get(
                                "https://raw.githubusercontent.com/TracingInsights-Archive/"
                                f"2025/main/Miami%20Grand%20Prix/Race/{code}/laptimes.json",
                                timeout=30,
                            )
                            response.raise_for_status()
                            save(path, response.json())


def tracks():
    shapes = {}
    for item in read(RAW / "circuits.geojson")["features"]:
        key = item["properties"]["id"]
        points = item["geometry"]["coordinates"]
        x0, y0 = points[0][:2]
        factor = math.cos(math.radians(y0))
        line = [
            [round((x - x0) * factor * 111320, 1), round((y - y0) * 111320, 1)]
            for x, y, *_ in points
        ]
        if line[-1] != line[0]:
            line.append(line[0])
        if key in {"sg-2008", "fr-1969"}:
            line.reverse()
        shapes[key] = line
    # The 2020 outer layout was a different track from the Bahrain GP.
    lap = read(RAW / "sakhir.json")["tel"]
    coords = [[x, y] for x, y in zip(lap["x"][::3], lap["y"][::3])]
    shapes["sakhir"] = coords + coords[:1]
    return shapes


def driver(team, pos, grid, color=None):
    return {
        "team": team,
        "position": pos,
        "grid": grid or None,
        "teamColor": "#" + (color or COLORS.get(team, "d7d9e8")).lstrip("#"),
        "spans": [],
    }


def csv_rows(archive, table):
    with archive.open(table + ".csv") as source:
        yield from csv.DictReader(io.TextIOWrapper(source, encoding="utf-8-sig"))


def ergast_races():
    with zipfile.ZipFile(RAW / "ergast.zip") as z:
        races = {
            r["raceId"]: r
            for r in csv_rows(z, "races")
            if 2014 <= int(r["year"]) <= 2024
        }
        teams = {r["constructorId"]: r["name"] for r in csv_rows(z, "constructors")}
        codes = {r["driverId"]: r["code"] for r in csv_rows(z, "drivers")}
        countries = {r["circuitId"]: r["country"] for r in csv_rows(z, "circuits")}
        roster = defaultdict(dict)
        times = defaultdict(list)
        for r in csv_rows(z, "results"):
            if r["raceId"] in races:
                roster[r["raceId"]][r["driverId"]] = r
        for r in csv_rows(z, "lap_times"):
            if r["raceId"] in races:
                times[r["raceId"], r["driverId"]].append(
                    (int(r["lap"]), int(r["milliseconds"]))
                )
        standings = {year: results(year) for year in range(2014, 2025)}
        for rid, event in races.items():
            year = int(event["year"])
            rnd = int(event["round"])
            rows = standings[year][rnd]
            drivers = {}
            for number, result in roster[rid].items():
                team = teams[result["constructorId"]]
                code = codes[number]
                if year == 2015 and code == "RSS":
                    code = "RSI"  # Alexander Rossi in the bundled F1DB tables.
                row = rows[code]
                pos = int(float(row["position"])) if row["position"] else None
                info = driver(team, pos, int(result["grid"]))
                drivers[code] = info
                elapsed = 0
                for n, duration in sorted(times[rid, number]):
                    # An early flag can put the official finish before the last timing record.
                    if (
                        n > int(result["laps"])
                        or n != len(info["spans"]) + 1
                        or duration <= 0
                    ):
                        break
                    info["spans"].append([n, elapsed, elapsed + duration])
                    elapsed += duration
            circuit = event["circuitId"]
            layout = (
                "sakhir" if event["name"] == "Sakhir Grand Prix" else CIRCUITS[circuit]
            )
            yield (
                int(event["year"]),
                int(event["round"]),
                event["date"],
                event["name"],
                countries[circuit],
                layout,
                drivers,
                "Ergast via Rohan Rao (lap times), F1DB (results)",
            )


MODERN = {
    "Melbourne": "1",
    "Shanghai": "17",
    "Suzuka": "22",
    "Sakhir": "3",
    "Jeddah": "77",
    "Miami": "79",
    "Imola": "21",
    "Monte Carlo": "6",
    "Catalunya": "4",
    "Montreal": "7",
    "Spielberg": "70",
    "Silverstone": "9",
    "Spa-Francorchamps": "13",
    "Hungaroring": "11",
    "Zandvoort": "39",
    "Monza": "14",
    "Baku": "73",
    "Singapore": "15",
    "Austin": "69",
    "Mexico City": "32",
    "Interlagos": "18",
    "Las Vegas": "80",
    "Lusail": "78",
    "Yas Marina Circuit": "24",
    "Kuala Lumpur": "2",
}


def results(year):
    with (ROOT / "data/ml" / f"results_{year}.csv").open(encoding="utf-8") as handle:
        groups = defaultdict(dict)
        for row in csv.DictReader(handle):
            groups[int(row["round"])][row["driver"]] = row
        return groups


def miami(code):
    # OpenF1 has a gap spanning the first 25 laps in this particular session.
    data = read(TIMING / f"miami-{code}.json")
    elapsed = 0
    spans = []
    for n, duration in zip(data["lap"], data["time"], strict=True):
        if (
            not isinstance(duration, (int, float))
            or duration <= 0
            or n != len(spans) + 1
        ):
            break
        end = elapsed + round(duration * 1000)
        spans.append([int(n), elapsed, end])
        elapsed = end
    return spans


def as_ms(date):
    return round(datetime.fromisoformat(date).timestamp() * 1000)


def modern_races(year):
    standings = results(year)
    sessions = sorted(read(TIMING / f"{year}.json"), key=lambda s: s["date_start"])
    completed = [s for s in sessions if not s.get("is_cancelled")]
    for rnd, event in enumerate(completed, 1):
        key = event["session_key"]
        date = event["date_start"][:10]
        location = event["circuit_short_name"]
        layout = "es-2026" if location == "Madring" else CIRCUITS[MODERN[location]]
        rows = standings.get(rnd, {})
        raw = read(TIMING / f"{key}-laps.json")
        names = read(TIMING / f"{key}-drivers.json")
        numbers = {r["driver_number"]: r["name_acronym"] for r in names}
        if not rows and key == 11436:
            # The bundled F1DB snapshot ends at Qatar.
            name = "Abu Dhabi Grand Prix"
            for entry in read(TIMING / f"{key}-session_result.json"):
                rows[numbers[entry["driver_number"]]] = {
                    "position": entry.get("position")
                }
        else:
            recorded = next(iter(rows.values()))
            if recorded["date"][:10] != date:
                raise ValueError(f"Schedule mismatch at {year}/{rnd}")
            name = recorded["event"]
        drivers = {}
        for d in names:
            code = d["name_acronym"]
            row = rows.get(code, {})
            rank = int(float(row["position"])) if row.get("position") else None
            grid = int(float(row["grid"])) if row.get("grid") else None
            drivers[code] = driver(d["team_name"], rank, grid, d.get("team_colour"))
        if key == 10033:
            for code, car in drivers.items():
                car["spans"] = miami(code)
            source = "TracingInsights lap times · F1DB results"
        else:
            source = "OpenF1" if key == 11436 else "OpenF1 lap times · F1DB results"
            origin = min(
                as_ms(l["date_start"])
                for l in raw
                if l["lap_number"] == 1 and l.get("date_start")
            )
            for lap in sorted(raw, key=lambda x: x["lap_number"]):
                duration = lap.get("lap_duration")
                if not duration or duration <= 0 or not lap.get("date_start"):
                    continue
                start = as_ms(lap["date_start"]) - origin
                end = start + round(duration * 1000)
                code = numbers.get(lap["driver_number"])
                if code in drivers:
                    spans = drivers[code]["spans"]
                    if spans and spans[-1][0] >= lap["lap_number"]:
                        continue
                    spans.append([lap["lap_number"], start, end])
        yield year, rnd, date, name, event["country_name"], layout, drivers, source


SEASON_COUNTS = dict(
    enumerate((19, 19, 21, 20, 21, 21, 17, 22, 22, 22, 24, 24, 23), 2014)
)


def publish(records, shapes, years, out_dir=OUT):
    index = defaultdict(list)
    for y, rnd, date, name, country, layout, drivers, source in records:
        podium = [code for code, info in drivers.items() if info["position"] == 1]
        if len(podium) != 1:
            raise ValueError(f"{y} R{rnd}: no unique winner")
        winner = drivers[podium[0]]["spans"]
        if not winner or [r[0] for r in winner] != list(range(1, len(winner) + 1)):
            raise ValueError(
                f"{y} R{rnd}: incomplete lap history for winner {podium[0]}"
            )
        for info in drivers.values():
            previous_lap, previous_start = 0, -1
            for lap, start, end in info["spans"]:
                if (
                    lap <= previous_lap
                    or start < previous_start
                    or start < 0
                    or end <= start
                ):
                    raise ValueError(f"{y} R{rnd}: invalid timed interval")
                previous_lap, previous_start = lap, start
        if winner[-1][-1] > 36000000:
            raise ValueError(f"{y} R{rnd}: invalid clock")
        event = {
            "year": y,
            "round": rnd,
            "name": name,
            "country": country,
            "date": date,
            "totalLaps": len(winner),
        }
        out = dict(
            **event,
            version=1,
            drivers=drivers,
            track=shapes[layout],
            timingSource=source,
            mapSource="TracingInsights"
            if layout == "sakhir"
            else "Bacinger F1 Circuits",
        )
        save(out_dir / f"{y}-{rnd}.json", out)
        index[y].append(event)
    for year in years:
        events = sorted(index[year], key=lambda e: e["round"])
        if [e["round"] for e in events] != list(range(1, SEASON_COUNTS[year] + 1)):
            raise ValueError(f"Missing round in {year}")
        save(out_dir / f"{year}.json", events)
        print(year, len(events), "races", sum(e["totalLaps"] for e in events), "laps")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--download",
        action="store_true",
        help="Fetch free public source data into .local first",
    )
    args = parser.parse_args()
    if args.download:
        download()
    for name, (_, digest) in FILES.items():
        if hashlib.sha256((RAW / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Source integrity mismatch for {name}")
    OUT.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if name.endswith(".txt"):
            shutil.copyfile(RAW / name, OUT / name)
    shapes = tracks()
    publish(ergast_races(), shapes, range(2014, 2025))
    for year in (2025, 2026):
        publish(modern_races(year), shapes, [year])


if __name__ == "__main__":
    main()
