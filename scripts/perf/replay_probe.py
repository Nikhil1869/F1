"""Offline measurement. Requires a prepared local replay and dev dependencies."""

import argparse
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from statistics import mean

import numpy as np
import psutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("year", type=int)
    parser.add_argument("round", type=int)
    parser.add_argument("--clients", type=int, default=4)
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--chunk-size", type=int, default=1500)
    args = parser.parse_args()
    os.environ.update(ACCOUNTS_ENABLED="false", PREWARM_ON_START="false")
    from app import app
    from routes.replay_routes import _cache_path

    path = _cache_path(args.year, args.round, "R", 5)
    if not os.path.isfile(path):
        parser.error("Prepare the local replay first")
    logging.disable(logging.INFO)
    proc = psutil.Process()
    url = (
        f"/api/replay/telemetry?year={args.year}&round={args.round}"
        f"&session_type=R&sample_rate=5&chunk=0&chunk_size={args.chunk_size}"
    )

    def get(_):
        start = time.perf_counter()
        with app.test_client() as client:
            response = client.get(url, headers={"Accept-Encoding": "gzip"})
            elapsed = (time.perf_counter() - start) * 1000
            return (
                elapsed,
                response.status_code,
                len(response.data),
                proc.memory_info().rss,
            )

    base = proc.memory_info().rss
    cold = get(0)
    if cold[1] != 200:
        raise RuntimeError(f"Cache unavailable ({cold[1]})")
    start, cpu = time.perf_counter(), time.process_time()
    with ThreadPoolExecutor(args.clients) as pool:
        rows = list(pool.map(get, range(args.count)))
    wall = time.perf_counter() - start
    times = [r[0] for r in rows]
    print(
        json.dumps(
            dict(
                race=f"{args.year}/{args.round}",
                clients=args.clients,
                count=args.count,
                size=args.chunk_size,
                disk_bytes=os.stat(path).st_size,
                gzip_bytes=cold[2],
                disk_ms=cold[0],
                p50_p95_p99_ms=np.percentile(times, [50, 95, 99]).tolist(),
                mean_ms=mean(times),
                rps=args.count / wall,
                cpu_s=time.process_time() - cpu,
                errors=sum(r[1] != 200 for r in rows),
                initial_mib=base / 2**20,
                sampled_max_mib=max(r[3] for r in [cold, *rows]) / 2**20,
            )
        )
    )
    if any(r[1] != 200 for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
