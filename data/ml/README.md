# Training data

`results_<year>.csv` (2014–2026, 2026 to round 22) are official Grand Prix classifications from
[F1DB](https://github.com/f1db/f1db), an open dataset licensed **CC BY 4.0**, built with:

```bash
python -m verification.f1db download --dest .f1db
python -m ml.dataset_f1db --source .f1db --seasons 2014-2026 --out data/ml
```

`SOURCE.json` records the F1DB download (URL, SHA-256, date) and the races per season. Columns:
`year, round, date, event, driver, team, grid, position, points, status` — `grid` 0 means a pit-lane
start, an empty `position` means not classified.

The API also reads these files at prediction time for each driver's recent form, so they ship with the
backend. They support predictions, fantasy, the dashboard GP-only ranking and sourced chat answers. Telemetry comes from racing providers.

`python -m ml.dataset --seasons 2018-2025` builds the same format from FastF1 instead (needs internet).
