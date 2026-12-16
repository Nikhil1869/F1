# Architecture

## From the remote baseline

The original Flask entry point initialized SocketIO, a fixed SQLite database and prewarming at startup. Browser calls had moved to Next.js and some paths had no handlers. The source candidate supplied in Downloads already contained a factory, fixtures, a model pipeline, asynchronous loads and most of the current interface. The branch imports that work, removes the obsolete SeasonResult backfill and builds on it. See [initial audit](INITIAL_AUDIT.md).

## Request path

Next.js App Router owns the pages. The browser uses relative /api URLs. Server proxy middleware replaces the origin header when configured. A rewrite forwards to Flask. The API validates the trusted hop count, bounds request bodies and applies per-client limits. The application factory registers blueprints, errors, health, readiness, metrics and structured logs. Production uses one threaded Gunicorn process because jobs, limits and memory caches are local to it. No SocketIO transport is needed.

- The calendar and catalog use schedule timestamps. Data and season routes load classifications when possible. Full sessions are reserved for lap and telemetry work. OpenF1 support depends on the session and available data. Provenance includes provider and status. The team summary also shows the last available F1DB round to avoid implying live coverage.
- FastF1 sessions can contain very large pandas objects. The service bounds workers and pending jobs, deduplicates loads and gives clients a status route. A saturated queue can fail readiness. The disk cache is disposable. Per-process limits do not coordinate separate replicas.
- Replay builds per-driver time series, resamples onto a shared clock and stores atomic JSON. The API returns 202 during preparation. Chunk zero includes track metadata. Later chunks contain frames. The two-entry parsed cache and 8 MiB compressed cache serve different purposes. The browser aborts obsolete requests and keeps earlier frames after interruption. See [measurements](PERFORMANCE_REPORT.md).
- SQLAlchemy keeps users and saved events, never race telemetry. An event bookmark stores a year, name and label. Owner-scoped queries enforce isolation. Alembic owns the production schema. Local SQLite can bootstrap automatically. Fantasy selections are temporary and stay out of the account database.
- The model registry validates serialized bytes before loading. Training is an explicit offline process. The race engineer answers supported glossary and historical podium queries locally, then optionally uses an external provider for general explanations.

## Limits

One process is an explicit scaling constraint. Restarting loses pending computation, local rate counters and warm memory. Reissue missing jobs. Before adding workers, move coordination and quotas to shared infrastructure and remeasure on the target host. Route-level tests and operational checks are documented in [Testing](TESTING.md).
