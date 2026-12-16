"""
Dashboard and telemetry-comparison data.

GET /api/data/team-points  — points scored per team/driver in one Grand Prix
                             (defaults to the latest completed race)
GET /api/data/telemetry    — fastest-lap speed/throttle/brake/gear/RPM traces
                             for two drivers in one session
"""

import logging
import warnings
from datetime import datetime, timezone

import pandas as pd
from flask import Blueprint, jsonify, request

from config import current_season_year
from extensions import expensive_limit, limiter
from services import openf1_service
from services.cache_service import MemoryCache, get_cached_result, save_cached_result, ttl_for_season
from services.fastf1_service import get_completed_events, get_session, get_session_full, get_session_results
from services.provenance import DataStatus, as_cached, provenance, unavailable_body
from services.telemetry_alignment import UNITS, align_traces, time_delta
from services.validation import (
    ValidationError,
    parse_choice,
    parse_driver_code,
    parse_round,
    parse_session_type,
    parse_year,
)

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

data_bp = Blueprint("data", __name__, url_prefix="/api/data")

_data_cache = MemoryCache(max_entries=128, ttl=15 * 60)

# Grand Prix points for P1-P10 (2010+). Only used for the OpenF1 fallback,
# which has no points field; it ignores fastest-lap bonuses and penalties.
POINTS_BY_POSITION = {1: 25, 2: 18, 3: 15, 4: 12, 5: 10, 6: 8, 7: 6, 8: 4, 9: 2, 10: 1}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _points_for_position(position):
    try:
        return POINTS_BY_POSITION.get(int(position), 0)
    except (TypeError, ValueError):
        return 0


def _latest_completed_round():
    """(year, round, name) of the most recent completed Grand Prix."""
    for year in (current_season_year(), current_season_year() - 1):
        try:
            events = get_completed_events(year)
        except Exception:
            log.warning("Schedule unavailable for %s", year, exc_info=True)
            continue
        if events:
            last = events[-1]
            return year, int(last["RoundNumber"]), last["EventName"]
    return None, None, None


def _team_points_from_fastf1(year, round_num):
    session = get_session_results(year, round_num, "R")
    results = session.results
    if results is None or results.empty:
        return None
    df = results[["Position", "Abbreviation", "TeamName", "Points"]].copy()
    df["Position"] = pd.to_numeric(df["Position"], errors="coerce")
    df["Points"] = pd.to_numeric(df["Points"], errors="coerce").fillna(0)
    teams = (df.groupby("TeamName")["Points"].sum().reset_index()
             .sort_values("Points", ascending=False))
    drivers = df.dropna(subset=["Position"]).sort_values("Position").head(10)
    return {
        "teams": teams.to_dict(orient="records"),
        "drivers": [
            {"Abbreviation": r["Abbreviation"], "TeamName": r["TeamName"],
             "Points": float(r["Points"]), "Position": int(r["Position"])}
            for _, r in drivers.iterrows()
        ],
        "race": session.event["EventName"] if session.event is not None else f"{year} Round {round_num}",
        "dataSource": "FastF1",
        "pointsMethod": "official",
        "provenance": provenance(DataStatus.HISTORICAL, "FastF1 classification"),
    }


def _team_points_from_openf1(year, round_num):
    events = openf1_service.get_event_schedule(year)
    event = next((ev for ev in events if ev.get("round") == round_num), None)
    if not event or not event.get("session_key"):
        return None
    results = openf1_service.get_race_results(event["session_key"], year=year)
    if not results:
        return None

    drivers, team_points = [], {}
    for row in results:
        driver, team, position = row.get("driver"), row.get("team") or "Unknown", row.get("position")
        if not driver:
            continue
        points = _points_for_position(position)
        team_points[team] = team_points.get(team, 0) + points
        if position is not None:
            drivers.append({"Abbreviation": driver, "TeamName": team, "Points": points, "Position": int(position)})

    drivers.sort(key=lambda item: item["Position"])
    return {
        "teams": [{"TeamName": t, "Points": p}
                  for t, p in sorted(team_points.items(), key=lambda item: item[1], reverse=True)],
        "drivers": drivers[:10],
        "race": event.get("name") or f"{year} Round {round_num}",
        "dataSource": "OpenF1",
        "pointsMethod": "estimated from finishing position (no fastest-lap bonus or penalties)",
        "provenance": provenance(DataStatus.ESTIMATED, "OpenF1 session_result",
                                 notes=["Points estimated from finishing position."]),
    }


@data_bp.route("/team-points")
def team_points():
    if "year" in request.args or "round" in request.args:
        year = parse_year(request.args, default=2024)
        round_num = parse_round(request.args)
        race_name = None
    else:
        year, round_num, race_name = _latest_completed_round()

    if not year or not round_num:
        return jsonify(unavailable_body("No completed race could be verified.", "FastF1")), 503
    cache_key = f"data_team_points_{year}_{round_num}"
    hit = _data_cache.get(cache_key)
    if hit:
        return jsonify(as_cached(hit))
    disk = get_cached_result(cache_key, max_age=ttl_for_season(year))
    if disk:
        _data_cache.set(cache_key, disk)
        return jsonify(as_cached(disk))

    result = None
    try:
        result = _team_points_from_fastf1(year, round_num)
    except Exception:
        log.warning("FastF1 results unavailable for %s round %s", year, round_num, exc_info=True)
    if not result or not result.get("drivers"):
        try:
            result = _team_points_from_openf1(year, round_num)
        except Exception:
            log.warning("OpenF1 results unavailable for %s round %s", year, round_num, exc_info=True)

    if not result or not result.get("drivers"):
        name = race_name or f"{year} round {round_num}"
        return jsonify(unavailable_body(f"Results for {name} are not available from the data providers yet.",
                                        "FastF1 / OpenF1")), 503

    result.update({"year": year, "round": round_num, "generatedAt": _now_iso()})
    from ml.predict import load_history
    try:
        history = load_history()
        if not history.empty:
            rounds = history[(history.year == year) & (history["round"] <= round_num)]
            totals = rounds.groupby("driver").points.sum(min_count=1).dropna().nlargest(3)
            if len(totals):
                result["gpLeaders"] = {"through": int(rounds["round"].max()),
                                       "points": {code: float(n) for code, n in totals.items()}}
    except (OSError, ValueError, KeyError) as exc:
        log.warning("Historical standings unavailable (%s)", type(exc).__name__)
    _data_cache.set(cache_key, result)
    save_cached_result(cache_key, result)
    return jsonify(result)


def _lap_for(session, code, lap_choice):
    laps = session.laps.pick_drivers(code)
    if laps.empty:
        return None, f"{code} has no laps in this session."
    if lap_choice == "fastest":
        lap = laps.pick_fastest()
        return (lap, None) if lap is not None else (None, f"{code} has no valid timed lap in this session.")
    match = laps[laps["LapNumber"] == lap_choice]
    if match.empty:
        return None, f"{code} has no lap {lap_choice} in this session."
    return match.iloc[0], None


def _raw_trace(lap):
    tel = lap.get_telemetry()
    if "Distance" not in tel.columns:
        tel = tel.add_distance()

    def col(name, transform=None):
        if name not in tel.columns:
            return [None] * len(tel)
        values = tel[name]
        return [transform(v) if transform else v for v in values.tolist()]

    def seconds(v):
        try:
            return v.total_seconds()
        except AttributeError:
            return None

    return {
        "distance": col("Distance"),
        "speed": col("Speed"),
        "throttle": col("Throttle"),
        "brake": col("Brake", lambda v: None if v is None else int(bool(v))),
        "gear": col("nGear"),
        "rpm": col("RPM"),
        "drs": col("DRS"),
        "time": col("Time", seconds),
    }


def _parse_lap(args, name):
    raw = str(args.get(name, "fastest") or "fastest").strip().lower()
    if raw == "fastest":
        return "fastest"
    try:
        lap = int(raw)
    except ValueError:
        raise ValidationError(f"'{name}' must be 'fastest' or a lap number.", name)
    if not 1 <= lap <= 100:
        raise ValidationError(f"'{name}' must be between 1 and 100.", name)
    return lap


@data_bp.route("/telemetry")
@limiter.limit(expensive_limit)
def telemetry():
    """
    Two drivers' laps aligned on a shared distance grid.

    Query: year, round, session (default Q), d1, d2, lap1/lap2 ("fastest" or
    a lap number), resolution ("preview" = 10 m grid, "full" = 5 m grid).
    """
    year = parse_year(request.args, default=2024)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args, default="Q")
    d1 = parse_driver_code(request.args, "d1", "VER")
    d2 = parse_driver_code(request.args, "d2", "LEC")
    lap1 = _parse_lap(request.args, "lap1")
    lap2 = _parse_lap(request.args, "lap2")
    if d1 == d2 and lap1 == lap2:
        raise ValidationError("Choose two different drivers or two different laps.", "d2")
    resolution = parse_choice(request.args, "resolution", "preview", {"preview", "full"})
    step = 10.0 if resolution == "preview" else 5.0

    cache_key = f"data_telemetry_v3_{year}_{round_num}_{session_type}_{d1}_{lap1}_{d2}_{lap2}_{resolution}"
    hit = _data_cache.get(cache_key)
    if hit:
        return jsonify(as_cached(hit))
    disk = get_cached_result(cache_key, max_age=ttl_for_season(year))
    if disk:
        _data_cache.set(cache_key, disk)
        return jsonify(as_cached(disk))

    try:
        # Qualifying "light" loads already include car telemetry; other
        # sessions need the full load to read per-lap telemetry.
        session = (get_session(year, round_num, session_type) if session_type == "Q"
                   else get_session_full(year, round_num, session_type))
    except Exception:
        log.exception("Telemetry session unavailable %s %s %s", year, round_num, session_type)
        return jsonify(unavailable_body("Telemetry for this session is unavailable right now.", "FastF1")), 503

    try:
        picks = {}
        for key, code, choice in (("a", d1, lap1), ("b", d2, lap2)):
            lap, err = _lap_for(session, code, choice)
            if err:
                return jsonify({"error": err}), 404
            picks[key] = (code, lap)

        labels = {k: (code if d1 != d2 else f"{code} L{int(lap['LapNumber'])}") for k, (code, lap) in picks.items()}
        raw = {labels[k]: _raw_trace(lap) for k, (code, lap) in picks.items()}
        aligned = align_traces(raw, step=step)
        ref, other = labels["a"], labels["b"]
        delta = time_delta(aligned, ref, other)
        first = next((v for v in delta if v is not None), None)
        if first is not None:
            delta = [None if v is None else round(v - first, 3) for v in delta]

        event_name = session.event["EventName"] if session.event is not None else f"Round {round_num}"
        laps_meta = {}
        for k, (code, lap) in picks.items():
            lt = lap.get("LapTime")
            diag = aligned["diagnostics"].get(labels[k], {})
            laps_meta[labels[k]] = {
                "driver": code,
                "lap": int(lap["LapNumber"]),
                "lapTime": None if pd.isna(lt) else round(lt.total_seconds(), 3),
                "lapTimeFormatted": None if pd.isna(lt) else _fmt_lap(lt.total_seconds()),
                "compound": str(lap.get("Compound")).upper() if isinstance(lap.get("Compound"), str) else "UNKNOWN",
                "measuredLength": diag.get("endDistance"),
            }

        result = {
            "year": year,
            "round": round_num,
            "sessionType": session_type,
            "session": f"{year} {event_name} ({session_type})",
            "resolution": resolution,
            "reference": ref,
            "compare": other,
            "laps": laps_meta,
            "distance": aligned["distance"],
            "drivers": aligned["drivers"],
            "delta": delta,
            "alignment": {
                "method": "distance",
                "gridStepMeters": step,
                "explanation": "Both laps are resampled onto the same distance grid (metres from the start of "
                               "the lap), so values are compared at the same point on track — not at the same "
                               "moment in time. Gaps in the data are left empty rather than filled.",
                "diagnostics": aligned["diagnostics"],
                "limitations": [
                    "Distance is computed by integrating speed, so each lap's measured length differs "
                    "slightly (usually by metres); features can be offset by a similar amount.",
                    "Brake is recorded as on/off, not pressure.",
                ],
            },
            "deltaNote": f"Time {other} is behind {ref} at the same distance (positive = slower), "
                         "set to 0 at the first common point.",
            "units": UNITS,
            "provenance": provenance(DataStatus.HISTORICAL, getattr(session, "data_source", "FastF1") + " car + position telemetry",
                                     notes=["Values between samples are interpolated along the lap distance."]),
        }
    except Exception:
        log.exception("Telemetry alignment failed for %s %s %s %s/%s", year, round_num, session_type, d1, d2)
        return jsonify(unavailable_body("Telemetry for these laps could not be processed.", "FastF1")), 503

    _data_cache.set(cache_key, result)
    save_cached_result(cache_key, result)
    return jsonify(result)


def _fmt_lap(seconds):
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:06.3f}"
