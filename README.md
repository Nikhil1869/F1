# F1 Data Lab

Explore a Grand Prix from the classification down to a corner. Race timing, telemetry and season data come from different providers, with different clocks and coverage. F1 Data Lab puts them on comparable axes, explains estimates and lets a reader retrace a claim to its source.

**The public results explorer is live.** Explore 274 Grand Prix classifications across 2014–2026, see places gained from the grid, track Grand Prix points through any round, and share a two-driver comparison. [Open the public results explorer](https://nikhil1869.github.io/F1/)

[![Two-driver comparison in the live results explorer](docs/screenshots/public-results.png)](https://nikhil1869.github.io/F1/?year=2024&round=16&view=compare&driver1=LEC&driver2=VER)

The Flask and Next.js telemetry app has a separate deployment status. [Verification and limitations](docs/RELEASE_READINESS.md)

![Dashboard on the local production build](docs/screenshots/dashboard.png)
![Italian GP on the replay canvas](docs/screenshots/replay.png)

## Explore

- Select a constructor on the dashboard to see the top-ten drivers contributing to its total. The historical points panel excludes sprints. Open Season for full standings.
- Compare two laps on synchronized distance charts. Inspect sectors, stints, pit windows, strategy, head-to-head results and radar indices. A missing metric stays blank.
- Follow the calendar, replay a race on Canvas, select a car and seek by lap. Running order between timing samples is estimated. Final classification uses the provider's positions when available.
- [Prepare all 275 Grand Prix replays for 2014–2026](docs/REPLAY_ARCHIVE.md) for local playback. Cached telemetry takes priority. Other races use recorded lap times to estimate locations.
- Try the optional 100-credit fantasy challenge, examine the experimental podium model or ask “Who won 2023 round 1?” without an AI key. Sign in from the replay picker to bookmark an event and save or restore your five-driver fantasy team.

## Run on Windows

Use Python 3.11 with the Windows launcher and Node 24.16.0 with npm. Next.js itself supports earlier versions. The installed jsdom requires Node 22.22.2+, 24.15+ or 26+ within its published ranges. No Docker service is required.

```powershell
git clone --branch nikhil/f1-production-ready https://github.com/Nikhil1869/F1.git F1-production-ready
Set-Location F1-production-ready
.\scripts\setup.ps1
.\scripts\start.ps1
```

Open [the site](http://127.0.0.1:3000) and [API readiness](http://127.0.0.1:5000/ready). Use `./scripts/start.ps1 -ProductionBuild` for a local optimized frontend. Flask still runs in development mode. Stop with Ctrl+C. For separate terminals use `.\.venv\Scripts\python.exe app.py` and `npm.cmd --prefix frontend run dev -- -H 127.0.0.1 -p 3000`.

Defaults use local SQLite and a random development session key. See [.env.example](.env.example) for optional overrides. Keep secrets outside Git. Frontend settings belong in frontend/.env.local or the hosting dashboard. A first race load can take several minutes. The first-party proxy uses the backend URL set at build time.

## Design

```mermaid
flowchart LR
    Browser --> Next[Next.js / React / Recharts / Canvas]
    Next -->|same-origin API| Flask[Flask / Gunicorn]
    Flask --> Jobs[Bounded jobs and caches]
    Jobs --> F1[FastF1 and OpenF1]
    Flask --> ML[scikit-learn / F1DB]
    Flask --> DB[(SQLite locally / PostgreSQL hosted)]
    Flask --> Chat[Optional LLM]
```

[Architecture](docs/ARCHITECTURE.md) · [API](docs/API_REFERENCE.md) · [Audit](docs/INITIAL_AUDIT.md) · [Security](docs/SECURITY.md) · [Performance](docs/PERFORMANCE_REPORT.md) · [Model evaluation](docs/ML_EVALUATION.md)

## Deployment status

The local archive contains **275 Grands Prix** across 2014–2026. Seven use full telemetry and 268 default to historical timing with estimated car positions. The archive requires separate preparation or an integrity-checked bundle. It is excluded from Git pending public distribution clearance. [Deployment instructions and free-tier limits](docs/DEPLOYMENT.md) cover signed-in provider setup, wake-up delays, quotas, recovery and release checks.

The local release run passed 251 backend checks and 53 desktop/mobile browser tests with three skips. A clean source snapshot with the private bundle passed all 275 replay API checks. These are local results. [Candidate CI](https://github.com/Nikhil1869/F1/actions/workflows/ci.yml?query=branch%3Anikhil%2Ff1-production-ready) checks the pushed revision separately.

## Verify and operate

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend test -- --maxWorkers=1
npm.cmd --prefix frontend run build
```

[Browser and integration testing](docs/TESTING.md) · [Deployment and rollback](docs/DEPLOYMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Contributing](CONTRIBUTING.md)

## Sources and rights

Unofficial fan project with no affiliation to Formula 1, FIA or any team. [FastF1](https://docs.fastf1.dev/) and [OpenF1](https://openf1.org/) supply historical timing and telemetry subject to their terms. Coverage and availability vary. The Shanghai illustration and local screenshots come from the supplied project and its running interface. Fonts are self-hosted through Fontsource. [F1DB](https://github.com/f1db/f1db) classification extracts are transformed into model and verification inputs under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [source metadata](data/ml/SOURCE.json) and [verification data](tests/data/f1db/SOURCE.json). The project's [MIT license](LICENSE) covers the code. Data, trademarks, fonts and imagery retain their respective rights.
