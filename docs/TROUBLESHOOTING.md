# Troubleshooting

| Symptom | Checks and action |
|---|---|
| Missing packages or engine mismatch | Use py -3.11 and Node 24.16.0. Rerun scripts/setup.ps1 with the lockfile. Use npm.cmd in PowerShell. |
| Frontend cannot reach Flask | Check /health and /ready on port 5000. Test /api/health on 3000. Check BACKEND_URL at build time, rebuild and restart Next. Stop only known project listeners. |
| HTTP 403 through the proxy | Check the two ORIGIN_SECRET settings, the build environment and trusted hop count. Never expose the secret to browser code. |
| Readiness 503 | Check cache directory permissions, pending jobs, database connectivity and whether Alembic reached head. Providers do not participate in the health request. |
| Replay 202 for several minutes | Check progress, job queue and provider logs. Resume polling at the advertised interval. Cold imports are slow. Avoid opening several uncached events. |
| Replay 502, 503 or missing data | A failed job may be retried using the picker. Respect Retry-After. Historical channels, timing or provider access may be unavailable. Only remove a specific corrupt disposable cache after stopping its writer. Never clear the account database. |
| 429 | Pause and review client identity, per-process quotas and upstream throttling. Do not turn off protection. |
| Login state lost | A randomly generated development key changes on startup. Use a private stable key. Production needs HTTPS, PostgreSQL and migrations. |
| Prediction unavailable | Verify the artifact and metadata against the trusted release hash, feature schema and dependencies. Restore the approved version or retrain offline. |
| No AI key | Use historical podium and glossary questions. Provider errors and unverified text are shown separately. |
| Browser tests fail to start | Install Playwright Chromium. Free 3100 and 5055, point E2E_PYTHON at the venv and remove E2E_BASE_URL for local tests. Inspect test-results traces. |

For incidents include the request ID, UTC time, path, sanitized error category and commit. See [rollback](DEPLOYMENT.md).
