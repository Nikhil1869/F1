# Full F1 Data Lab verification

This review covers the original Next.js dashboard, Flask analytics service and private replay archive on `nikhil/f1-production-ready`. The six-phase brief pasted in the conversation was used as the task brief. A separate file named `F1-Data-Lab-Prompt.md` was not found among the accessible attachments or in the repository.

## Implementation review

- The original dashboard, fourteen navigation views and data-source disclosures remain in the application. The main dashboard retries failed data without refreshing the page. Calendar now lets a newer selection cancel a slow request. Standings, Head-to-Head, Strategy and Radar forward cancellation to their HTTP calls. Strategy clears an old stint when the race changes and offers retries for both session preparation and strategy data. Radar waits for the current roster before requesting driver metrics, with a fallback roster when the live roster is unavailable.
- Strategy, Radar, asynchronous session preparation and job polling already existed in the release branch. The frontend-route contract tests verify URL patterns against Flask's actual route table. Data loading remains bounded by the existing provider cache, per-session locks, background queues, server-side input validation and rate limits.
- The Replay page progressively receives chunks, displays a buffering state and resumes once the next segment arrives. It caches the circuit backdrop, redraws moving markers on browser animation frames and retains source-sample classification, tyre, pit and retirement states. Reduced motion preserves sample-by-sample display. Lap-only car positions remain estimates. [Replay fidelity and local archive](REPLAY_ARCHIVE.md)
- Model fitting still runs offline. HTTP prediction and fantasy requests use the stored model. The model card discloses data cutoffs, baselines and evaluation. The historical engineer flow works without an external model key. [Model evaluation](ML_EVALUATION.md)
- The app still uses first-party API requests and cookies through the Next.js proxy. Alembic connects directly to a Neon endpoint even when application traffic uses the pooled hostname. Certificate and host verification stay enabled. The PostgreSQL account, bookmark and draft tables are versioned. [Neon connection pooling](https://neon.com/docs/connect/connection-pooling)
- The cold-start notice tracks overlapping slow requests. A quick response can no longer clear the notice for an unrelated slow request. The GitHub CI suite checks API contracts, Python and JS tests, PostgreSQL, the constrained Gunicorn service, audits and the browser build. A separate release workflow waits for a successful CI run on the exact candidate SHA, validates the configured free plans and checks the actual public UI and both replay modes before recording deployment success.

## Interface decisions

| Option researched | Decision |
|---|---|
| shadcn/ui | Its copy-in component approach is useful for complex form controls. Keep the existing shared primitives during this release so keyboard behavior and styling stay consistent across the app. [shadcn/ui](https://ui.shadcn.com/docs) |
| Radix Colors | Use its scale guidance to distinguish surfaces, borders and foregrounds. Keep the application's racing red and cyan accents with its tested contrast tokens. [Understanding the scale](https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale) |
| Lucide React | An appropriate SVG icon library when a screen needs more than text labels. The current scope uses existing controls and avoids a new dependency. [React guide](https://lucide.dev/guide/react/getting-started) |
| Recharts | Keep the existing responsive charts, synchronized tooltips and Canvas for race replay. Verify both chart mounting and the accessible summaries in the browser. [Recharts](https://recharts.github.io/) |
| F1 Pitwall projects | Real-time race boards show the value of grouping timing, position and provenance. Use the project as a product reference while retaining the original dashboard implementation and assets. [PitWall](https://github.com/bjain102/PitWall) |
| Geist | It is a viable technical UI font. The existing self-hosted Outfit and Titillium Web fonts already provide the dashboard hierarchy and avoid an extra font download or layout change. [Geist](https://vercel.com/font) |

## Test coverage by feature

| Feature | Coverage |
|---|---|
| Dashboard | Real points endpoint and fixture page, navigation, accessibility and retry behavior |
| Race Replay | All archive seasons through the race picker, prepared telemetry and historical timing, seek and classification, mobile resize, delayed second chunk, pause and stop at the finish |
| Telemetry | Season, round, session, drivers and laps, synchronized distance and delta, restored comparison after refreshing a shared URL, real trace API smoke |
| Lap Times | Race selection, async lap preparation, line chart and driver selection |
| Head-to-Head | Season roster, two driver selectors and historical comparison |
| Tyre Strategy | Background session load, validation, pit windows and stint API tests, and browser layout |
| Driver Radar | Roster-dependent driver selection, unavailable metrics and documented estimation, and browser layout |
| Season Standings | Provider outage and retry, qualifying input, points and sprint coverage |
| Calendar | UTC and circuit-time formatting tests, loading and switching seasons while a request is pending |
| Baseline ML Predictions | Offline evaluation pipeline, model loading, model unavailable state and predictive endpoint |
| Advanced ML / model card | Model metadata, fallback when the model artifact is absent and browser layout |
| Fantasy F1 | Team selection, budget, simulation and PostgreSQL persistence checks for drafts |
| AI Race Engineer | Historical answer in the browser without an AI key, provider-free behavior and chat API tests |
| Authentication | Registration, sign-in and sign-out, saved replays, cookie and scope checks, database migrations and restart drills |

The browser suite uses fixtures for deterministic interactions and availability checks. The separate live API and replay probes use historical data with available caches. A temporary historical provider outage can still affect a first load. Tests cover the main flows and responsive views. They do not enumerate every combination of driver, year, round and control across all screens.

## Release evidence

- 255 Python tests and 58 frontend unit tests passed. The production builds generated 17 routes. The [live smoke run](verification/live_20261229_0601.json) matched the expected status for 14 requests, including a 202 session load. Fixture tests and live smoke are separate. The live run checked responses and feature connectivity and used the local data cache.
- The production-build Playwright suite passed 70 checks and skipped three platform-specific checks. It covered 15 routes including a missing URL on desktop, tablet and mobile. The calendar contrast check passed after removing the text fades. The fixture suite also verified selection changes, missing model behavior and recovery from a provider outage.
- Fresh migrations, schema check, concurrent registration, login, ownership and persistence passed on disposable PostgreSQL 17. The same synthetic owner, saved replay and fantasy team were recovered after the database was restarted.
- The JavaScript dependency audit reported zero known vulnerabilities. The Python audit reports [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) in the transitive Pillow 13.0.0 dependency. The API blocks imports of the unused ImageMath module and its native extension before the routes load. Tests check that both imports fail and ordinary Pillow image operations still work. CI reports this single runtime-mitigated finding and fails on other findings. Git history secret scanning passed.
- All 275 archive replays passed by browser, including seven with full telemetry. The checker seeks during playback and confirms classification. A separate Chinese Grand Prix run delayed the second segment, then verified automatic resume, the winner, and the mobile canvas.

- [Performance observations and comparison](PERFORMANCE_REPORT.md)
- [Local dashboard](screenshots/dashboard.png), [updated telemetry replay](screenshots/replay-playback.png), and [mobile replay](screenshots/replay-mobile.png)
- [Testing commands](TESTING.md) and [record of the previous release checks](RELEASE_READINESS.md)
- [Deployment configuration, zero-cost limits and rollback](DEPLOYMENT.md)

The Render dashboard is signed in. The full application’s Free web service form was prepared from the candidate branch in Singapore, the same region as the existing Neon Free database. Creation of the service still needs approved replay data and Vercel access for the frontend. Production LCP, field INP and CLS and provider cold-start times require a staging or public deployment.
