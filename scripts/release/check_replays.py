"""Check every replay through the web origin, serially. Use --local for Flask test client."""

import argparse
import time
from urllib.parse import urlsplit

import requests

from scripts.prepare_replay_archive import SEASON_COUNTS, results
from scripts.replay_bundle import FULL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--site")
    group.add_argument("--local", action="store_true")
    parser.add_argument(
        "--timing-only",
        action="store_true",
        help="Verify the public lap package without rebuilding telemetry.",
    )
    args = parser.parse_args()
    if args.local:
        from app import app

        client = app.test_client()
    else:
        url = urlsplit(args.site)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.query
            or url.username
            or url.path not in ("", "/")
        ):
            parser.error("Use an HTTPS origin")
        client = requests.Session()

    def get(path):
        path = "/api/replay/" + path
        if args.local:
            response = client.get(path)
        else:
            time.sleep(1.2)
            response = client.get(
                args.site.rstrip("/") + path, timeout=110, allow_redirects=False
            )
        if response.status_code != 200:
            raise RuntimeError(f"{path}: HTTP {response.status_code}")
        return response.get_json() if args.local else response.json()

    total = 0
    laps = 0
    for year, count in SEASON_COUNTS.items():
        rows = results(year)
        events = get(f"sessions?year={year}")["events"]
        if len(events) != count:
            raise ValueError(year)
        for rnd, event in enumerate(events, 1):
            full = (year, rnd) in FULL
            if (
                event["round"] != rnd
                or not event["hasLapReplay"]
                or (not args.timing_only and event["hasTelemetry"] != full)
            ):
                raise ValueError(event)
            query = f"year={year}&round={rnd}"
            data = get("laps?" + query)
            winners = [c for c, d in data["drivers"].items() if d["position"] == 1]
            if (
                data["fidelity"] != "historical_timing_estimated_positions"
                or data["year"] != year
                or data["round"] != rnd
                or not data["track"]
                or len(winners) != 1
                or len(data["drivers"][winners[0]]["spans"]) != event["totalLaps"]
            ):
                raise ValueError(query)
            if rnd in rows and float(rows[rnd][winners[0]]["position"]) != 1:
                raise ValueError("Wrong winner " + query)
            if full and not args.timing_only:
                end = 0
                for i in range(2):
                    block = get(f"telemetry?{query}&sample_rate=5&chunk={i}")
                    if (
                        block["fidelity"] != "full_telemetry"
                        or block["startFrame"] != end
                        or not block["frames"]
                    ):
                        raise ValueError("Missing segment " + query)
                    if i == 0 and block["drivers"][winners[0]]["position"] != 1:
                        raise ValueError("Wrong classification " + query)
                    end += len(block["frames"])
                if (
                    end != block["totalFrames"]
                    or block["frames"][-1]["lap"] != event["totalLaps"]
                ):
                    raise ValueError("Incomplete replay " + query)
            total += 1
            laps += event["totalLaps"]
        print(year, count, "passed", flush=True)
    print(
        total,
        "races",
        laps,
        "laps",
        0 if args.timing_only else len(FULL),
        "telemetry races checked",
    )


if __name__ == "__main__":
    main()
