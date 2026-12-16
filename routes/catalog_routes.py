"""
Catalog endpoints that drive the dependent selectors in the UI
(season → Grand Prix → session → driver → lap).

    GET /api/seasons                                   supported seasons
    GET /api/events?year=                              Grand Prix + their sessions
    GET /api/session/drivers?year=&round=&session=     entry list of one session
    GET /api/session/laps?year=&round=&session=&driver=  one driver's laps

Options come from the provider's schedule and the session's own results, so
the UI never offers a session that did not happen or a driver who did not
take part.
"""

import logging
from datetime import timedelta

import pandas as pd
from flask import Blueprint, jsonify, request

from config import MIN_SUPPORTED_YEAR, current_season_year
from extensions import expensive_limit, limiter
from services import fastf1_service
from services.cache_service import MemoryCache
from services.provenance import DataStatus, provenance, unavailable_body, utc_now
from services.validation import parse_driver_code, parse_round, parse_session_type, parse_year

log = logging.getLogger(__name__)

catalog_bp = Blueprint("catalog", __name__, url_prefix="/api")

_events_cache = MemoryCache(max_entries=16, ttl=60 * 60)

# FastF1 schedule session names → identifiers accepted by the API.
SESSION_IDS = {
    "Practice 1": "FP1",
    "Practice 2": "FP2",
    "Practice 3": "FP3",
    "Qualifying": "Q",
    "Sprint": "S",
    "Sprint Qualifying": "SQ",
    "Sprint Shootout": "SS",
    "Race": "R",
}
# How long after its scheduled start a session is treated as finished.
SESSION_ALLOWANCE = {"R": timedelta(hours=3), "S": timedelta(hours=1, minutes=30)}
DEFAULT_ALLOWANCE = timedelta(hours=1, minutes=30)


def _utc(value):
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        return None
    return (ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")).to_pydatetime()


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _event_sessions(event, now):
    sessions = []
    for i in range(1, 6):
        name = event.get(f"Session{i}")
        if not isinstance(name, str) or not name or name not in SESSION_IDS:
            continue
        sid = SESSION_IDS[name]
        start = _utc(event.get(f"Session{i}DateUtc"))
        finished = bool(start and now >= start + SESSION_ALLOWANCE.get(sid, DEFAULT_ALLOWANCE))
        sessions.append({
            "id": sid,
            "name": name,
            "startUtc": _iso(start),
            "status": "completed" if finished else "upcoming",
            # FastF1 lap/telemetry data starts in 2018 and appears some time
            # after the session; "completed" means it *should* be available.
            "hasTelemetry": int(event.get("_year", 0)) >= MIN_SUPPORTED_YEAR,
        })
    return sessions


def build_events(year, schedule, now=None):
    now = now or utc_now()
    events = []
    for _, event in schedule.iterrows():
        if event.get("EventFormat") == "testing":
            continue
        row = dict(event)
        row["_year"] = year
        sessions = _event_sessions(row, now)
        events.append({
            "round": int(event["RoundNumber"]),
            "name": event["EventName"],
            "country": event.get("Country", ""),
            "location": event.get("Location", ""),
            "format": event.get("EventFormat", ""),
            "sessions": sessions,
            "completed": any(s["id"] == "R" and s["status"] == "completed" for s in sessions),
        })
    return events


@catalog_bp.get("/seasons")
def seasons():
    years = list(range(current_season_year(), MIN_SUPPORTED_YEAR - 1, -1))
    return jsonify({
        "seasons": years,
        "note": "Lap and telemetry data from FastF1 start in 2018; OpenF1 data starts in 2023.",
    })


@catalog_bp.get("/events")
def events():
    year = parse_year(request.args)
    cached = _events_cache.get(year)
    schedule = None
    if cached is None:
        try:
            schedule = fastf1_service.get_event_schedule(year)
        except Exception:
            log.exception("Schedule unavailable for %s", year)
            return jsonify(unavailable_body(f"The {year} schedule is unavailable right now.", "FastF1")), 503
        _events_cache.set(year, schedule)
    else:
        schedule = cached
    items = build_events(year, schedule)
    return jsonify({
        "year": year,
        "events": items,
        "provenance": provenance(DataStatus.HISTORICAL, "FastF1 event schedule",
                                 notes=["Session status is derived from the published schedule, not live timing."]),
    })


@catalog_bp.get("/session/drivers")
def session_drivers():
    year = parse_year(request.args)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args)
    try:
        session = fastf1_service.get_session_results(year, round_num, session_type)
    except Exception:
        log.warning("Entry list unavailable for %s/%s/%s", year, round_num, session_type, exc_info=True)
        return jsonify(unavailable_body(
            "The entry list for this session is not available. It may not have taken place yet.", "FastF1")), 503

    drivers = []
    for _, row in session.results.iterrows():
        code = row.get("Abbreviation")
        if not isinstance(code, str) or len(code) != 3:
            continue
        colour = str(row.get("TeamColor") or "").lstrip("#")
        position = pd.to_numeric(row.get("Position"), errors="coerce")
        drivers.append({
            "driver": code,
            "name": row.get("FullName") or code,
            "team": row.get("TeamName") or "Unknown",
            "teamColor": f"#{colour}" if len(colour) == 6 else None,
            "position": None if pd.isna(position) else int(position),
            # "1".."20" when classified, else R/D/E/W/F/N; None for practice/qualifying.
            "classifiedPosition": _classified(row.get("ClassifiedPosition")),
        })
    drivers.sort(key=lambda d: (d["position"] is None, d["position"] or 99, d["driver"]))
    return jsonify({
        "year": year, "round": round_num, "session": session_type, "drivers": drivers,
        "provenance": provenance(DataStatus.HISTORICAL, "FastF1"),
    })


def _classified(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


def _seconds(value):
    try:
        if value is None or pd.isna(value):
            return None
        return round(value.total_seconds(), 3)
    except (AttributeError, TypeError, ValueError):
        return None


def _flag(value):
    try:
        return bool(value) if not pd.isna(value) else False
    except (TypeError, ValueError):
        return False


@catalog_bp.get("/session/laps")
@limiter.limit(expensive_limit)
def session_laps():
    year = parse_year(request.args)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args)
    driver = parse_driver_code(request.args, "driver")
    try:
        session = fastf1_service.get_session(year, round_num, session_type)
    except Exception:
        log.warning("Laps unavailable for %s/%s/%s", year, round_num, session_type, exc_info=True)
        return jsonify(unavailable_body("Lap data for this session is not available right now.", "FastF1")), 503

    laps = session.laps.pick_drivers(driver)
    if laps.empty:
        return jsonify({"error": f"{driver} has no laps in this session."}), 404
    fastest = laps.pick_fastest()
    fastest_no = int(fastest["LapNumber"]) if fastest is not None and not pd.isna(fastest["LapNumber"]) else None

    rows = []
    for _, lap in laps.sort_values("LapNumber").iterrows():
        compound = lap.get("Compound")
        rows.append({
            "lap": int(lap["LapNumber"]),
            "lapTime": _seconds(lap.get("LapTime")),
            "compound": str(compound).upper() if isinstance(compound, str) and compound else "UNKNOWN",
            "pitIn": not pd.isna(lap.get("PitInTime")) if "PitInTime" in lap else False,
            "pitOut": not pd.isna(lap.get("PitOutTime")) if "PitOutTime" in lap else False,
            "deleted": _flag(lap.get("Deleted")),
            "accurate": _flag(lap.get("IsAccurate")),
            "fastest": int(lap["LapNumber"]) == fastest_no,
        })
    return jsonify({
        "year": year, "round": round_num, "session": session_type, "driver": driver,
        "fastestLap": fastest_no, "laps": rows,
        "provenance": provenance(DataStatus.HISTORICAL, getattr(session, "data_source", "FastF1")),
    })
