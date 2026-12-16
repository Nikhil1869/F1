# API reference

Base path: `/api` (the browser reaches it through the Next.js rewrite; see `next.config.mjs`). All responses are JSON (gzip-compressed above 1 KB when the client accepts it). Generated from the Flask URL map on 2026-11-27; operational endpoints added 2026-12-02 (v1.2.0).

## Conventions

**Errors** — `{"error": "message", "requestId": "…"}` plus, for provider failures, `"provenance": {"status": "UNAVAILABLE", …}`.

| Status | Meaning |
|---|---|
| 400 | Invalid parameter (`field` names it) |
| 401 | Sign-in required (saved replays only) |
| 404 | Valid request, no such data (e.g. lap not driven) |
| 409 | Session not loaded yet / predictions before qualifying |
| 413 | Request body over 64 KB |
| 415 | A state-changing request with a body that is not `application/json` |
| 429 | Rate limited — `Retry-After` header |
| 500 | Unexpected error (details only in server logs) |
| 503 | Provider or model unavailable — nothing was cached; also accounts turned off (`accountsEnabled: false`) |

**Provenance** — data responses include `provenance` (`status`, `label`, `description`, `provider`, `retrievedAt`, `eventTime`, `cacheAgeSeconds`, `originalStatus`, `notes`). Statuses: `HISTORICAL`, `CACHED`, `ESTIMATED`, `SIMULATED`, `UNAVAILABLE` (`LIVE_PROVIDER` reserved). See [live verification](RELEASE_READINESS.md).

**Common parameters** — `year` 2018…current year · `round` 1–30 · `session` one of `R Q S SQ SS FP1 FP2 FP3` · driver codes are three capital letters.

**Rate limits (per client IP, per process)** — default 120/min; "expensive" endpoints 10/min; chat 10/min; auth 10/min; replay telemetry 60/min. Configurable with `RATELIMIT_*`.

**Caching** — Memory LRU + JSON files. Current season 15 min, previous season 7 days, older seasons indefinitely. Empty/partial results are never stored. Keys are versioned (`v2_…`).

Authentication: none, except where noted.

---

## Health and catalog

| Method | Path | Parameters | Response | Cache |
|---|---|---|---|---|
| GET | `/health` | — | Liveness: `{status, version, commit, time, uptimeSeconds}`; never calls a provider | none |
| GET | `/ready` | — | Readiness: 200 `ready` / 503 `not_ready`; `checks` = `cacheDisk`, `database` (only if accounts on), `jobQueue` (critical) and `model`, `providers` (informational, never called) | none |
| GET | `/version` | — | `{version, commit, environment, accountsEnabled, viaTrustedProxy}` (`viaTrustedProxy` is true when the request came through the website with `ORIGIN_SECRET`) | none |
| GET | `/metrics` | `Authorization: Bearer <METRICS_TOKEN>` if configured (404 otherwise) | In-process counters: route count/5xx/p50/p95, status mix, provider calls/failures/latency, cache hit rates, job durations, client errors, RSS | none |
| POST | `/client-errors` | `{page, message, stack?, digest?}` (truncated) | 204; logged as `frontend_exception`, never stored. 20/min | none |
| GET | `/seasons` | — | `{seasons: [2026, …, 2018], note}` | none |
| GET | `/events` | `year` | `{year, events: [{round, name, country, location, format, completed, sessions: [{id, name, startUtc, status, hasTelemetry}]}], provenance}` | memory 1 h |
| GET | `/session/drivers` | `year, round, session` | `{drivers: [{driver, name, team, teamColor, position}], provenance}` | FastF1 session LRU |
| GET | `/session/laps` ⚡ | `year, round, session, driver` | `{fastestLap, laps: [{lap, lapTime, compound, pitIn, pitOut, deleted, accurate, fastest}], provenance}`; 404 if the driver has no laps | FastF1 session LRU |

Session `status` is `completed` 3 h after a race start / 1.5 h after other sessions, from the published schedule (not live timing).

## Dashboard, standings, calendar

| Method | Path | Parameters | Response notes |
|---|---|---|---|
| GET | `/data/team-points` | optional `year, round` (default: latest completed GP) | `{teams, drivers, race, year, round, pointsMethod, dataSource, generatedAt, provenance}` — FastF1 official points first; OpenF1 position-based points are `ESTIMATED`. |
| GET | `/season/standings` ⚡ | `year` | `{driverStandings, teamStandings, driverProgression, teamProgression, rounds, racesLoaded, racesCompleted, sprintsIncluded, missingSessions, complete, provenance}`. Persisted to disk only when `complete`. |
| GET | `/calendar/season` | `year` | `{races: [{round, name, raceStartUtc, gmtOffset, status, podium, winner, resultsPending}], nextRace: {…, countdownSeconds}, resultsPending, generatedAt, sources, provenance}`. `Cache-Control: no-store`; podium lookups share a 15 s budget. |

## Telemetry

**GET `/data/telemetry`** ⚡

| Parameter | Default | Notes |
|---|---|---|
| `year`, `round` | 2024, 1 | |
| `session` | `Q` | non-qualifying sessions need a full load (slower) |
| `d1`, `d2` | VER, LEC | may be the same driver if laps differ |
| `lap1`, `lap2` | `fastest` | or a lap number 1–100 |
| `resolution` | `preview` | `preview` = 10 m grid, `full` = 5 m grid |

Response:

```json
{
  "session": "2024 Bahrain Grand Prix (Q)",
  "reference": "VER", "compare": "LEC",
  "laps": {"VER": {"lap": 14, "lapTime": 89.179, "lapTimeFormatted": "1:29.179", "compound": "SOFT", "measuredLength": 5398.2}},
  "distance": [0, 10, 20],
  "drivers": {"VER": {"speed": [281.0, 283.5, null], "throttle": [], "brake": [], "gear": [], "rpm": [], "drs": [], "time": []}},
  "delta": [0, 0.004, null],
  "alignment": {"method": "distance", "gridStepMeters": 10, "explanation": "…", "diagnostics": {}, "limitations": []},
  "units": {"distance": "m", "speed": "km/h", "throttle": "%", "brake": "on/off (1/0)", "time": "s", "delta": "s"},
  "provenance": {"status": "HISTORICAL"}
}
```

(Values above illustrate the shape only.) `null` means no measured data at that distance (gap or partial lap) — never zero. Payload on a fixture lap of 5 km: 37.6 KB (`preview`, 501 points), 73.1 KB (`full`, 1001 points).

## Lap times, head to head, radar, strategy

| Method | Path | Parameters | Notes |
|---|---|---|---|
| GET | `/laptimes/sessions` | `year` | completed races |
| GET | `/laptimes/analysis` ⚡ | `year, round` | laps, stints, fastest laps, compound stats, `lapFilter` rules, `deletedLapsExcluded` |
| GET | `/h2h/drivers` | `year` | entry list |
| GET | `/h2h/compare` ⚡ | `year, d1, d2` | stats, radar, race-by-race, `headToHead`, `teammates`, `metricNotes`, `seasonComplete`. Grand Prix results only. |
| GET | `/radar` ⚡ | `year, driver` | five nullable 0–100 indices with `axisNotes`, using available observations for each grid mean; `ESTIMATED` |
| POST/GET | `/session/load` ⚡ | `year, round, session, full` | 202 `{job_id, status}`; 503 when the job queue is full |
| GET | `/session/status/<job_id>` | — | `{status: pending\|running\|ready\|error, progress, error}`; 404 unknown job |
| GET | `/strategy` | `year, round, session` | stints per driver; 409 until loaded via `/session/load` |

## Race and replay

| Method | Path | Notes |
|---|---|---|
| GET | `/race/overview` | results summary for a race |
| GET | `/race/comparison` ⚡ | fastest-lap traces for 2–3 drivers (`drivers=VER,LEC`) with distance-interpolated delta |
| GET | `/race/analysis` ⚡ | median sector and lap times |
| GET | `/race/live/status` | always `live: false` |
| GET | `/race/live/snapshot` | demo leaderboard, `SIMULATED` |
| GET | `/replay/sessions` | completed races for a season |
| GET | `/replay/basic` | event + entry list |
| GET | `/replay/telemetry` | `year, round, session, sample_rate ∈ {2,5,10}, chunk, chunk_size 500–2000, retry`. 202 while preparing (`retryAfterMs`), 503 if another replay is being built, 200 chunks. Frame driver fields: `x, y, dist` (cumulative m), `lap, speed, gear, drs, throttle, brake, compound, tyreLife, tyreWearEstimate, inPit, retired`. Chunk 0 adds `track, drivers, dataNotes, provenance (ESTIMATED)`. Cached as JSON, schema v4. |

## Machine learning (inference only)

| Method | Path | Notes |
|---|---|---|
| GET | `/ml/model` | model card incl. `comparisonToGridBaseline` (paired bootstrap) and `summary.verdict` (plain language); 503 `{modelAvailable: false}` without an artifact |
| GET | `/ml/upcoming_races` | `{season, races, rounds}` |
| GET | `/ml/predict` ⚡ | `year, round`. Predictions sorted by probability with per-driver features, `modelVersion`, `predictedAt`, `gridSource`, `inTrainingData`, `evaluation`, `assumptions`, `limitations`; actual positions for completed races. 409 before qualifying; 503 without a model. `ESTIMATED`. |
| GET | `/fantasy/drivers` | latest grid with `assumedGrid`, credit cost, budget and rules; 503 without a model |
| POST | `/fantasy/simulate` ⚡ | body `{drivers: [5 unique codes], budgetMode?: boolean}`. Optional cap of 100, rejected on overspend; deterministic simulated race; `SIMULATED` |

## AI chat

| Method | Path | Notes |
|---|---|---|
| POST | `/chat` | body `{message ≤ 500 chars, context?}`. `{reply, aiAvailable, source, verified, disclaimer}`. 502 provider error, 504 timeout. Key is server-side only. Supported podium questions use local F1DB records and return verified=true. Guide and LLM responses remain unverified. |

## Accounts (optional)

| Method | Path | Auth |
|---|---|---|
| POST | `/auth/register`, `/auth/login` | — (username 3–40 chars, password 8–128). Off in production by default: 503 `{accountsEnabled: false}` |
| POST | `/auth/logout` · GET `/auth/me` | — (`me` returns `accountsEnabled`) |
| GET | `/replays/list` · POST `/replays/save` · DELETE `/replays/delete/<id>` | session cookie |

⚡ = counted against the "expensive" rate limit.

## Additional contracts

- Root probes /health and /ready are aliases of the API probes. Readiness checks table access when accounts are active. Liveness does no database or provider work.
- The team points response may include gpLeaders with through and points. It is a separately dated F1DB total for Grands Prix only. Missing schedule data returns 503.
- JSON mutations require objects. Login and registration use username and password strings. Save accepts an integer year (1950–2100), eventName up to 120 characters and an optional label up to 200. Lists return the newest 200. Another owner's replay id returns 404. Authentication and saved data are private and uncached.
- Compressed replay chunks include X-Replay-Cache (hit or miss). The UI switches to the recorded classification only on the last frame after downloading every chunk. Positions elsewhere are estimates.
