"""Bounded HTTP probe for the clean Linux CI image (no racing provider access)."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import requests

BASE = "http://127.0.0.1:5190"


def check(path, data=None):
    started = time.monotonic()
    response = requests.request(
        "POST" if data else "GET", BASE + path, json=data, timeout=90
    )
    response.raise_for_status()
    print(
        path,
        response.status_code,
        round(time.monotonic() - started, 3),
        "seconds",
        flush=True,
    )
    return response.json()


def main():
    start = time.monotonic()
    while True:
        try:
            check("/ready")
            break
        except requests.ConnectionError:
            if time.monotonic() - start > 120:
                raise
            time.sleep(0.5)
    print("startup seconds", round(time.monotonic() - start, 3))
    drivers = check("/api/fantasy/drivers")["drivers"]
    draft = {"drivers": [d["driver"] for d in drivers[:5]]}
    check("/api/fantasy/simulate", draft)
    with ThreadPoolExecutor(4) as pool:
        jobs = [
            pool.submit(check, path) for path in ["/health", "/ready", "/api/ml/model"]
        ]
        jobs.append(pool.submit(check, "/api/fantasy/simulate", draft))
        for job in jobs:
            job.result()
    print(
        json.dumps(
            {
                "result": "pass",
                "scope": "startup, readiness, model inference, concurrent HTTP",
            }
        )
    )


if __name__ == "__main__":
    main()
