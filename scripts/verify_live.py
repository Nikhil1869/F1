"""
Opt-in LIVE verification against the real FastF1 and OpenF1 services,
cross-checked against an independent reference (F1DB).

The automated test suite never touches the network. This script does: it
calls the real providers through the Flask app (in-process, nothing is
deployed) and, with --reference, compares what the app computes with F1DB's
official classifications, standings, pit stops, fastest laps, lap lengths and
circuit directions.

Usage (from the repository root, venv active; needs internet):
    python -m verification.f1db download --dest .f1db
    python scripts/verify_live.py --suite release --reference .f1db
    python scripts/verify_live.py --suite release --reference .f1db --with-replay
    python scripts/verify_live.py --year 2024 --round 5            # smoke checks only

The release suite covers the 2024 Bahrain GP (round 1), 2024 Australian GP
(round 3), 2024 Chinese GP sprint weekend (round 5) and the latest completed
2026 race in the reference data.

Writes docs/verification/live_<timestamp>.json. Exit code 1 if any request
failed or any reference comparison found a difference.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("RATELIMIT_ENABLED", "false")

from app import create_app  # noqa: E402
from verification import compare  # noqa: E402
from verification.f1db import ATTRIBUTION, F1DB  # noqa: E402

SLOW_SECONDS = 25
RELEASE_SESSIONS = [(2024, 1), (2024, 3), (2024, 5)]


class Runner:
    def __init__(self, client):
        self.client = client
        self.requests = []
        self.findings = []

    def get(self, feature, url, expect=(200,), method="GET", body=None):
        started = time.monotonic()
        resp = self.client.open(url, method=method, json=body)
        elapsed = time.monotonic() - started
        data = resp.get_json(silent=True)
        ok = resp.status_code in expect
        status = ("SLOW" if elapsed > SLOW_SECONDS else "PASS") if ok else "FAIL"
        note = "" if ok else ((data or {}).get("error", "") if isinstance(data, dict) else "")
        self.requests.append({"feature": feature, "url": url, "status": status, "http": resp.status_code,
                              "seconds": round(elapsed, 1), "note": note})
        print(f"{status:4}  {resp.status_code}  {elapsed:6.1f}s  {feature:42} {note}")
        return data if ok else None

    def record(self, session, result):
        result = {"session": session, **result}
        self.findings.append(result)
        detail = "; ".join(result["details"][:3])
        print(f"      {result['status']:7} {result['check']:22} {detail}")

    def wait_job(self, job_id, timeout=900):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.client.get(f"/api/session/status/{job_id}").get_json() or {}
            if status.get("status") in {"ready", "error", "failed"}:
                return status
            time.sleep(2)
        return {"status": "timeout"}


def smoke(run, y, r):
    run.get("Health", "/api/health")
    run.get("Readiness", "/api/ready", expect=(200, 503))
    run.get("Dashboard: latest race points", "/api/data/team-points")
    run.get("Calendar: season", f"/api/calendar/season?year={y}")
    run.get("Head to head: drivers", f"/api/h2h/drivers?year={y}")
    run.get("Radar", f"/api/radar?year={y}&driver=VER")
    run.get("Replay: race list", f"/api/replay/sessions?year={y}")
    run.get("ML: model card", "/api/ml/model", expect=(200, 503))


def verify_session(run, db, y, r, with_replay):
    tag = f"{y} R{r}"
    race = db.race(y, r) if db else None
    print(f"\n== {tag} {race['officialName'] if race else ''}")

    overview = run.get(f"{tag} race classification", f"/api/race/overview?year={y}&round={r}")
    if db:
        run.record(tag, compare.compare_classification(overview, db.race_classification(y, r)))
        sprint_ref = db.sprint_classification(y, r)
        if sprint_ref:
            sprint = run.get(f"{tag} sprint classification", f"/api/session/drivers?year={y}&round={r}&session=S")
            run.record(f"{tag} sprint", compare.compare_classification(sprint, sprint_ref))

    laps = run.get(f"{tag} lap times", f"/api/laptimes/analysis?year={y}&round={r}")
    if db:
        fastest = db.table("fastest_laps")
        row = fastest[(fastest.year == y) & (fastest["round"] == r) & (fastest.positionDisplayOrder == 1)]
        lap_no = int(row.iloc[0]["lap"]) if not row.empty else None
        run.record(tag, compare.compare_fastest_lap(laps, db.fastest_laps_ms(y, r), lap_no))

    job = run.get(f"{tag} session load (async)", "/api/session/load", expect=(200, 202), method="POST",
                  body={"year": y, "round": r, "session": "R"})
    if job and job.get("job_id"):
        state = run.wait_job(job["job_id"])
        if state.get("status") != "ready":
            run.requests.append({"feature": f"{tag} session load result", "status": "FAIL",
                                 "note": state.get("error") or state.get("status")})
    strategy = run.get(f"{tag} tyre strategy", f"/api/strategy?year={y}&round={r}")
    if db:
        run.record(tag, compare.compare_pit_stops(strategy, db.pit_stop_counts(y, r)))

    top = [d["driver"] for d in (overview or {}).get("drivers", [])[:2]] or ["VER", "LEC"]
    if len(top) == 2:
        tel = run.get(f"{tag} telemetry {top[0]} vs {top[1]}",
                      f"/api/data/telemetry?year={y}&round={r}&session=Q&d1={top[0]}&d2={top[1]}")
        if db and race:
            run.record(tag, compare.check_lap_length(tel, race["courseLengthKm"]))

    if with_replay:
        url = f"/api/replay/telemetry?year={y}&round={r}&sample_rate=5"
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            resp = run.client.get(url)
            if resp.status_code != 202:
                break
            time.sleep(5)
        first = run.get(f"{tag} replay first chunk", url)
        if first and db and race:
            run.record(tag, compare.check_track_direction(first, race["direction"]))
            last_index = int(first.get("totalChunks", 1)) - 1
            last = first if last_index == 0 else run.get(f"{tag} replay last chunk", f"{url}&chunk={last_index}")
            frames = (last or {}).get("frames") or []
            run.record(tag, compare.compare_replay_order(frames[-1] if frames else None,
                                                         db.race_classification(y, r)))


def verify_standings(run, db, year):
    st = run.get(f"{year} season standings", f"/api/season/standings?year={year}")
    if db and st:
        after = int(st.get("racesCompleted") or 0)
        if after:
            run.record(f"{year} standings after R{after}", compare.compare_standings(st, db.standings_after(year, after)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", choices=["smoke", "release"], default="smoke")
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--round", type=int, default=5)
    parser.add_argument("--reference", help="directory with an extracted F1DB CSV release")
    parser.add_argument("--with-replay", action="store_true", help="also build race replays (slow)")
    args = parser.parse_args()

    db = F1DB(args.reference) if args.reference else None
    app = create_app(overrides={"RATELIMIT_ENABLED": False})
    run = Runner(app.test_client())
    started = datetime.now(timezone.utc)
    print(f"Live verification ({args.suite}) — {started:%Y-%m-%d %H:%M} UTC — reference: {args.reference or 'none'}\n")

    smoke(run, args.year, args.round)
    if args.suite == "release":
        sessions = list(RELEASE_SESSIONS)
        if db:
            sessions.append((2026, db.completed_rounds(2026)[-1]))
        for y, r in sessions:
            verify_session(run, db, y, r, args.with_replay)
        for year in sorted({y for y, _ in sessions}):
            verify_standings(run, db, year)
    else:
        verify_session(run, db, args.year, args.round, args.with_replay)
        verify_standings(run, db, args.year)

    out_dir = os.path.join(ROOT, "docs", "verification")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"live_{started:%Y%m%d_%H%M}.json")
    source = {}
    if args.reference and os.path.exists(os.path.join(args.reference, "SOURCE.json")):
        source = json.load(open(os.path.join(args.reference, "SOURCE.json"), encoding="utf-8"))
    report = {"startedAt": started.isoformat(timespec="seconds"), "suite": args.suite,
              "reference": {**source, "attribution": ATTRIBUTION} if db else None,
              "requests": run.requests, "findings": run.findings}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    failed = [r for r in run.requests if r["status"] == "FAIL"]
    diffs = [f for f in run.findings if f["status"] == "DIFF"]
    print(f"\nRequests: {len(run.requests) - len(failed)}/{len(run.requests)} OK. "
          f"Reference checks: {sum(f['status'] == 'MATCH' for f in run.findings)} match, {len(diffs)} differ, "
          f"{sum(f['status'] == 'SKIPPED' for f in run.findings)} skipped. Report: {out}")
    return 1 if failed or diffs else 0


if __name__ == "__main__":
    from services.fastf1_service import prevent_terminal_prompts

    prevent_terminal_prompts()
    sys.exit(main())
