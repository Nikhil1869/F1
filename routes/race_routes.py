import logging
import math
import time
import warnings

import numpy as np
import pandas as pd
from flask import Blueprint, jsonify, request

from config import DEFAULT_YEAR
from extensions import expensive_limit, limiter
from services import fastf1_service, openf1_service
from services.validation import parse_driver_list, parse_round, parse_session_type, parse_year
from services.provenance import DataStatus, provenance

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

def _text_or_none(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


race_bp = Blueprint("race", __name__, url_prefix="/api/race")

TEAM_COLORS = {
    "Red Bull Racing": "#3671C6",
    "Ferrari": "#E8002D",
    "Mercedes": "#27F4D2",
    "McLaren": "#FF8000",
    "Aston Martin": "#229971",
    "Alpine": "#FF87BC",
    "Williams": "#64C4FF",
    "RB": "#6692FF",
    "Kick Sauber": "#52E252",
    "Haas F1 Team": "#B6BABD",
}


def _race_session_key(year, round_num):
    for event in openf1_service.get_event_schedule(year):
        if event.get("round") == round_num:
            return event
    return None


@race_bp.route("/overview")
def overview():
    year = parse_year(request.args, default=DEFAULT_YEAR)
    round_num = parse_round(request.args)

    event = _race_session_key(year, round_num)
    event_name = event.get("name") if event else f"Round {round_num}"
    country = event.get("country", "") if event else ""

    summary = {
        "year": year,
        "round": round_num,
        "eventName": event_name,
        "country": country,
        "winner": "N/A",
        "pole": "N/A",
        "fastestLap": "N/A",
        "gap": "N/A",
        "drivers": [],
        "source": "OpenF1",
    }

    try:
        if event and event.get("session_key"):
            results = openf1_service.get_race_results(event["session_key"], year=year)
            if results:
                podium = results[:3]
                summary["winner"] = podium[0]["driver"] if podium else "N/A"
                summary["drivers"] = results
                return jsonify(summary)

        session = fastf1_service.get_session(year, round_num, "R")
        results = session.results
        if not results.empty:
            ordered = results.assign(_p=pd.to_numeric(results["Position"], errors="coerce")).sort_values("_p")
            winner = ordered.iloc[0]
            summary["winner"] = winner.get("Abbreviation", "N/A")
            summary["gap"] = str(ordered.iloc[1].get("Time", "N/A")) if len(ordered) > 1 else "N/A"
            summary["drivers"] = [
                {
                    "position": int(row["Position"]) if pd.notna(row.get("Position")) else None,
                    # "1".."20" when classified, else R/D/E/W/F/N (retired, disqualified, ...)
                    "classifiedPosition": _text_or_none(row.get("ClassifiedPosition")),
                    "status": _text_or_none(row.get("Status")),
                    "driver": row.get("Abbreviation", "N/A"),
                    "team": row.get("TeamName", "Unknown"),
                }
                for _, row in ordered.iterrows()
            ]
        fastest = session.laps.pick_fastest()
        if fastest is not None:
            summary["fastestLap"] = fastest.get("Driver", "N/A")
        summary["source"] = getattr(session, "data_source", "FastF1")
        return jsonify(summary)
    except Exception:
        log.exception("Race overview failed for %s round %s", year, round_num)
        return jsonify({"error": "Race results are unavailable right now.", **summary}), 503


@race_bp.route("/comparison")
@limiter.limit(expensive_limit)
def comparison():
    year = parse_year(request.args, default=DEFAULT_YEAR)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args)
    drivers = parse_driver_list(request.args, "drivers", "VER,LEC")
    sample_rate = 8

    try:
        session = fastf1_service.get_session_full(year, round_num, session_type)
        traces = {}
        reference_time = None

        for drv in drivers:
            laps = session.laps.pick_drivers(drv)
            if laps.empty:
                continue
            lap = laps.pick_fastest()
            if lap is None:
                continue
            tel = lap.get_telemetry().add_distance()
            if tel.empty:
                continue
            tel = tel.iloc[::sample_rate].copy()
            t = tel["Time"].dt.total_seconds().tolist() if "Time" in tel else list(range(len(tel)))
            if reference_time is None:
                reference_time = t
            traces[drv] = {
                "distance": [round(float(x), 2) for x in tel["Distance"].tolist()],
                "time": [round(float(x), 3) for x in t],
                "speed": [int(x) for x in tel["Speed"].tolist()],
                "throttle": [round(float(x), 1) for x in tel["Throttle"].tolist()],
                "brake": [int(x) for x in tel["Brake"].astype(int).tolist()],
                "gear": [int(x) for x in tel["nGear"].fillna(0).astype(int).tolist()] if "nGear" in tel else [],
                "lap": int(lap.get("LapNumber", 0)),
                "lapTime": str(lap.get("LapTime", "")),
                "team": session.get_driver(drv).get("TeamName", "Unknown"),
                "teamColor": TEAM_COLORS.get(session.get_driver(drv).get("TeamName", ""), "#FFFFFF"),
            }

        if len(traces) < 2:
            return jsonify({"error": "Could not load comparison telemetry for selected drivers."}), 404

        reference_driver = next(iter(traces.keys()))
        ref_dist = traces[reference_driver]["distance"]
        ref_time = traces[reference_driver]["time"]
        delta = {}
        for drv, trace in traces.items():
            if drv == reference_driver:
                delta[drv] = [0 for _ in ref_dist]
                continue
            # Time of this driver at each reference distance (linear
            # interpolation), minus the reference driver's time there.
            # Previously an O(n²) nearest-point search.
            other_t = np.interp(ref_dist, trace["distance"], trace["time"])
            delta[drv] = [round(float(o - r), 3) for o, r in zip(other_t, ref_time)]

        return jsonify({
            "year": year,
            "round": round_num,
            "session": session_type,
            "drivers": list(traces.keys()),
            "referenceDriver": reference_driver,
            "traces": traces,
            "delta": delta,
            "sampleRate": sample_rate,
            "deltaNote": "Gap to the reference driver at the same lap distance, interpolated between samples.",
        })
    except Exception:
        log.exception("Race comparison failed for %s round %s", year, round_num)
        return jsonify({"error": "Comparison telemetry is unavailable right now."}), 503


@race_bp.route("/analysis")
@limiter.limit(expensive_limit)
def analysis():
    year = parse_year(request.args, default=DEFAULT_YEAR)
    round_num = parse_round(request.args)

    try:
        session = fastf1_service.get_session(year, round_num, "R")
        laps = session.laps.copy()
        clean = laps[laps["LapTime"].notna()].copy()
        clean["LapTimeSeconds"] = clean["LapTime"].dt.total_seconds()
        sectors = {}
        for drv in clean["Driver"].dropna().unique()[:8]:
            d_laps = clean[clean["Driver"] == drv]
            sectors[drv] = {
                "sector1": _median_seconds(d_laps, "Sector1Time"),
                "sector2": _median_seconds(d_laps, "Sector2Time"),
                "sector3": _median_seconds(d_laps, "Sector3Time"),
                "avgLap": round(float(d_laps["LapTimeSeconds"].median()), 3),
            }

        compounds = clean["Compound"].dropna().value_counts().to_dict() if "Compound" in clean else {}
        return jsonify({
            "year": year,
            "round": round_num,
            "eventName": session.event["EventName"] if session.event is not None else f"Round {round_num}",
            "sectorBreakdown": sectors,
            "compoundUsage": compounds,
            "totalLaps": int(clean["LapNumber"].max()) if not clean.empty else 0,
            "sampleNote": f"Median sector and lap times per driver from {getattr(session, 'data_source', 'FastF1')} race laps.",
        })
    except Exception:
        log.exception("Race analysis failed for %s round %s", year, round_num)
        return jsonify({"error": "Race analysis is unavailable right now."}), 503


def _median_seconds(laps, column):
    if column not in laps:
        return None
    value = laps[column].dt.total_seconds().median()
    return None if pd.isna(value) else round(float(value), 3)


@race_bp.route("/live/status")
def live_status():
    # This app has no live-timing feed (OpenF1 real-time data needs a paid
    # account). It used to report "live": true every Friday-Sunday, which
    # was a fake live indicator; it now always tells the truth.
    return jsonify({
        "live": False,
        "mode": "simulated",
        "message": "Live timing is not connected. The snapshot endpoint returns a labelled simulation.",
    })


@race_bp.route("/live/snapshot")
def live_snapshot():
    drivers = ["VER", "NOR", "LEC", "PIA", "SAI", "HAM", "RUS", "PER"]
    tick = int(time.time()) % 360
    rows = []
    for idx, drv in enumerate(drivers):
        angle = (tick * 0.03) + idx * (math.pi * 2 / len(drivers))
        rows.append({
            "position": idx + 1,
            "driver": drv,
            "gap": "Leader" if idx == 0 else f"+{round(idx * 1.7 + (tick % 7) * 0.08, 3)}s",
            "x": round(math.cos(angle), 3),
            "y": round(math.sin(angle), 3),
            "speed": 285 + ((tick + idx * 9) % 35),
        })
    return jsonify({
        "mode": "simulated",
        "isSimulation": True,
        "disclaimer": "Demo data generated by the server. Not real race positions.",
        "provenance": provenance(DataStatus.SIMULATED, "F1 Data Lab demo generator"),
        "updatedAt": int(time.time()),
        "leaderboard": rows,
    })
