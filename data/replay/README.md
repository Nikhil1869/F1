# Public lap timing replays

`jolpica-laps.zip` contains adapted Grand Prix data from the [Jolpica F1 CSV dump](https://api.jolpi.ca/data/dumps/download/) published December 11, 2026. The input SHA-256 is `b4fc072e765a13570d19c21d75652a28d7d53e140897d357359681d7b60926b3`. The lap timings and classifications in this package are offered under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). See the [Jolpica F1 terms](https://github.com/jolpica/jolpica-f1/blob/main/TERMS.md).

F1 Data Lab selects Grand Prix sessions from 2014 through 2026, converts recorded lap durations into elapsed intervals, and stops each driver at their classified lap count. It checks winning classifications and race dates against its [F1DB snapshot](../ml/README.md) under CC BY 4.0. The player estimates between-lap car positions.

Reference circuit outlines come from [Tomislav Bacinger's F1 Circuits](https://github.com/bacinger/f1-circuits) under the MIT license. The outer Sakhir outline is derived from the [TracingInsights 2020 archive](https://github.com/TracingInsights-Archive/2020) under the MIT license. The package includes only circuit geometry from those sources. Their notices are included in this directory.

Install the archive with `python -m scripts.prepare_public_replays --install`. To reproduce it, place the verified CSV dump and the two source map files described in `scripts/prepare_replay_archive.py` under `.local`, then run `python -m scripts.prepare_public_replays --build .local/jolpica-delayed.zip`. The installer preserves an existing local replay archive. On the public site, requesting full telemetry still uses the upstream provider and background queue.
