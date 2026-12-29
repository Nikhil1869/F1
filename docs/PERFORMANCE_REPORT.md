# Local performance report · 16 December 2026

## Playback rendering update

The same local browser loaded each prepared race three times with a fresh Chromium page, 1440×925 viewport, normal motion preference, local Next.js production build and packed data over loopback. First-canvas times include the browser test click and scheduling overhead. Draw frequency counts actual canvas draws over 2.5 seconds after seeking to 25% and pressing Play at the default speed. Rendering between samples estimates only the visual marker. The underlying telemetry, timing, order and final classification are unchanged.

| Workload | Before first canvas | After first canvas | Before / after draws per second | After p95 draw interval |
|---|---:|---:|---:|---:|
| 2024 Chinese GP, prepared telemetry | 717 ms median | 636 ms median | 0.4 / 60.0 | 18.0 ms |
| 2014 Australian GP, historical timing | 517 ms median | 518 ms median | 20.0 / 60.4 | 17.9 ms |

The old dashboard-sized canvas resized its backing buffer for each sample. The new canvas rebuilds the circuit backdrop on resize or circuit change, and interpolates car positions in a browser animation frame. Reduced-motion users see the original sample cadence. These draw counts characterize this desktop Chromium run. Display smoothness on other devices, public LCP, field INP, and public CLS need measurements after deployment.

On the latest local dashboard build, one desktop Chromium run measured LCP at 1.09 s and cumulative observed layout shift at 0.0016. A 390px mobile viewport run measured 0.65 s and 0.00045. Opening the dashboard's learning disclosure reached the second animation callback after 24 ms on desktop and 38 ms on mobile. Chromium reported event durations of 96 ms and 88 ms for those clicks. These are individual lab observations on a local machine, not field INP or percentile scores. No pre-change dashboard trace is available for comparison.

In a separate loopback HTTP probe, 12 warm requests per endpoint produced these nearest-rank p95 response latencies, including client transfer and JSON decompression. Replay sessions 145 ms, historical timing replay 80 ms, a packed telemetry chunk 296 ms, dashboard race points 294 ms, and health 31 ms. The first dashboard request in that run took 4.52 s. The standings probe encountered a 429 and has no p95 reported. The earlier cold provider timings below are separate from these warm and prepared tests.

Run `node frontend/e2e/replay-performance.mjs` after installing the private archive and starting a local production build. Set `REPLAY_TEST_URL` to run against a different local port. The reproducible probe places its start mark at click dispatch, so it excludes locator wait time.

## Repeated replay chunks

Windows, Python 3.11.9, Flask test client, gzip, four threads, 16 requests after one disk load. Historical real replay JSON was copied into the ignored cache for repeatability. Each invocation starts a fresh process. The baseline is the supplied candidate before encoding reuse. No provider calls are needed on this path. Command from the repository root with the development environment active:

```powershell
python -m scripts.perf.replay_probe 2024 5
python -m scripts.perf.replay_probe 2024 8 --chunk-size 500
```

| Event / stage | Disk to response ms | Gzip bytes | p50 / p95 / p99 ms | Requests/s | Warm CPU s | Initial / sampled max RSS MiB |
|---|---:|---:|---|---:|---:|---|
| Shanghai 1,500 before | 1278 | 702343 | 2006 / 3235 / 3278 | 1.85 | 11.70 | 192 / 255 |
| Shanghai 1,500 after | 1278 | 702219 | 4.0 / 14.5 / 15.6 | 268.28 | 0.06 | 195 / 236 |
| Monaco 500 before | 696 | 190804 | 515 / 638 / 652 | 7.46 | 2.94 | 192 / 235 |
| Monaco 500 after | 826 | 190805 | 3.2 / 15.2 / 25.7 | 279.59 | 0.08 | 191 / 224 |

All four runs had zero HTTP errors. Disk files were 9,882,992 and 8,084,288 bytes. The optimization avoids repeated JSON serialization and gzip work. Reuse is bounded by 8 MiB and 32 variants and keyed by race, session, sample rate, chunk and size. Locks serialize concurrent fills. Entry replacement invalidates cached variants. The slower Monaco disk path includes validation. Sample timing and other machine activity affect these small samples. RSS is sampled at response completion, not a continuous peak. These throughputs exclude sockets and are unsuitable for capacity planning.

A separate loopback HTTP run used requests and ThreadPoolExecutor with eight clients and 32 calls to /api/replay/telemetry?year=2024&round=16&chunk=0&sample_rate=5 after one priming call. Every response was 200 with X-Replay-Cache hit (32/32). Decoded size was 6,052,438 bytes. Observed nearest-rank p50/p95/p99 were 533/603/627 ms at 14.57 requests/s including gzip decoding. This test used the local Flask development server.

## Cold data and browser behavior

A new 2024 Italian GP replay requested from the running API used 40 HTTP 202 polls and returned 200 at 205.48 s. The job produced 1,825 frames over 53 laps. Client polling is distinct from provider calls. Total upstream requests for the cold job were not instrumented. Sampled process RSS reached about 352 MiB. Windows private committed memory after processing reached 758,960,128 bytes. Measure real Linux container peaks before sizing a host.

The final `node e2e/local-replays.mjs` run used Chromium on the production Next build and real data on disk. Times measure selection through visible lap-one canvas plus two browser animation callbacks. The suite waits for chunks, seeks to the penultimate frame and plays through the last frame. All seven checks saw the expected lap and winner with no reported browser errors.

| Event | Frames | Laps | Classified winner | First view ms |
|---|---:|---:|---|---:|
| 2024 Italy | 1825 | 53 | LEC | 3111 |
| 2024 China | 2455 | 56 | VER | 2331 |
| 2023 Bahrain | 2292 | 57 | VER | 2751 |
| 2022 Bahrain | 2367 | 57 | LEC | 2327 |
| 2024 Bahrain | 2239 | 57 | VER | 2413 |
| 2024 Monaco | 2483 | 78 | LEC | 2211 |
| 2025 Abu Dhabi | 2101 | 58 | VER | 2148 |

No full-duration playback, exhaustive season sweep, public load run, continuous FPS trace or sustained soak is implied. Local regression targets under this workload are warm in-process p95 below 100 ms, loopback p95 below 1 s, zero failed requests and a first local replay view below 5 s. Revisit these provisional targets on authorized staging. The first upstream load must remain asynchronous. No paid cache or task queue was introduced.

## Driver telemetry

Real local GET /api/data/telemetry?year=2024&round=16&session=R&d1=LEC&d2=PIA at preview and full resolutions returned HTTP 200 four times. The first preview after restarting Flask took 25.16 s. A full-resolution request with the session warm took 269 ms. Repeat calls took 31 ms and 51 ms respectively. Distance and delta arrays matched at 572 points for preview and 1,144 for full. First gzip lengths were 13,820 and 24,483 bytes versus 44,103 and 86,022 decoded. These are resolution and cache comparisons. No independent pre-change trace-generation timing was captured.
