"""
Public deployment acceptance checks over HTTP (run after an approved deployment).

    python scripts/release/acceptance.py --site https://<app>.vercel.app --api https://<api>.onrender.com

Gentle by design: about 40 requests in total, mostly cached historical data,
and one deliberate burst against the sign-in rate limit (accounts are off,
so it never touches a database or a data provider). Writes
docs/release/acceptance_<timestamp>.json. Browser journeys on the public
site: `E2E_BASE_URL=https://<app>.vercel.app npm run test:public` in frontend/.
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LEAK_MARKERS = ("Traceback", 'File "/', "werkzeug", "sqlalchemy", "SECRET_KEY", "ORIGIN_SECRET")


def fetch(url, method="GET", body=None, headers=None, timeout=90):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URLs given by the operator
            raw, status, hdrs = resp.read(), resp.status, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw, status, hdrs = exc.read(), exc.code, dict(exc.headers)
    elapsed = time.monotonic() - started
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    return status, payload, raw.decode("utf-8", "replace"), hdrs, elapsed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--site", required=True, help="public frontend URL")
    parser.add_argument("--api", help="public API URL (Render); optional")
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--round", type=int, default=1)
    args = parser.parse_args()
    site = args.site.rstrip("/")
    results = []

    def record(scenario, ok, detail, seconds=None):
        results.append({"scenario": scenario, "result": "PASS" if ok else "FAIL", "detail": detail,
                        "seconds": None if seconds is None else round(seconds, 2)})
        print(f"{'PASS' if ok else 'FAIL'}  {scenario}: {detail}")

    status, body, _, _, t = fetch(f"{site}/api/health")
    record("17 first response (may include a cold start)", status == 200, f"HTTP {status}", t)

    status, html, raw, hdrs, t = fetch(f"{site}/")
    record("1 homepage", status == 200 and "F1" in raw, f"HTTP {status}", t)
    csp = hdrs.get("Content-Security-Policy", "")
    record("15 security headers (site)", "frame-ancestors 'none'" in csp and hdrs.get("X-Content-Type-Options") == "nosniff",
           "CSP + nosniff present" if csp else "missing CSP")

    status, version, _, _, _ = fetch(f"{site}/api/version")
    record("deployment version", status == 200, json.dumps(version))
    record("14a proxy trust (site -> API carries ORIGIN_SECRET)", bool(version and version.get("viaTrustedProxy")),
           f"viaTrustedProxy={version and version.get('viaTrustedProxy')}")

    status, st, _, _, t = fetch(f"{site}/api/season/standings?year={args.year}", timeout=300)
    ok = status == 200 and bool(st and st.get("driverStandings"))
    record("3/4 standings", ok, f"HTTP {status}, leader={st and st.get('leader')}, complete={st and st.get('complete')}", t)

    status, ov, _, _, t = fetch(f"{site}/api/race/overview?year={args.year}&round={args.round}", timeout=300)
    record("2 completed race", status == 200 and bool(ov and ov.get("drivers")), f"HTTP {status}, winner={ov and ov.get('winner')}", t)

    top = [d["driver"] for d in (ov or {}).get("drivers", [])[:2]] or ["VER", "LEC"]
    tel_url = f"{site}/api/data/telemetry?year={args.year}&round={args.round}&session=Q&d1={top[0]}&d2={top[-1]}"
    status, tel, _, hdrs, t = fetch(tel_url, timeout=300)
    record("5 telemetry comparison", status == 200 and bool(tel and tel.get("distance")),
           f"HTTP {status}, {len((tel or {}).get('distance') or [])} points, encoding={hdrs.get('Content-Encoding')}", t)

    status, sess, _, _, t = fetch(f"{site}/api/replay/sessions?year={args.year}")
    record("8 replay race list", status == 200 and bool(sess and sess.get("events")), f"HTTP {status}", t)

    status, ready, _, _, _ = fetch(f"{site}/api/ready")
    record("ready", status == 200, json.dumps((ready or {}).get("checks", {}).get("model")))

    status, model, _, _, _ = fetch(f"{site}/api/ml/model")
    honest = status == 503 or bool(model and model.get("summary", {}).get("verdict"))
    record("16 ML availability is honest", honest, (model or {}).get("summary", {}).get("verdict", f"HTTP {status}"))

    status, body, raw, _, _ = fetch(f"{site}/api/definitely-not-a-route")
    record("15 no internals in errors", status == 404 and not any(m in raw for m in LEAK_MARKERS), f"HTTP {status}")
    status, body, raw, _, _ = fetch(f"{site}/api/season/standings?year=1900")
    record("12 invalid input explained", status == 400 and body and "error" in body and not any(m in raw for m in LEAK_MARKERS),
           (body or {}).get("error", f"HTTP {status}"))

    statuses = [fetch(f"{site}/api/auth/login", "POST", {"username": "acceptance", "password": "x" * 12})[0]
                for _ in range(12)]
    record("14 rate limiting", 429 in statuses, f"statuses={statuses}")

    if args.api:
        api = args.api.rstrip("/")
        status, direct, _, _, _ = fetch(f"{api}/api/version")
        record("14b direct API call is not trusted", status in (200, 403) and not (direct or {}).get("viaTrustedProxy"),
               f"HTTP {status}, viaTrustedProxy={(direct or {}).get('viaTrustedProxy')}")
        status, _, _, _, _ = fetch(f"{api}/api/metrics")
        record("15 metrics need a token", status == 404, f"HTTP {status}")

    out = os.path.join(ROOT, "docs", "release", f"acceptance_{datetime.now():%Y%m%d_%H%M}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    report = {"ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), "site": site, "api": args.api,
              "version": version, "results": results}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    failed = [r for r in results if r["result"] == "FAIL"]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
