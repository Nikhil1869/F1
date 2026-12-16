# ML evaluation — podium model

## 16 December reproduction

Ran `python -m ml.train --out .local/models` with Python 3.11.9 and the pinned packages. The new run selected gradient boosting again. On the held-out 2025 races the grid baseline had log loss 0.2078 and Brier 0.0583. Gradient boosting returned 0.1915 and 0.0580, top-three hit rate 0.7778, ECE 0.0236 and macro F1 0.850. The baseline macro F1 was 0.853. Evidence remains insufficient for superiority. This is an experimental pre-race estimate conditional on qualifying information.

The independent run wrote a new version in an ignored directory. The reviewed release artifact stays pinned. Production compares the bytes against both metadata and a digest in ml/registry.py or F1LAB_MODEL_SHA256 before deserializing those same bytes. Install a new version only after reviewing training provenance, metrics and code. Keep the directory read-only. Never accept uploads.

## Original evaluation

**Current state (2026-12-02):** a model trained on real data ships with the API (`ml/artifacts/podium-20261202162913`). **It is not measurably better than predicting from the starting grid alone** (§ Results). The app says so on the Predictions and Model Card pages and in `/api/ml/model` (`summary.verdict`), labels every probability as an estimate, and never trains during a request.

## What changed and why

| Problem (audit) | Fix |
|---|---|
| Random train/test split across seasons (ML-01) | Chronological split: train < validation season < test season(s); enforced by `chronological_split`, which raises on overlap. |
| Possible temporal leakage | Every rolling feature is shifted one race; teammate results in the same race are excluded; a test scrambles future results and asserts earlier features do not change. |
| Accuracy reported alone on an imbalanced target (ML-02) | Log loss, Brier score, ROC AUC, precision, recall, F1, macro F1, calibration table, expected calibration error, top-3 hit rate per race, per-season breakdown. |
| Uncalibrated probabilities shown as percentages (ML-03) | Platt scaling fitted on the validation season; calibration is measured on the test season and probabilities are shown only when `calibration.evaluated` is true. |
| Ordinal encoding of team/driver/event IDs (ML-04) | Identities are not features. The model uses numeric pre-race features (grid, recent form, team form, track history). |
| Retraining per request, no artifacts (ML-05) | Offline training writes `ml/artifacts/<version>.joblib` + `<version>.json`; the API loads it once. |
| Hard-coded 2026 (ML-06) | Removed. |
| Fantasy put every driver on pole (ML-07) | Fantasy uses the trained model; each driver starts from their average grid over their last 5 races (stated assumption). |
| "Bayesian/UKF" tyre model (ML-08) | Replaced by `estimate_tyre_wear_pct`, documented as a heuristic (method: `heuristic`, not measured, not fitted). |

## Task

Predict, after qualifying, the probability that a driver finishes on the podium (P1–P3).

## Features (all known before the race)

| Feature | Definition |
|---|---|
| `grid` | Starting slot; pit-lane or unknown = 21 |
| `pit_lane_start` | 1 if starting from the pit lane / slot unknown |
| `driver_form_5` | Mean finish over the driver's previous 5 races (DNF = 21) |
| `driver_points_5` | Mean points over the previous 5 races |
| `driver_podium_10` | Podium share over the previous 10 races |
| `team_form_5` | Team's mean finish over its previous 5 races (current race excluded) |
| `track_history` | Driver's mean finish at the same Grand Prix in earlier seasons |
| `experience` | Earlier races in the dataset |
| `has_history` | 0 for a first appearance |

## Candidates and selection

* `grid_baseline` — smoothed podium rate per grid slot (the "just look at the grid" baseline).
* `logistic_regression` — standardised features.
* `gradient_boosting` — scikit-learn `HistGradientBoostingClassifier` (depth 3).
* `constant_rate` — training podium rate for everyone (reference only).

Each candidate is calibrated on the validation season; the lowest validation log loss is chosen. Test seasons are never used for fitting, calibration or selection.

## Data

Official Grand Prix classifications 2014–2026 (2026 to round 22) from [F1DB](https://github.com/f1db/f1db), CC BY 4.0 — 274 races, 5,592 driver-race rows (`data/ml/`, provenance in `data/ml/SOURCE.json`, dataset SHA-256 in the model card). F1DB was used because FastF1's backends are unreachable from the development sandbox; `ml/dataset.py` builds the same format from FastF1. Team and Grand Prix names are canonicalised (`canonical_team`, `canonical_event`) so the two sources produce the same feature keys.

## Reproduce

```bash
python -m verification.f1db download --dest .f1db
python -m ml.dataset_f1db --source .f1db --seasons 2014-2026 --out data/ml
python -m ml.train --data data/ml --test-seasons 2025,2026
```

Split: train 2014–2023 (4,149 rows), validation/calibration/selection 2024 (479), test 2025 + 2026 (964 rows, 46 races). Training is deterministic: three runs gave identical metrics. Outputs: `ml/artifacts/<version>.joblib` (with its SHA-256 in `<version>.json`; the API refuses a file whose hash differs), `<version>.json` (model card), `LATEST`.

## Serving

* `GET /api/ml/model` — model card (shown on the Model Card page).
* `GET /api/ml/predict?year=&round=` — probabilities for one Grand Prix with features per driver, model version, timestamp, evaluation summary (model vs grid baseline), assumptions and limitations. For completed races the actual result is shown; if the race was in the training data the response says the comparison is not a fair test.
* The registry refuses artifacts trained with a different feature schema.

## Results (test races 2025 + 2026, never used for fitting, calibration or selection)

| Model | Log loss | Brier | ROC AUC | Precision | Recall | F1 | Top-3 hit rate | ECE |
|---|---|---|---|---|---|---|---|---|
| Grid baseline (calibrated) | 0.2188 | **0.0631** | — | — | — | — | 68.1% | — |
| Logistic regression | 0.2108 | 0.0642 | — | — | — | — | **69.6%** | — |
| **Gradient boosting (chosen on validation log loss)** | **0.2012** | 0.0638 | 0.945 | 0.724 | 0.645 | 0.682 | 68.1% | 0.014 |
| Constant training rate | 0.4107 | 0.1227 | 0.5 | — | — | — | 14.5% | — |

By season (gradient boosting vs grid baseline): 2025 log loss 0.192 vs 0.208, top-3 77.8% vs 75.0%; **2026 (new technical rules) 0.211 vs 0.230, top-3 57.6% vs 60.6%.**

**Is it better than the grid?** Paired bootstrap over the 46 test races (2,000 resamples of whole races): log loss difference −0.018, 95% interval [−0.038, +0.003]; Brier difference +0.0007, interval [−0.0045, +0.0063]. Both intervals contain zero, so **the test set cannot distinguish the model from the grid baseline.** The calibration is good (ECE 0.014), so its probabilities are honest about uncertainty, but its ranking adds no demonstrated value over the starting grid.

What would be needed to claim more: more test races, features the grid does not already encode (practice long-run pace, tyre allocation, weather), and evaluation on a season with stable rules.

Example (test race, 2026 Qatar GP): the model gave VER 82% from 6th on the grid on the strength of recent form; the podium was ANT, RUS, PIA. This is the kind of error to expect.

## Limitations

* Grid penalties applied after qualifying are not known before the race.
* No weather, reliability, safety cars or strategy.
* Little history for new drivers/teams; predictions lean on grid position.
* Calibration is fitted on one season; the 2026 regulation change may shift relationships — retrain and re-evaluate after enough 2026 races.

## Tests

`tests/test_ml_pipeline.py` (synthetic data generated inside the tests): leakage, teammate exclusion, pit-lane handling, strict chronological split, metric correctness on known inputs, training reports baselines and beats the constant rate, artifact round trip and schema guard, API unavailable without an artifact, prediction never trains, fantasy determinism and validation.
