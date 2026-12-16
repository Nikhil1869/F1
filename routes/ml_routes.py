"""
Machine-learning endpoints — inference only.

    GET /api/ml/model                         model card (version, data, metrics, limitations)
    GET /api/ml/upcoming_races                races left this season
    GET /api/ml/predict?year=&round=          podium probabilities for one Grand Prix

Models are trained offline by ``python -m ml.train`` with a chronological
train/validation/test split and saved as versioned artifacts
(docs/ML_EVALUATION.md). The API never retrains per request; without an
artifact it says the model is unavailable instead of inventing predictions.
"""

import logging
from datetime import datetime, timezone

import pandas as pd
from flask import Blueprint, jsonify, request

from config import current_season_year
from extensions import expensive_limit, limiter
from ml import predict as ml_predict
from ml.registry import ModelUnavailable, load_model
from services import fastf1_service
from services.data_provider import provider
from services.provenance import DataStatus, provenance, unavailable_body
from services.validation import parse_round, parse_year

log = logging.getLogger(__name__)

ml_bp = Blueprint("ml", __name__, url_prefix="/api/ml")

DISCLAIMER = ("Model estimate for learning and entertainment — not a race result and not betting advice. "
              "Probabilities are calibrated on a held-out season but can still be wrong.")
ASSUMPTIONS = [
    "Grid comes from qualifying (or the actual race grid once the race has run); later penalties are not known.",
    "Form features use only races before this one.",
    "Weather, reliability, safety cars and strategy are not modelled.",
]


def _model_or_503():
    try:
        return load_model(), None
    except ModelUnavailable as exc:
        body = unavailable_body(str(exc), "F1 Data Lab model registry")
        body["modelAvailable"] = False
        return None, (jsonify(body), 503)


def _model_summary(meta):
    chosen = meta["chosenModel"]
    test = meta["metrics"][chosen]["test"]
    baseline = meta["metrics"].get("grid_baseline", {}).get("test", {})
    return {
        "modelVersion": meta["modelVersion"],
        "chosenModel": chosen,
        "trainedAt": meta["trainedAt"],
        "testSeasons": meta["data"]["testSeasons"],
        "test": {k: test.get(k) for k in ("logLoss", "brier", "top3HitRate", "expectedCalibrationError",
                                         "accuracy", "macroF1", "rocAuc", "positiveRate")},
        "gridBaseline": {k: baseline.get(k) for k in ("logLoss", "brier", "top3HitRate")},
        "calibrationEvaluated": bool(meta.get("calibration", {}).get("evaluated")),
        "comparisonToGridBaseline": meta.get("comparisonToGridBaseline"),
        "verdict": _verdict(meta),
    }


def _verdict(meta):
    """Plain-language result of the model-vs-grid comparison (never overstated)."""
    cmp = meta.get("comparisonToGridBaseline")
    if not cmp:
        return "This model has not been compared with the grid baseline, so its usefulness is unknown."
    ll, br = cmp["logLoss"], cmp["brier"]
    races = cmp["races"]
    if ll["baselineBetter"] or br["baselineBetter"]:
        return (f"On {races} test races this model was worse than simply using the starting grid. "
                "Treat its numbers as an experiment, not a forecast.")
    if ll["modelBetter"] and br["modelBetter"]:
        return f"On {races} test races this model was measurably better than using the starting grid alone."
    if ll["modelBetter"] or br["modelBetter"]:
        return (f"On {races} test races this model was better than the starting grid on one measure, "
                "with no clear difference on the other.")
    return (f"On {races} test races this model was not measurably better than simply using the starting "
            "grid: the differences are within the margin of uncertainty. Treat its numbers as an estimate, "
            "not a forecast.")


@ml_bp.route("/model")
def model_card():
    loaded, error = _model_or_503()
    if error:
        return error
    _, meta = loaded
    return jsonify({**meta, "summary": _model_summary(meta), "modelAvailable": True})


@ml_bp.route("/upcoming_races")
def upcoming_races():
    year = current_season_year()
    try:
        all_events = provider.get_session_list(year, completed_only=False)
        done = {e["name"] for e in provider.get_session_list(year, completed_only=True)}
    except Exception:
        log.exception("Upcoming race list failed")
        return jsonify(unavailable_body("The race calendar is unavailable right now.", "OpenF1 / FastF1")), 503
    upcoming = [{"round": e["round"], "name": e["name"]} for e in all_events if e.get("name") and e["name"] not in done]
    return jsonify({
        "season": year,
        "races": [r["name"] for r in upcoming],
        "rounds": upcoming,
        "message": None if upcoming else f"No races left in the {year} season.",
    })


def _event(year, round_num):
    schedule = fastf1_service.get_event_schedule(year)
    match = schedule[schedule["RoundNumber"] == round_num]
    if match.empty:
        return None
    ev = match.iloc[0]
    race_date = ev.get("Session5DateUtc")
    if race_date is None or pd.isna(race_date):
        race_date = ev["EventDate"]
    ts = pd.Timestamp(race_date)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return {"name": ev["EventName"], "date": ts}


def _entries(year, round_num, race_done):
    """Grid per driver: actual race grid if the race has run, else qualifying order."""
    if race_done:
        try:
            res = fastf1_service.get_session_results(year, round_num, "R").results
            entries = [{"driver": r["Abbreviation"], "team": r["TeamName"], "grid": r.get("GridPosition"),
                        "actual": None if pd.isna(r.get("Position")) else int(r["Position"])}
                       for _, r in res.iterrows()]
            return entries, "race grid"
        except Exception:
            log.warning("Race results unavailable for %s/%s", year, round_num, exc_info=True)
    res = fastf1_service.get_session_results(year, round_num, "Q").results
    entries = [{"driver": r["Abbreviation"], "team": r["TeamName"],
                "grid": r.get("Position"), "actual": None} for _, r in res.iterrows()]
    return entries, "qualifying order"


def _current_season_history(year, round_num, history):
    """Completed races of ``year`` before ``round_num`` that are not in the CSV history yet."""
    have = set()
    if not history.empty:
        have = set(zip(history["year"].astype(int), history["round"].astype(int)))
    rows = []
    for event in fastf1_service.get_completed_events(year):
        rnd = int(event["RoundNumber"])
        if rnd >= round_num or (year, rnd) in have:
            continue
        try:
            res = fastf1_service.get_session_results(year, rnd, "R").results
        except Exception as exc:
            log.warning("Skipping unavailable session for %s (%s)", year, type(exc).__name__)
            continue
        race_date = event.get("Session5DateUtc")
        race_date = event["EventDate"] if race_date is None or pd.isna(race_date) else race_date
        for _, r in res.iterrows():
            rows.append({"year": year, "round": rnd, "date": pd.Timestamp(race_date).isoformat(),
                         "event": event["EventName"], "driver": r.get("Abbreviation"), "team": r.get("TeamName"),
                         "grid": r.get("GridPosition"), "position": r.get("Position"), "points": r.get("Points")})
    return pd.DataFrame(rows)


@ml_bp.route("/predict")
@limiter.limit(expensive_limit)
def predict():
    year = parse_year(request.args)
    round_num = parse_round(request.args)
    loaded, error = _model_or_503()
    if error:
        return error
    model, meta = loaded

    try:
        event = _event(year, round_num)
    except Exception:
        log.exception("Schedule unavailable")
        return jsonify(unavailable_body("The race calendar is unavailable right now.", "FastF1")), 503
    if not event:
        return jsonify({"error": f"There is no round {round_num} in {year}."}), 404

    now = datetime.now(timezone.utc)
    race_done = now >= event["date"].to_pydatetime() + pd.Timedelta(hours=3)
    try:
        entries, grid_source = _entries(year, round_num, race_done)
    except Exception:
        return jsonify({"error": "Predictions are available once qualifying results are published.",
                        "status": "awaiting_qualifying"}), 409

    history = ml_predict.load_history()
    extra = _current_season_history(year, round_num, history)
    if not extra.empty:
        history = pd.concat([history, extra], ignore_index=True)

    scored = ml_predict.score_entries(history, entries, year, round_num, event["name"], event["date"], model)
    actual = {e["driver"]: e.get("actual") for e in entries}
    last = meta["data"]["lastRaceInData"]
    in_training = (year, round_num) <= (last["year"], last["round"])
    show_probability = bool(meta.get("calibration", {}).get("evaluated"))

    predictions = []
    for rank, row in scored.iterrows():
        predictions.append({
            "rank": rank + 1,
            "driver": row["driver"],
            "team": row["team"],
            "probability": round(float(row["probability"]), 4) if show_probability else None,
            "features": ml_predict.feature_dict(row),
            "actualPosition": actual.get(row["driver"]) if race_done else None,
        })

    return jsonify({
        "year": year,
        "round": round_num,
        "event": event["name"],
        "raceStatus": "completed" if race_done else "upcoming",
        "gridSource": grid_source,
        "predictedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "modelVersion": meta["modelVersion"],
        "inTrainingData": in_training,
        "predictions": predictions,
        "evaluation": _model_summary(meta),
        "assumptions": ASSUMPTIONS,
        "limitations": meta.get("limitations", []),
        "disclaimer": DISCLAIMER,
        "isEstimate": True,
        "provenance": provenance(
            DataStatus.ESTIMATED, f"Podium model {meta['modelVersion']}",
            notes=(["This race was part of the model's training data, so this is not a fair test."]
                   if in_training else [])),
    })
