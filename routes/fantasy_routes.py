"""
Fantasy mini-game — an independent simulation, not the official F1 Fantasy.

Rules (also returned by the API and shown in the UI):
* Pick exactly five different drivers from the latest grid in the data.
* One simulated Grand Prix is scored with the trained podium model. Each
  driver starts from their average grid slot over their last five races
  (an explicit assumption — the old version put every driver on pole).
* Drivers are ranked by predicted podium probability and score Grand Prix
  points for that simulated finishing order (25-18-15-12-10-8-6-4-2-1).
* Your rating compares your total with the best possible five-driver team.

There is no budget or constructor pick. The simulation is deterministic for
a given model and dataset, so the same team always scores the same.
"""

import logging
from datetime import datetime, timedelta, timezone

import pandas as pd
from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from ml import predict as ml_predict
from ml.registry import ModelUnavailable, load_model
from services.provenance import DataStatus, provenance, unavailable_body
from services.validation import ValidationError

log = logging.getLogger(__name__)

fantasy_bp = Blueprint("fantasy", __name__, url_prefix="/api/fantasy")

POINTS_SYSTEM = {1: 25, 2: 18, 3: 15, 4: 12, 5: 10, 6: 8, 7: 6, 8: 4, 9: 2, 10: 1}
TEAM_SIZE = 5
BUDGET = 100
DISCLAIMER = ("Independent simulation for fun. Not affiliated with the official F1 Fantasy game, "
              "and scores are model estimates, not real results.")
RULES = [
    f"Pick exactly {TEAM_SIZE} different drivers from the latest grid in our data.",
    "One simulated Grand Prix is scored by the podium model; each driver starts from their "
    "average grid slot over their last five races.",
    "Drivers are ordered by predicted podium chance and score Grand Prix points (25-18-15-12-10-8-6-4-2-1).",
    "Your rating compares your total with the best possible five-driver team.",
    "Optional 100-credit challenge. Cost is 30 minus the assumed starting slot (minimum 10).",
]


def _cost(grid):
    return max(10, 30 - int(grid))


def _best_affordable(grid, prices):
    # Bounded knapsack. Count each driver once, including zero-point finishers.
    scores = {(0, 0): 0}
    for row in grid:
        for (count, spent), score in list(scores.items()):
            total = spent + prices[row["driver"]]
            if total <= BUDGET and count < TEAM_SIZE:
                key = count + 1, total
                scores[key] = max(scores.get(key, 0), score + row["points"])
    return max((v for (count, _), v in scores.items() if count == TEAM_SIZE), default=0)


def _latest_grid(history):
    """Drivers (and teams) from the most recent race in the data, with assumed grid slots."""
    hist = history.copy()
    hist["date"] = pd.to_datetime(hist["date"], utc=True, errors="coerce")
    hist = hist.dropna(subset=["date"]).sort_values("date")
    last_race = hist[hist["date"] == hist["date"].max()]
    entries = []
    for _, row in last_race.iterrows():
        recent = hist[hist["driver"] == row["driver"]].tail(5)
        grid = pd.to_numeric(recent["grid"], errors="coerce")
        grid = grid[(grid >= 1) & (grid <= 30)]
        entries.append({"driver": row["driver"], "team": row["team"],
                        "grid": round(float(grid.mean())) if len(grid) else 20})
    season = int(last_race["year"].iloc[0])
    return entries, season, hist["date"].max()


def _context():
    model, meta = load_model()
    history = ml_predict.load_history()
    if history is None or history.empty:
        raise ModelUnavailable("No race history is installed for the model yet.")
    entries, season, last_date = _latest_grid(history)
    return model, meta, history, entries, season, last_date


def _unavailable(exc):
    body = unavailable_body(str(exc), "F1 Data Lab model registry")
    return jsonify(body), 503


@fantasy_bp.route("/drivers")
def list_drivers():
    try:
        _, meta, _, entries, season, _ = _context()
    except ModelUnavailable as exc:
        return _unavailable(exc)
    drivers = sorted(({"driver": e["driver"], "team": e["team"], "assumedGrid": e["grid"], "cost": _cost(e["grid"])} for e in entries),
                     key=lambda d: d["driver"])
    return jsonify({"season": season, "drivers": drivers, "teamSize": TEAM_SIZE, "budget": BUDGET, "rules": RULES,
                    "disclaimer": DISCLAIMER, "modelVersion": meta["modelVersion"]})


@fantasy_bp.route("/simulate", methods=["POST"])
@limiter.limit(expensive_limit)
def simulate():
    data = request.get_json(silent=True) or {}
    try:
        model, meta, history, entries, season, last_date = _context()
    except ModelUnavailable as exc:
        return _unavailable(exc)

    picks, capped, prices, spent = validate_team(data, entries)
    sim_date = (last_date + timedelta(days=7)).to_pydatetime() if last_date is not None else datetime.now(timezone.utc)
    scored = ml_predict.score_entries(history, entries, season + 1, 99, "Simulated Grand Prix", sim_date, model)
    grid = []
    for i, row in scored.iterrows():
        grid.append({"driver": row["driver"], "team": row["team"], "predictedPosition": i + 1,
                     "points": POINTS_SYSTEM.get(i + 1, 0), "assumedGrid": int(row["grid"]),
                     "podiumProb": round(float(row["probability"]), 4)})
    user_team = [g for g in grid if g["driver"] in picks]
    user_score = sum(g["points"] for g in user_team)
    best_score = _best_affordable(grid, prices) if capped else sum(g["points"] for g in grid[:TEAM_SIZE])
    pct = (user_score / best_score * 100) if best_score else 0
    rating = ("S-Tier" if pct >= 80 else "A-Tier" if pct >= 60 else "B-Tier" if pct >= 40
              else "C-Tier" if pct >= 20 else "D-Tier")
    return jsonify({
        "budgetMode": capped, "spent": spent, "season": season, "userScore": user_score, "bestScore": best_score, "rating": rating,
        "userTeam": user_team, "fullGrid": grid[:10], "isSimulation": True,
        "disclaimer": DISCLAIMER, "rules": RULES, "modelVersion": meta["modelVersion"],
        "provenance": provenance(DataStatus.SIMULATED, f"Fantasy simulation (model {meta['modelVersion']})",
                                 notes=["Grid slots are each driver's recent average — an assumption."]),
    })


def validate_team(data, entries):
    if not isinstance(data, dict):
        raise ValidationError("Expected a team object.", "drivers")
    pool = {e["driver"] for e in entries}
    picks = data.get("drivers")
    if not isinstance(picks, list):
        raise ValidationError("'drivers' must be a list of driver codes.", "drivers")
    picks = [str(p).strip().upper() for p in picks]
    if len(picks) != TEAM_SIZE or len(set(picks)) != TEAM_SIZE:
        raise ValidationError(f"Select exactly {TEAM_SIZE} different drivers.", "drivers")
    unknown = [p for p in picks if p not in pool]
    if unknown:
        raise ValidationError(f"Not on the latest grid: {', '.join(unknown)}.", "drivers")

    capped = data.get("budgetMode", False)
    if not isinstance(capped, bool):
        raise ValidationError("budgetMode must be a boolean.", "budgetMode")
    prices = {entry["driver"]: _cost(entry["grid"]) for entry in entries}
    spent = sum(prices[code] for code in picks)
    if capped and spent > BUDGET:
        raise ValidationError("Your team exceeds 100 credits.", "drivers")
    return picks, capped, prices, spent
