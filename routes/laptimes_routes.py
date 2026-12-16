"""
Lap-time analysis for one Grand Prix.

Which laps are used (documented in the response as ``lapFilter``):
* laps without a recorded time are dropped;
* pit in-laps and out-laps are excluded (they include pit-lane time);
* laps the stewards deleted (track limits etc.) are excluded when FastF1
  reports them;
* remaining laps slower than 150% of the median (safety car, incidents) are
  treated as outliers.
Missing values are returned as ``null`` — never as 0.
"""

import logging
import warnings

import numpy as np
import pandas as pd
from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from services.cache_service import MemoryCache, get_cached_result, save_cached_result, ttl_for_season
from services.data_provider import provider
from services.fastf1_service import SessionNotCachedError, get_session, load_session_async
from services.validation import parse_bool, parse_round, parse_year
from services.provenance import DataStatus, as_cached, provenance, unavailable_body

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

laptimes_bp = Blueprint("laptimes", __name__, url_prefix="/api/laptimes")

_laptimes_cache = MemoryCache(max_entries=32, ttl=15 * 60)

LAP_FILTER = [
    "Laps without a recorded time are dropped.",
    "Pit in-laps and out-laps are excluded.",
    "Laps deleted by the stewards are excluded when the provider reports them.",
    "Laps slower than 150% of the race median are treated as outliers (safety car, incidents).",
]

# Compound colors for the frontend
COMPOUND_COLORS = {
    "SOFT": "#e10600",
    "MEDIUM": "#ffc906",
    "HARD": "#f0f0f0",
    "INTERMEDIATE": "#43b02a",
    "WET": "#0072c6",
    "UNKNOWN": "#888888",
}


@laptimes_bp.route("/sessions")
def available_sessions():
    """List available race sessions for lap time analysis."""
    year = parse_year(request.args, default=2024)
    try:
        events = provider.get_session_list(year, completed_only=True)
    except Exception:
        log.exception("Lap-time session list failed for %s", year)
        return jsonify({"error": "The race list is unavailable right now."}), 503
    return jsonify({"year": year, "events": events})


@laptimes_bp.route("/analysis")
@limiter.limit(expensive_limit)
def analysis():
    """Full lap time analysis for a race."""
    year = parse_year(request.args, default=2024)
    round_num = parse_round(request.args)

    cache_key = f"laptimes_v2_{year}_{round_num}"
    hit = _laptimes_cache.get(cache_key)
    if hit:
        return jsonify(as_cached(hit))
    disk = get_cached_result(cache_key, max_age=ttl_for_season(year))
    if disk:
        _laptimes_cache.set(cache_key, disk)
        return jsonify(as_cached(disk))

    try:
        session = get_session(year, round_num, load_if_missing=not parse_bool(request.args, "async"))
        laps = session.laps.copy()

        if laps.empty:
            return jsonify({"error": "No lap data available"}), 404

        # Get event name
        event_name = session.event["EventName"] if session.event is not None else f"Round {round_num}"

        # Convert lap times to seconds
        laps["LapTimeSeconds"] = laps["LapTime"].dt.total_seconds()

        # Drop untimed laps, pit in/out laps and steward-deleted laps.
        valid_laps = laps[laps["LapTimeSeconds"].notna()].copy()
        if "PitInTime" in valid_laps.columns:
            valid_laps = valid_laps[valid_laps["PitInTime"].isna()]
        if "PitOutTime" in valid_laps.columns:
            valid_laps = valid_laps[valid_laps["PitOutTime"].isna()]
        deleted_count = 0
        if "Deleted" in valid_laps.columns:
            deleted_mask = valid_laps["Deleted"].fillna(False).astype(bool)
            deleted_count = int(deleted_mask.sum())
            valid_laps = valid_laps[~deleted_mask]

        # Compute median and filter extreme outliers (> 150% of median)
        if not valid_laps.empty:
            median_time = valid_laps["LapTimeSeconds"].median()
            outlier_threshold = median_time * 1.5
            clean_laps = valid_laps[valid_laps["LapTimeSeconds"] <= outlier_threshold].copy()
        else:
            clean_laps = valid_laps

        # Get driver list
        all_drivers = []
        for drv in session.results.itertuples():
            pos = int(drv.Position) if pd.notna(getattr(drv, 'Position', None)) else None
            all_drivers.append({
                "driver": drv.Abbreviation,
                "team": getattr(drv, 'TeamName', 'Unknown'),
                "position": pos,
            })
        all_drivers.sort(key=lambda d: (d["position"] is None, d["position"] or 99))

        # Per-driver lap times
        driver_laps = {}
        for drv_code in clean_laps["Driver"].unique():
            drv_laps = clean_laps[clean_laps["Driver"] == drv_code].copy()
            laps_data = []
            for _, lap in drv_laps.iterrows():
                compound = _compound(lap)
                tyre_life = int(lap["TyreLife"]) if pd.notna(lap.get("TyreLife")) else None
                laps_data.append({
                    "lap": int(lap["LapNumber"]),
                    "time": round(float(lap["LapTimeSeconds"]), 3),
                    "compound": compound,
                    "tyreLife": tyre_life,
                })
            driver_laps[drv_code] = laps_data

        # Stint analysis per driver
        driver_stints = {}
        for drv_code in clean_laps["Driver"].unique():
            drv_laps = clean_laps[clean_laps["Driver"] == drv_code].sort_values("LapNumber")
            stints = []
            current_compound = None
            current_key = None
            stint_laps = []

            for _, lap in drv_laps.iterrows():
                compound = _compound(lap)
                # FastF1's Stint number separates two consecutive stints on
                # the same compound (e.g. Medium → pit → new Medium).
                stint_no = lap.get("Stint")
                key = (None if stint_no is None or pd.isna(stint_no) else int(stint_no), compound)
                if key != current_key:
                    if stint_laps and current_compound:
                        stints.append(_build_stint(stint_laps, current_compound))
                    current_compound = compound
                    current_key = key
                    stint_laps = []
                stint_laps.append(lap)

            if stint_laps and current_compound:
                stints.append(_build_stint(stint_laps, current_compound))

            driver_stints[drv_code] = stints

        # Fastest laps leaderboard
        fastest_laps = []
        if not clean_laps.empty:
            sorted_laps = clean_laps.sort_values("LapTimeSeconds").head(15)
            for idx, (_, lap) in enumerate(sorted_laps.iterrows()):
                fastest_laps.append({
                    "rank": idx + 1,
                    "driver": lap["Driver"],
                    "lap": int(lap["LapNumber"]),
                    "time": round(float(lap["LapTimeSeconds"]), 3),
                    "timeFormatted": _format_laptime(lap["LapTimeSeconds"]),
                    "compound": _compound(lap),
                })

        # Compound distribution
        compound_stats = {}
        for compound in clean_laps["Compound"].dropna().unique():
            comp_str = str(compound)
            comp_laps = clean_laps[clean_laps["Compound"] == compound]["LapTimeSeconds"]
            has = len(comp_laps) > 0
            compound_stats[comp_str] = {
                "count": int(len(comp_laps)),
                "avg": round(float(comp_laps.mean()), 3) if has else None,
                "min": round(float(comp_laps.min()), 3) if has else None,
                "max": round(float(comp_laps.max()), 3) if has else None,
                "median": round(float(comp_laps.median()), 3) if has else None,
                "color": COMPOUND_COLORS.get(comp_str, "#888888"),
            }

        last_lap = laps["LapNumber"].max()
        total_laps = int(last_lap) if pd.notna(last_lap) else None

        source = getattr(session, "data_source", "FastF1") + " lap timing"
        result = {
            "year": year,
            "round": round_num,
            "eventName": event_name,
            "totalLaps": total_laps,
            "drivers": all_drivers,
            "driverLaps": driver_laps,
            "driverStints": driver_stints,
            "fastestLaps": fastest_laps,
            "compoundStats": compound_stats,
            "compoundColors": COMPOUND_COLORS,
            "lapFilter": LAP_FILTER,
            "deletedLapsExcluded": deleted_count,
            "dataSource": source,
            "provenance": provenance(DataStatus.HISTORICAL, source),
        }

        _laptimes_cache.set(cache_key, result)
        save_cached_result(cache_key, result)
        return jsonify(result)

    except SessionNotCachedError:
        job_id = load_session_async(year, round_num)
        return jsonify({"job_id": job_id}), 202
    except Exception:
        log.exception("Lap-time analysis failed for %s round %s", year, round_num)
        return jsonify(unavailable_body("Lap times for this race are unavailable right now.", "FastF1")), 503


def _compound(lap):
    value = lap.get("Compound")
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip().lower() in {"", "nan", "none"}:
        return "UNKNOWN"
    return str(value).upper()


def _build_stint(laps_list, compound):
    """Build a stint summary from a list of lap rows."""
    times = [float(lap["LapTimeSeconds"]) for lap in laps_list if pd.notna(lap.get("LapTimeSeconds"))]
    lap_numbers = [int(lap["LapNumber"]) for lap in laps_list]

    avg_pace = round(float(np.mean(times)), 3) if times else None

    # Degradation slope (seconds per lap); None when too few laps to fit.
    degradation = None
    if len(times) >= 3 and min(lap_numbers) != max(lap_numbers):
        coeffs = np.polyfit(lap_numbers, times, 1)
        degradation = round(float(coeffs[0]), 4)

    return {
        "compound": compound,
        "startLap": min(lap_numbers) if lap_numbers else 0,
        "endLap": max(lap_numbers) if lap_numbers else 0,
        "laps": len(lap_numbers),
        "avgPace": avg_pace,
        "avgPaceFormatted": _format_laptime(avg_pace),
        "degradation": degradation,
        "color": COMPOUND_COLORS.get(compound, "#888888"),
    }


def _format_laptime(seconds):
    """Format lap time as M:SS.mmm"""
    if seconds is None or np.isnan(seconds) or seconds <= 0:
        return "--:--.---"
    mins = int(seconds // 60)
    secs = seconds % 60
    return f"{mins}:{secs:06.3f}"
