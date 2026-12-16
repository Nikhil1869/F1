"""Profile isolated processes with real local data. Run with python -m scripts.perf.free_profile."""

import json
import os
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psutil


def main():
    os.environ.update(
        APP_ENV="production",
        SECRET_KEY=secrets.token_hex(32),
        ACCOUNTS_ENABLED="false",
        PREWARM_ON_START="false",
        F1LAB_SESSION_CACHE_MAX="1",
        F1LAB_MAX_LOAD_WORKERS="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
    )
    process = psutil.Process()
    peak = 0

    def sample():
        nonlocal peak
        while True:
            peak = max(peak, process.memory_info().rss)
            time.sleep(0.01)

    threading.Thread(target=sample, daemon=True).start()

    def measure(label, func):
        nonlocal peak
        peak = 0
        t = time.perf_counter()
        status = func()
        mem = process.memory_info()
        print(
            json.dumps(
                dict(
                    label=label,
                    ms=round((time.perf_counter() - t) * 1000, 1),
                    rssMiB=round(mem.rss / 2**20, 1),
                    peakMiB=round(max(peak, mem.rss) / 2**20, 1),
                    status=status,
                )
            ),
            flush=True,
        )

    def load():
        global app
        from app import app

    measure("startup", load)
    measure("idle", lambda: time.sleep(2))

    def request(path, body=None):
        with app.test_client() as client:
            reply = client.open(
                "https://localhost/" + path,
                method="GET" if body is None else "POST",
                json=body,
                headers={"Accept-Encoding": "gzip"},
            )
            return reply.status_code

    measure("ready", lambda: request("ready"))
    measure("health", lambda: request("health"))
    if "race-telemetry" in sys.argv:
        from routes.replay_routes import _build_sampled_replay_data

        def process_race():
            data = _build_sampled_replay_data(2024, 16, "R", 5)
            if data["frames"][-1]["lap"] != 53:
                raise RuntimeError("Partial Italian GP replay")
            return len(data["frames"])

        measure("race telemetry processing", process_race)
        return
    if "telemetry" in sys.argv:
        measure(
            "telemetry",
            lambda: request(
                "api/data/telemetry?year=2024&round=5&session=Q&d1=VER&d2=PER"
            ),
        )
        return

    def model():
        pool = (
            app.test_client()
            .get("https://localhost/api/fantasy/drivers")
            .json["drivers"]
        )
        return request(
            "api/fantasy/simulate", {"drivers": [row["driver"] for row in pool[:5]]}
        )

    measure("inference", model)
    measure("warm inference", model)
    measure("lap", lambda: request("api/replay/laps?year=2015&round=13"))

    def race(rnd):
        return request(
            f"api/replay/telemetry?year=2024&round={rnd}&sample_rate=5&chunk=0"
        )

    measure("replay", lambda: race(5))
    measure("warm replay", lambda: race(5))
    with ThreadPoolExecutor(4) as pool:
        measure("concurrent", lambda: list(pool.map(race, [1, 5, 8, 16])))


if __name__ == "__main__":
    main()
