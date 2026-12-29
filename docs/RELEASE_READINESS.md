# Release verification · 16 December 2026

**RELEASE HOLD — VERIFIED BLOCKERS REMAIN**

## Public results explorer

The GitHub Pages workflow deployed commit `e22bdefb78a8` at $0. The site provides 274 Grand Prix classifications from the checked-in F1DB snapshot, including points through a selected round and shareable two-driver comparisons. The public JSON matched the locally built artifact. Unauthenticated desktop and mobile Chromium checks verified classification, standings, driver comparison and direct reload. [Live site](https://nikhil1869.github.io/F1/) · [Pages deployment](https://github.com/Nikhil1869/F1/actions/runs/52453413083)

The full telemetry service still requires authenticated Render and Vercel access and cleared redistribution rights for the private replay bundle. The empty Neon Free database migrated to `0002_fantasy` without importing local accounts. The full-app CI rerun surfaced two dependency advisories. The `es-toolkit` lockfile update passed npm audit. Pillow remains a transitive FastF1 dependency with no patched release in the advisory. [JavaScript advisory](https://github.com/advisories/GHSA-mc5p-3gj7-h877) · [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)

## Latest deployment checks

| Area | Evidence |
|---|---|
| Backend | `python -m pytest -q` passed 251 tests. The [live smoke report](verification/live_20261216_1646.json) recorded 14/14 expected statuses including asynchronous acceptance. The run did not supply an independent reference database. |
| UI | Lint and all 56 frontend unit tests passed. `npm run build` generated all 17 static pages. The fixture-based production build ran 53 Playwright tests successfully with three platform skips. No public browser test is implied. |
| Replay integrity | A clean export of the staged code restored the pinned archive. `python -m scripts.release.check_replays --local` checked all 275 races over 13 seasons, all 14 measured segments and 16,500 laps. `node frontend/e2e/check-archive-frames.mjs` verified all 3,163,093 timing samples. Seven races default to full telemetry and 268 use historical timing with estimated positions. |
| Portability | Runtime data is excluded from Git. The private ZIP is 10,046,783 bytes, installed archive 14,458,979 bytes and original disposable cache 65,128,274 bytes. A source-only checkout requires the operator-owned bundle. The build rejects wrong digests, missing files or a partial season. No public distribution rights have been established for the complete archive. |
| Persistence | Empty disposable PostgreSQL 17 passed Alembic upgrade, downgrade, upgrade, schema check, concurrent registration, account isolation, rejected draft replacement and recovery of both a saved event and team across a PostgreSQL restart and a new application process. Database size was 8,402,611 bytes with 139,264 bytes in application tables and indexes. No local user data was exported. |
| Security | Dependency checks, Python static checks, Bandit and staged secret scanning passed. No production credentials are stored in the repository. |

## Resource measurements

`python -m scripts.perf.free_profile` used Flask's test client, one model process, no prewarming and a 10 ms RSS sampler. A local Windows Job Object limited private committed memory to 512 MiB. RSS differs from committed memory and Linux cgroup accounting. Times are individual local observations with filesystem caches, not provider latency percentiles.

| Operation | Peak RSS in MiB | Elapsed |
|---|---:|---:|
| Startup then idle | 190.7 | 13.06 s to import and initialize |
| Readiness with accounts disabled | 192.6 | 319 ms |
| Process health | 192.6 | 2.4 ms |
| First model simulation | 203.3 | 2.15 s |
| Warm model simulation | 203.9 | 1.91 s |
| Historical timing | 202.8 | 14.6 ms |
| First packed replay chunk | 202.8 | 6.1 ms |
| Warm packed replay chunk | 202.8 | 5.2 ms |
| Four concurrent packed replay requests | 202.9 | 22.9 ms total |
| Italian GP reconstruction from existing provider inputs | 334.6 | 85.64 s for 1,825 frames |

The original four-request path peaked at 302.6 MiB. Precompressing standard chunks avoids parsing and serializing a race on every cold replay request. A separate qualifying telemetry comparison peaked at 219.1 MiB. The hosted Linux check is limited to startup, inference and concurrency without private racing data. Live remote acquisition, combined peak load, forced provider cold starts, cloud storage, production cookies, hosted persistence and end-to-end quota behavior remain unverified.

## Public release requirements

Obtain provider access and publication rights, place the cleared immutable bundle in durable free storage, then follow [the ordered deployment and rollback guide](DEPLOYMENT.md). Publish a full-stack link after the public replay and API checks pass. [Hosted CI](https://github.com/Nikhil1869/F1/actions/workflows/ci.yml) must correspond to the exact candidate head.

## Prior engineering work

The evidence below documents the earlier baseline. The latest measurements above supersede its counts, account behavior and deployment plan.

## Executive findings

- Remote HEAD was feature/strategy-radar-async at 40082482eb69a4b43d184190bf4ba167a1dcf86b. It contained both other remote branches. The supplied Downloads folder was a newer unversioned candidate. Its original files were left untouched. The work used a separate clone. [Architecture and changes](ARCHITECTURE.md)
- [Initial audit](INITIAL_AUDIT.md) A01–A05 and A18 have local controls for startup, secrets, persistence, proxy bypass, malformed JSON, concurrent registration and interactive provider login. The obsolete backfill import was retired. [Security](SECURITY.md)
- A06–A10 and A14–A17 have local fixes for replay buffering and finishing order, late starters, missing radar metrics, chart synchronization, session cancellation, source-aware chat, bounded encoded responses, model integrity, budgets and education. See [API contracts](API_REFERENCE.md). A13 was resolved through three compatible package updates. A11 needs exact-SHA hosted workflow evidence. A12 remains blocked on resources and authorization.
- Accounts are optional. PostgreSQL migrations, owner index, year constraint, login, concurrent duplicate registration, save, cross-user denial, process restart and restoration were exercised on local PostgreSQL 17.12. No cloud persistence or redeployment result is implied. Fantasy is a temporary simulation. No persistent fantasy teams were introduced.
- [Performance evidence](PERFORMANCE_REPORT.md) includes the repeated chunk baseline, HTTP test, cold Italian race, seven real browser checks and telemetry resolution comparison. The model reproduced its held-out 2025 scores. Log loss was 0.1915 versus grid baseline 0.2078. Brier was 0.0580 versus 0.0583. No proven general advantage. [Evaluation and limitations](ML_EVALUATION.md)

## Commands and evidence

PowerShell commands below use the virtual environment. [Testing](TESTING.md) gives the complete arguments and setup. Git status, remote HEAD, branch ancestry, tracked files, log and object size were inspected before integration. Source history was preserved.

| Check | Execution and outcome |
|---|---|
| Installation | py -3.11 -m venv .venv, pip install -r requirements-dev.txt with Alembic, psycopg binary and psutil installed and pinned, pip check clean. npm.cmd ci installed 474 packages. Clean isolated npm ci repeated after the audit fix. |
| Backend | python app.py on 127.0.0.1:5000. /health and /ready available. python -m pytest -q produced **237 passed in 49.08 s**. Includes offline racing references, security and regression tests. |
| Database | python -m alembic upgrade head, downgrade base, upgrade head, check reported no pending changes. python -m scripts.check_postgres --marker .local/owner followed by --verify after pg_ctl restart and on the separate restored copy. Both recovered the event and owner. |
| Frontend | npm.cmd run lint clean. npm.cmd test -- --maxWorkers=1 produced **52 passed in 10 files**. npm.cmd run build generated all 17 static pages. npm.cmd run start -- -H 127.0.0.1 -p 3000 served the site. |
| End-to-end | npm.cmd run test:e2e on the optimized fixture build produced **53 passed, 3 skipped**. Skip link and proxy identity are desktop-only. The mobile menu check is mobile-only. E2E_DEV=1 targeted desktop registration, historical podium, home and replay produced **4 passed**. |
| Live checks | python scripts/verify_live.py --suite smoke twice, **14/14 expected statuses each**. [First report](verification/live_20261216_0719.json) and [repeat](verification/live_20261216_0724.json). Included a 202 async response and model availability. No independent live reference dataset supplied. OpenF1 throttling and FastF1 credential warnings occurred. The repeat used cached data and no email prompt. |
| Real browser data | node e2e/local-replays.mjs verified seven starts and finishes with zero browser errors. These were seek tests. No claim of exhaustive playback. Local production screenshots are in the README. |
| Performance | python -m scripts.perf.replay_probe 2024 5 and 2024 8 --chunk-size 500. Warm Shanghai p95 3235 to 14.5 ms, Monaco 638 to 15.2 ms. Eight-client HTTP run 32/32 successful, p95 603 ms. First Italian GP import 205 s. |
| Security and formatting | pyflakes clean. Ruff format --check on six new files passed. Bandit on the API, ML and migration paths returned clean. pip-audit -r requirements-dev.txt reported no known vulnerabilities. npm.cmd audit returned zero after compatible updates. Gitleaks 8.30.1 history and staged scans used redaction. PowerShell scripts and YAML parsed. The scripts were checked via their component commands, without a separate end-to-end installer run. |

### Additional tablet verification

An 820-pixel-wide Chromium check used the real local model and historical data. It verified a constructor total, the five-channel telemetry view and the budget challenge through simulation. The first run found A19 after the original browser fixture had exercised only the model-unavailable state. The new Vitest case failed before the fix with a metadata initialization error. After correction the final build, all 52 component and utility tests, lint and the real-data tablet journey passed. The browser logged no errors and all three documents fit the viewport.

## Source history and handoff

| Commit | Scope |
|---|---|
| 5ed55d1 | Baseline audit |
| 2e672e4 | Supplied candidate, dependencies and fixtures |
| f89a19f | API, security and PostgreSQL |
| 524566c | Replay encoding, analytics, data-grounded help and ML integrity |
| 65c6ed0 | User interface and browser coverage |
| 23f6d9d | CI gates, setup and hosting template |
| 1bf3396 | Unattended provider fallback |
| ee2b6ff | Documentation and live evidence. [Hosted run](https://github.com/Nikhil1869/F1/actions/runs/49743796384) succeeded on all five jobs. |

Use `git rev-parse HEAD` for the exact revision containing this report and `git log --oneline 4008248..HEAD` for all commits including documentation. [Hosted runs](https://github.com/Nikhil1869/F1/actions) must match the exact revision. The final handoff records the SHA and hosted outcome after push. There is no deployed SHA.
