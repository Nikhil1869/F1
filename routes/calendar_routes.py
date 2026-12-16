"""
GET /api/calendar/season — season calendar with podiums and the next race.

Statuses and the countdown are computed on every request from UTC race
start times (see ``DataProvider.get_calendar_data``). Only the underlying
schedule and per-race results are cached, so the page can no longer get
stuck showing an old "next race" or a frozen countdown.
"""

import logging

from flask import Blueprint, jsonify, request

from services.data_provider import provider
from services.validation import parse_year
from services.provenance import unavailable_body

log = logging.getLogger(__name__)

calendar_bp = Blueprint("calendar", __name__, url_prefix="/api/calendar")


@calendar_bp.route("/season")
def season_calendar():
    year = parse_year(request.args, minimum=2018)
    try:
        result = provider.get_calendar_data(year)
    except Exception:
        log.exception("Calendar failed for %s", year)
        result = None
    if not result:
        return jsonify(unavailable_body(f"The {year} calendar is unavailable right now. Please try again later.",
                                        "OpenF1 / FastF1")), 503
    resp = jsonify(result)
    resp.headers["Cache-Control"] = "no-store"
    return resp
