"""
GET /api/radar — five 0-100 performance indices for one driver vs the grid.

These are simple, documented heuristics computed from race classifications
(not official ratings). Each axis is explained in ``AXIS_NOTES`` and returned
with the response so the UI can show what the numbers mean.
"""

import logging

import numpy as np
import pandas as pd
from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from routes.h2h_routes import _get_season_results
from services import openf1_service
from services.cache_service import MemoryCache
from services.validation import parse_driver_code, parse_year
from services.provenance import DataStatus, provenance, unavailable_body

log = logging.getLogger(__name__)

radar_bp = Blueprint("radar", __name__, url_prefix="/api")

_wet_races_cache = MemoryCache(max_entries=16, ttl=6 * 60 * 60)

AXIS_NOTES = {
    "Qualifying Pace": "Average starting grid slot mapped to 0-100 (P1 = 100, P20 = 0). Pit-lane starts are excluded.",
    "Race Pace": "Average points per race as a share of a win (25 pts = 100).",
    "Consistency": "Lower spread of finishing positions scores higher (std-dev 0 = 100, 10+ = 0).",
    "Overtaking": "Average places gained from grid to finish; 50 = no net change, each place = 5 points.",
    "Wet Weather": "Average finish in races where OpenF1 reported rainfall; unavailable without a finish in those races.",
}


def _get_wet_rounds(year):
    cached = _wet_races_cache.get(year)
    if cached is not None:
        return cached

    wet_rounds = set()
    try:
        schedule = openf1_service.get_event_schedule(year)
        if schedule:
            for ev in schedule:
                sk = ev.get("session_key")
                rnd = ev.get("round")
                if sk and rnd:
                    weather = openf1_service.get_weather(sk)
                    # rainfall == 1 indicates rain during the session
                    if weather and any(w.get("rainfall") == 1 for w in weather):
                        wet_rounds.add(rnd)
    except Exception:
        log.warning("Could not fetch wet-weather data for %s", year, exc_info=True)
        return wet_rounds  # do not cache a failure

    _wet_races_cache.set(year, wet_rounds)
    return wet_rounds


def _compute_radar_5_axis(driver_df, all_df, wet_rounds):
    """Compute normalized 0-100 radar scores for 5 axes."""
    def scaled(value):
        return None if pd.isna(value) else round(float(np.clip(value, 0, 100)), 1)

    # Preserve the original P20 reference scale across seasons, even for larger fields.
    positions = driver_df["Position"].where(driver_df["Position"] > 0)
    grids = driver_df["GridPosition"].where(driver_df["GridPosition"] > 0)
    wet = positions[driver_df["RoundNumber"].isin(wet_rounds)]
    return {
        "qualifyingPace": scaled((20 - grids.mean()) * 100 / 19),
        "racePace": scaled(driver_df["Points"].mean() * 4),
        "consistency": scaled((10 - positions.std()) * 10),
        "overtaking": scaled(50 + (grids - positions).mean() * 5),
        "wetWeather": scaled((20 - wet.mean()) * 100 / 19),
    }


def _compute_grid_average_radar(all_df, wet_rounds):
    """Each driver with evidence has one vote per axis, including non-scorers."""
    scores = [_compute_radar_5_axis(df, all_df, wet_rounds)
              for _, df in all_df.groupby("Abbreviation")]
    return {axis: _average([row[axis] for row in scores]) for axis in scores[0]} if scores else {}


def _average(values):
    known = [value for value in values if value is not None]
    return round(sum(known) / len(known), 1) if known else None


@radar_bp.route("/radar")
@limiter.limit(expensive_limit)
def get_radar():
    """Radar data for a selected driver + grid average."""
    year = parse_year(request.args, default=2024)
    driver = parse_driver_code(request.args, "driver", "VER")

    try:
        df = _get_season_results(year)
        if df.empty:
            return jsonify({"error": f"No data available for {year}"}), 404

        driver_df = df[df["Abbreviation"] == driver].copy()
        if driver_df.empty:
            return jsonify({"error": f"No data found for driver {driver} in {year}"}), 404

        team = driver_df["TeamName"].iloc[-1] if "TeamName" in driver_df.columns else "Unknown"

        wet_rounds = _get_wet_rounds(year)

        driver_radar = _compute_radar_5_axis(driver_df, df, wet_rounds)
        grid_radar = _compute_grid_average_radar(df, wet_rounds)

        # Format for Recharts
        # We need an array like [{ subject: "Pace", A: 80, B: 60 }, ...]
        chart_data = [
            {
                "subject": "Qualifying Pace",
                "driverScore": driver_radar["qualifyingPace"],
                "gridScore": grid_radar["qualifyingPace"]
            },
            {
                "subject": "Race Pace",
                "driverScore": driver_radar["racePace"],
                "gridScore": grid_radar["racePace"]
            },
            {
                "subject": "Consistency",
                "driverScore": driver_radar["consistency"],
                "gridScore": grid_radar["consistency"]
            },
            {
                "subject": "Overtaking",
                "driverScore": driver_radar["overtaking"],
                "gridScore": grid_radar["overtaking"]
            },
            {
                "subject": "Wet Weather",
                "driverScore": driver_radar["wetWeather"],
                "gridScore": grid_radar["wetWeather"]
            }
        ]

        # Calculate a simple "overall rating"
        overall = _average(driver_radar.values())

        return jsonify({
            "year": year,
            "driver": driver,
            "team": team,
            "overall": overall,
            "data": chart_data,
            "racesCounted": int(driver_df["RoundNumber"].nunique()),
            "wetRounds": sorted(int(r) for r in wet_rounds),
            "axisNotes": AXIS_NOTES,
            "isHeuristic": True,
            "dataSource": "FastF1 results; OpenF1 weather",
            "provenance": provenance(DataStatus.ESTIMATED, "FastF1 results; OpenF1 weather",
                                     notes=["Indices are simple heuristics computed from race results."]),
        })

    except Exception:
        log.exception("Radar failed for %s %s", year, driver)
        return jsonify(unavailable_body("Could not compute the radar for this driver right now.", "FastF1")), 503
