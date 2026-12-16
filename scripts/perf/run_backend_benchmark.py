"""
Backend benchmark: cold start, payload sizes and load at 1/5/10/25 users.

Starts the fixture-backed API under Gunicorn with the production settings
(1 process, gthread, 8 threads), measures it, and writes
docs/perf/backend_<timestamp>.json. Linux/macOS (Gunicorn does not run on
Windows; use WSL or Docker there). Needs `pip install locust` in any env.

    python scripts/perf/run_backend_benchmark.py --python .venv/bin/python --locust locust
"""

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PORT = 5077
BASE = f"http://127.0.0.1:{PORT}"
HZ = os.sysconf("SC_CLK_TCK")


def _get(path, timeout=30, gzip_ok=False):
    started = time.monotonic()
    req = urllib.request.Request(BASE + path, headers={"Accept-Encoding": "gzip"} if gzip_ok else {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - local only
        body = resp.read()
        return resp.status, body, time.monotonic() - started


def _proc_stats(pid):
    with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
        parts = fh.read().rsplit(")", 1)[1].split()
    ticks = int(parts[11]) + int(parts[12])
    rss_kb = 0
    with open(f"/proc/{pid}/status", encoding="ascii") as fh:
        for line in fh:
            if line.startswith("VmRSS:"):
                rss_kb = int(line.split()[1])
    return ticks / HZ, rss_kb / 1024


def _worker_pid(master_pid):
    out = subprocess.run(["pgrep", "-P", str(master_pid)], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else master_pid


class Sampler(threading.Thread):
    """Samples the (single) worker's CPU and RSS; follows it if Gunicorn replaces it."""

    def __init__(self, master_pid):
        super().__init__(daemon=True)
        self.master, self.samples, self.stop, self.restarts = master_pid, [], threading.Event(), 0

    def run(self):
        pid = _worker_pid(self.master)
        last_cpu, last_t = _proc_stats(pid)[0], time.monotonic()
        while not self.stop.wait(0.5):
            try:
                cpu, rss = _proc_stats(pid)
            except FileNotFoundError:
                time.sleep(0.2)
                new = _worker_pid(self.master)
                if new != pid:
                    self.restarts += 1
                pid = new
                try:
                    last_cpu, last_t = _proc_stats(pid)[0], time.monotonic()
                except FileNotFoundError:
                    pass
                continue
            now = time.monotonic()
            self.samples.append({"cpuPct": round(100 * (cpu - last_cpu) / (now - last_t), 1), "rssMb": round(rss, 1)})
            last_cpu, last_t = cpu, now

    def summary(self):
        if not self.samples:
            return {"workerRestarts": self.restarts}
        cpu = sorted(s["cpuPct"] for s in self.samples)
        return {"cpuPctMean": round(sum(cpu) / len(cpu), 1), "cpuPctP95": cpu[int(0.95 * (len(cpu) - 1))],
                "rssMbMax": max(s["rssMb"] for s in self.samples), "workerRestarts": self.restarts}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default=sys.executable, help="interpreter with the app's requirements")
    parser.add_argument("--locust", default="locust")
    parser.add_argument("--users", default="1,5,10,25")
    parser.add_argument("--duration", default="60s")
    args = parser.parse_args()

    env = {**os.environ, "PORT": str(PORT), "WEB_CONCURRENCY": "1", "GUNICORN_THREADS": "8",
           "GUNICORN_MAX_REQUESTS": os.getenv("GUNICORN_MAX_REQUESTS", "10000"),
           "LOG_FORMAT": "json", "GUNICORN_LOGLEVEL": "warning"}
    log_path = tempfile.mktemp(prefix="f1lab-bench-", suffix=".log")
    started = time.monotonic()
    server = subprocess.Popen(
        [args.python, "-m", "gunicorn", "-c", os.path.join(ROOT, "gunicorn.conf.py"), "--chdir",
         os.path.join(ROOT, "scripts"), "e2e_server:app"],
        cwd=ROOT, env=env, stdout=open(log_path, "w"), stderr=subprocess.STDOUT, start_new_session=True)
    report = {"startedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "server": "gunicorn gthread, 1 process x 8 threads, fixture providers (no network)",
              "machine": {"cpus": os.cpu_count(), "python": args.python}}
    try:
        while True:
            try:
                status, _, _ = _get("/api/health", timeout=2)
                if status == 200:
                    break
            except Exception:
                time.sleep(0.05)
            if time.monotonic() - started > 120:
                raise SystemExit("server did not start")
        report["coldStartSeconds"] = round(time.monotonic() - started, 2)
        worker = _worker_pid(server.pid)
        report["idleRssMb"] = round(_proc_stats(worker)[1], 1)

        first_last = {}
        for name, path in (("standings", "/api/season/standings?year=2024"),
                           ("telemetry", "/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC"),
                           ("telemetryFull", "/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC&resolution=full"),
                           ("sessionDrivers", "/api/session/drivers?year=2024&round=1&session=R"),
                           ("radar", "/api/radar?year=2024&driver=VER"),
                           ("raceOverview", "/api/race/overview?year=2024&round=1")):
            _, body, first = _get(path)
            warm = sorted(_get(path)[2] for _ in range(20))
            wire = _get(path, gzip_ok=True)[1]
            first_last[name] = {"firstMs": round(first * 1000, 1), "warmP50Ms": round(warm[10] * 1000, 1),
                                "bytes": len(body), "wireBytesWithGzip": len(wire)}
        report["endpoints"] = first_last

        runs = []
        for users in [int(u) for u in args.users.split(",")]:
            sampler = Sampler(server.pid)
            sampler.start()
            prefix = tempfile.mktemp(prefix=f"locust-{users}-")
            subprocess.run([args.locust, "-f", os.path.join(ROOT, "scripts", "perf", "locustfile.py"), "--headless",
                            "-u", str(users), "-r", str(max(1, users // 5)), "-t", args.duration, "-H", BASE,
                            "--csv", prefix, "--only-summary"], check=True, capture_output=True)
            sampler.stop.set()
            sampler.join()
            with open(prefix + "_stats.csv", encoding="utf-8") as fh:
                rows = {r["Name"]: r for r in csv.DictReader(fh)}
            agg = rows["Aggregated"]
            reqs, fails = int(agg["Request Count"]), int(agg["Failure Count"])
            runs.append({
                "users": users, "requests": reqs, "rps": round(float(agg["Requests/s"]), 1),
                "p50Ms": float(agg["50%"]), "p95Ms": float(agg["95%"]), "p99Ms": float(agg["99%"]),
                "errorRate": round(fails / reqs, 4) if reqs else None, **sampler.summary(),
                "slowestRouteP95": max(((n, float(r["95%"])) for n, r in rows.items() if n != "Aggregated"),
                                       key=lambda x: x[1]),
            })
            print(json.dumps(runs[-1]))
        report["load"] = runs
        report["afterLoadRssMb"] = round(_proc_stats(_worker_pid(server.pid))[1], 1)
        report["metricsEndpoint"] = json.loads(_get("/api/metrics")[1])["memory"]
    finally:
        os.killpg(server.pid, signal.SIGTERM)
        server.wait(timeout=30)

    out_dir = os.path.join(ROOT, "docs", "perf")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"backend_{datetime.now():%Y%m%d_%H%M}.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"report: {out}")


if __name__ == "__main__":
    main()
