# Testing

Use the repository root in PowerShell. Python 3.11.9 and Node 24.16.0 were used. Install with scripts/setup.ps1. The normal suite uses temporary databases, blocks real racing-provider requests and uses deterministic data. See [release evidence](RELEASE_READINESS.md) for results.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
& $python -m pip check
& $python -m pytest -q
& $python -m pyflakes app.py config.py extensions.py models.py routes services ml verification scripts migrations
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend test -- --maxWorkers=1
npm.cmd --prefix frontend run build
Push-Location frontend
npx.cmd playwright install chromium
Pop-Location
$env:E2E_PYTHON=$python
npm.cmd --prefix frontend run test:e2e
$env:E2E_DEV='1'
npm.cmd --prefix frontend run test:e2e -- --project=desktop --grep "register,|historical podium|race replay:|home page"
Remove-Item Env:E2E_DEV
```

Playwright starts a fixture API on 5055 and a separate Next build on 3100. Run one suite at a time. The fixture server intentionally has no model or LLM. The browser checks include proxy identity, auth and replay ownership journeys, comparison, outage recovery, keyboard support and automated accessibility checks. The tablet project also runs the page and layout checks at 820 × 1180. A synthetic fixture is never evidence of historical race accuracy. Use the actual local build on 3000 for real-data checks.

## Database integration

Set DATABASE_URL privately for a **fresh disposable** PostgreSQL instance. The downgrade refuses to drop nonempty account tables. Never run this exercise against a shared service.

```powershell
$env:F1LAB_TEST_DATABASE='yes'
& $python -m alembic upgrade head
& $python -m alembic downgrade base
& $python -m alembic upgrade head
& $python -m alembic check
& $python -m scripts.check_postgres --marker owner.txt
& $python -m scripts.check_postgres --marker owner.txt --verify
```

Repeat the verify command after database restart and with a restored copy. The marker is the generated synthetic username. Remove the marker and test database after use. CI runs PostgreSQL on a disposable loopback-only runner. See [recovery](DEPLOYMENT.md).

## Quality and dependency gates

```powershell
py -3.11 -m venv .venv-tools
.\.venv-tools\Scripts\python.exe -m pip install bandit==1.9.4 pip-audit==2.10.1 ruff==0.17.7
.\.venv-tools\Scripts\bandit.exe -q -r app.py config.py models.py routes services ml migrations
.\.venv-tools\Scripts\pip-audit.exe -r requirements-dev.txt
.\.venv-tools\Scripts\ruff.exe format --check migrations scripts/check_postgres.py scripts/perf/replay_probe.py tests/test_release.py tests/test_candidate.py
npm.cmd audit --prefix frontend
gitleaks git --redact --log-opts=--all .
gitleaks git --staged --redact
git diff --cached --check
```

Ruff formatting is scoped to the new migration, probe and regression files. Pyflakes and ESLint cover the wider application. CI uses Linux, Windows, PostgreSQL, frontend and production browser jobs. Require all jobs in repository settings before merging.

## Opt-in provider work

- `python scripts/verify_live.py --suite smoke` calls real racing services. The manual live workflow uses F1DB as a reference. It is separate from normal CI.
- With the seven races in [Performance](PERFORMANCE_REPORT.md) already cached, start both local services and run `node e2e/local-replays.mjs` from frontend. It checks start, seek, last-frame playback, winner and console, then writes local screenshots. Run only against local services.
- Train separately with `python -m ml.train --out .local/models`. See [ML evaluation](ML_EVALUATION.md).
