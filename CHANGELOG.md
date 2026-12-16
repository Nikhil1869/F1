# Changelog

## Unreleased · nikhil/f1-production-ready

Integrated the supplied 1.2.0 candidate. Added database migrations, replay response caching, classified finishes, budget mode, historical answers, browser coverage and release gates. See [current evidence](docs/RELEASE_READINESS.md).

## [1.2.0] — 2026-12-02 — production readiness (`release/production-readiness`)

Release candidate for the public read-only demo. Historical notes are preserved in the source release folder.

### Fixed
- Championship standings: ties broken by countback (were alphabetical) and never-classified entries omitted; matches the official F1DB tables for every season 2010–2026 except two FIA constructor adjustments (2018, 2020).
- `python -m ml.train` produced artifacts the API could not load (`__main__` pickles); mixed ISO dates silently dropped 2024–2026 rows from training.
- FastF1 HTTP requests had no timeout; stuck session loads now time out.
- `render.yaml` had no `plan` (Render's default is a paid plan); now `plan: free`.
- Gunicorn recycled its only worker every ~1,000 requests (2.3 s stalls, lost in-memory sessions).
- Accessibility: low-contrast text, heading order, unlabelled select, small touch targets, LCP headline hidden until JavaScript ran, Framer Motion ignored reduced-motion.
- Browser tests depended on a separately built bundle and failed in the documented gate order.

### Added
- Independent verification against F1DB (`verification/`, `scripts/verify_live.py --suite release`, manual `live-data` workflow).
- Podium model trained on real 2014–2026 classifications, with a paired-bootstrap comparison to the grid baseline (not measurably better — stated in the UI).
- `/api/ready`, `/api/version`, `/api/metrics`, `/api/client-errors`; JSON logs; gzip.
- Origin-secret proxy trust (`ORIGIN_SECRET`), accounts off in production, CSP/HSTS, login timing equalised, expiring sessions, model artifact hashes.
- Load, Lighthouse and accessibility test harnesses (`scripts/perf/`, `frontend/e2e/pages.spec.js`).

### Changed
- Provenance status `HISTORICAL_VERIFIED` renamed `HISTORICAL`.
- Non-JSON bodies on state-changing API requests return 415.

## [1.1.0] — 2026-11-27 — `feature/f1-production-makeover`

### Fixed
- Telemetry comparison aligned by lap distance instead of array index; gaps stay empty, no extrapolation, step channels held (P1-17).
- Replay keeps retired cars as "OUT", shows "PIT" from pit-in/out timing, and shows the running order on phones (P1-18, P2-18).
- Seasons, Grands Prix, sessions, drivers and laps now come from the data; telemetry selections are shareable URLs (P2-09).
- Keyboard focus ring restored on select boxes (P2-19). OpenF1 non-list responses ignored (P2-20).

### Added
- Data provenance on every data response (`HISTORICAL_VERIFIED`, `CACHED`, `ESTIMATED`, `SIMULATED`, `UNAVAILABLE`) with a UI badge.
- Shared loading / error / empty / retry / provider-outage components; HTTP status-specific messages; `Retry-After` support.
- Catalog endpoints: `/api/seasons`, `/api/events`, `/api/session/drivers`, `/api/session/laps`.
- ML pipeline: leakage-safe features, chronological split, baselines, Platt calibration, full metrics, versioned artifacts (`python -m ml.dataset`, `python -m ml.train`), `/api/ml/model`, artifact-based `/api/ml/predict`, Model Card page.
- Frontend tests (Vitest, 44) and browser tests (Playwright, 16) against a deterministic fixture API; CI jobs for both.
- Docs: phase-1 baseline, live-data validation (blocked), API reference, ML evaluation, testing, completion tracker.

### Changed
- OpenF1 request budget and retries are configurable (docs no longer publish a numeric limit).
- Fantasy uses the evaluated model with each driver's recent average grid instead of putting everyone on pole.
- Tyre "Bayesian model" replaced by an explicitly labelled heuristic wear estimate.

### Removed
- `/api/ml/predict-advanced` and `/api/ml/simulate-season` (they retrained models on every request); `xgboost` dependency.

## Unreleased — `fix/stabilization-phase0-1`

Stabilisation before any redesign. Issue IDs refer to the earlier release audit.

### Security
- Production refuses to start without a strong `SECRET_KEY`; public defaults rejected; hardened cookies (P0-01).
- Next.js 16.2.4 → 16.4.6 (33 advisories, 5 critical); transitive advisories fixed; `npm audit` clean (P0-03).
- Central JSON error handling: no stack traces or exception text in responses; request IDs (P0-04).
- Input validation for every public parameter; rate limiting (Flask-Limiter); bounded background jobs (P0-04).
- Cache keys sanitised and contained (P2-01). Debug server opt-in only (P2-02).
- AI chat: timeout, length and rate limits, generic errors, safe rendering instead of raw HTML (P1-09).
- Security headers on API and frontend responses; container runs as non-root.

### Fixed
- Outages no longer poison caches: empty results are never stored, entries expire by season, keys versioned (P0-02).
- FastF1 sessions that "load" without results are treated as unavailable, not as zero points (P0-02b, found in the production smoke test).
- Frontend proxy configurable via `BACKEND_URL`; wrong frontend API paths corrected (P1-01).
- Strategy, Radar and async session loading now import and are registered (P1-02).
- Season standings include sprint points (P1-03).
- Replay: cumulative distance fixed (running order, retirements); track no longer mirrored; chunked async loading in the UI (P1-04, P1-07, P1-08).
- Calendar: UTC start times, per-request status and countdown, local/circuit time display (P1-05).
- OpenF1: 2-request schedule, rate-limit throttle, retries with backoff, official `session_result`, cancelled events skipped (P1-06).
- Lap times: nulls instead of zeros, pit/deleted laps excluded, same-compound stints split (P1-11).
- Head to head / radar: aligned per-race maths, pit-lane starts excluded, honest labels (P1-12).
- Live status endpoint no longer claims to be live (P1-13).
- Broken HTML auth routes and `backfill.py` removed; JSON logout/me added (P1-14).
- Fantasy uses the current grid and validates picks (P1-15). Dashboard shows the latest race (P1-16).
- ESLint errors fixed; fonts self-hosted so builds do not depend on Google Fonts.

### Changed
- Gunicorn config file (gthread, 120 s timeout); Flask-SocketIO and eventlet removed (no Socket.IO events existed).
- Requirements pinned; unused dependencies removed; `requirements-dev.txt` added.
- Navigation includes Strategy and Radar; basic accessibility improvements (focus ring, skip link, ARIA, reduced motion).

### Added
- 114 offline pytest tests, including a frontend↔backend API contract test.
- GitHub Actions CI (backend tests; frontend lint, build, audit).
- `scripts/verify_live.py` for opt-in checks against real providers.
- Docs: audit, feature verification matrix, Windows setup guide.
