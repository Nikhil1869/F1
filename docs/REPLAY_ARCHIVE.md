# Grand Prix replay archive

The local archive covers 275 completed Grands Prix from 2014 through 2026. It excludes sprint races, practice, qualifying and cancelled events. It needs no external service during lap playback.

The public service ships a [separate noncommercial package](../data/replay/README.md) with Jolpica lap durations and classifications for the same 275 Grands Prix. Install it into the configured replay directory with `python -m scripts.prepare_public_replays --install`. Public full-telemetry requests use the background provider queue and may take minutes on a cold cache.

## Watch a race

Open [Race Replay](http://127.0.0.1:3000/replay) with the local app running, choose a season, then select a round. The picker identifies the source for each race.

- **Full telemetry replay** opens a locally cached FastF1 replay. The player interpolates positions between samples. Telemetry can include speed, gear and pedal readings.
- **Historical timing replay** starts paused at 10×. Press Play, select a speed or drag the timeline. Each marker moves at uniform progress between recorded crossings on a reference map. Cars can overlap, especially at the start. Locations, apparent passes and running order are estimates. The leaderboard shows the last completed lap time. The final classification uses recorded results.
- **Request full telemetry** tries the provider for seasons from 2018 onward. Provider availability varies. If the request fails, choose **Play with recorded lap times**. Selecting a different season resets the request.

While the page has focus outside a control, Space toggles playback, Left and Right seek five seconds, Page Up and Page Down move between laps, and R restarts. Keys 1–4 select the displayed playback speeds.

A long timed lap can include interruptions. The player cannot reconstruct stoppages, exact pit locations or individual incidents from lap times. Markers disappear outside available timing intervals. Reference layouts can differ from the layout in use during the race. The 2020 Sakhir GP uses the outer circuit. The 2014 Chinese GP stops at the classified lap, and the 2021 Belgian GP has one classified lap.

## Prepare another local copy

From the repository root with the backend environment installed, run the following once with internet access.

```powershell
.\.venv\Scripts\python.exe -m scripts.prepare_replay_archive --download
```

The builder caches inputs in `.local/` and places compact race files, yearly indexes and license notices under `precomputed/lap_replays/`. It checks source digests for the fixed downloads, validates the schedule and winner timings, and writes each JSON file by atomic replacement. Existing inputs are reused. After preparation, omit `--download` to rebuild offline. If you override `F1LAB_PRECOMPUTED_DIR`, place the generated `lap_replays` directory inside your configured path. Refresh the race picker after rebuilding. Keep both source and generated data local. A fresh source checkout needs its own preparation.

The app reads `GET /api/replay/sessions?year=2014` and `GET /api/replay/laps?year=2014&round=1`. The latter reports estimated provenance. The telemetry endpoint remains separate. With no local index, seasons from 2018 onward use the original provider listing.

## Verify playback

With both services running on the standard local ports and Playwright Chromium installed, run the following from the repository root. Append one or more years to restrict the test.

```powershell
node frontend/e2e/verify-archive.mjs
```

This checks the picker and initial map for each race, seeks to the middle and just before the finish, plays through the finish and checks the displayed lap total and winner. The first race of each year also exercises play, pause and restart. This is a browser smoke test. It does not watch every minute in real time. Run `node frontend/e2e/check-archive-frames.mjs` for an offline sweep of every half-second frame, including the exact finish. It checks for empty frames, invalid coordinates and missing laps.

## Data sources for personal use

- [Ergast data via Rohan Rao](https://www.kaggle.com/datasets/rohanrao/formula-1-world-championship-1950-2020) supplies 2014–2024 lap times. [OpenF1](https://openf1.org/docs/) supplies 2025–2026 timing and the 2026 finale classification. The other classifications use the project's [F1DB](https://github.com/f1db/f1db) results. The builder normalizes Alexander Rossi’s 2015 code to RSI.
- [TracingInsights Miami 2025](https://github.com/TracingInsights-Archive/2025/tree/main/Miami%20Grand%20Prix/Race) supplies lap times where the OpenF1 session has a gap. The builder converts the times to milliseconds. See the [Apache 2.0 license](https://github.com/TracingInsights-Archive/2025/blob/main/LICENSE).
- [F1 Circuits](https://github.com/bacinger/f1-circuits) by Tomislav Bacinger supplies geographic outlines converted to local coordinates under its [MIT license](https://github.com/bacinger/f1-circuits/blob/master/LICENSE.md). The 2020 Sakhir outline is sampled from [TracingInsights](https://github.com/TracingInsights-Archive/2020/tree/main/Sakhir%20Grand%20Prix/Race) under its [MIT license](https://github.com/TracingInsights-Archive/2020/blob/main/LICENSE).

The data files are excluded from Git. Review source terms before any redistribution or public use.
