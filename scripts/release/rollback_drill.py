"""
Rollback drill: release candidate -> roll back to last known good -> roll forward.

Each step checks out the ref into its own git worktree, starts it under
Gunicorn with the production config against the fixture providers, runs smoke
checks and stops it. This exercises the code-level rollback (any commit can
be served again and passes its smoke checks; cache keys are versioned so the
two releases do not read each other's cached results). It does NOT exercise
Render's or Vercel's rollback buttons, which need the hosted services.

    python scripts/release/rollback_drill.py --candidate HEAD --known-good e73e1ab --python .venv/bin/python
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PORT = 5088
SMOKE = [
    ("health", "/api/health"),
    ("standings", "/api/season/standings?year=2024"),
    ("calendar", "/api/calendar/season?year=2024"),
    ("telemetry", "/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC"),
]


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def _get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=20) as resp:  # noqa: S310 - local
        return resp.status, json.loads(resp.read())


def serve_and_check(ref, python, label):
    sha = _git("rev-parse", "--short", ref)
    work = tempfile.mkdtemp(prefix=f"drill-{sha}-")
    _git("worktree", "add", "--detach", work, sha)
    step = {"step": label, "ref": ref, "commit": sha}
    started = time.monotonic()
    env = {**os.environ, "PORT": str(PORT), "WEB_CONCURRENCY": "1", "GUNICORN_LOGLEVEL": "warning",
           "PYTHONPATH": work}
    proc = subprocess.Popen([python, "-m", "gunicorn", "-c", os.path.join(work, "gunicorn.conf.py"),
                             "--chdir", os.path.join(work, "scripts"), "e2e_server:app"],
                            cwd=work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        while True:
            try:
                status, body = _get("/api/health")
                if status == 200:
                    break
            except Exception:
                time.sleep(0.1)
            if time.monotonic() - started > 120:
                raise RuntimeError(f"{sha} did not start")
        step["secondsToHealthy"] = round(time.monotonic() - started, 2)
        step["version"] = body.get("version")
        checks = {}
        for name, path in SMOKE:
            status, data = _get(path)
            ok = status == 200 and (name != "standings" or bool(data.get("driverStandings")))
            checks[name] = "PASS" if ok else f"FAIL ({status})"
        step["smoke"] = checks
        step["result"] = "PASS" if all(v == "PASS" for v in checks.values()) else "FAIL"
    finally:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)
        _git("worktree", "remove", "--force", work)
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps(step))
    return step


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--known-good", required=True)
    parser.add_argument("--python", default="python")
    args = parser.parse_args()
    steps = [serve_and_check(args.candidate, args.python, "deploy candidate"),
             serve_and_check(args.known_good, args.python, "roll back to known good"),
             serve_and_check(args.candidate, args.python, "roll forward to candidate")]
    report = {"ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), "steps": steps,
              "result": "PASS" if all(s["result"] == "PASS" for s in steps) else "FAIL",
              "scope": "code-level rollback on this machine; hosting-platform rollback not exercised"}
    out = os.path.join(ROOT, "docs", "release", f"rollback_drill_{datetime.now():%Y%m%d_%H%M}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"{report['result']} -> {out}")
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
