"""
Asynchronous session loading.

FastF1 downloads can take from a few seconds to several minutes on a cold
cache — far longer than a proxied HTTP request should stay open. Clients
start a background load, poll its status, then call the data endpoint.

    POST /api/session/load        {year, round, session, full}  → 202 {job_id}
    GET  /api/session/status/<id>                                → 200 {status, progress}
"""

import re

from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from services.fastf1_service import get_job_status, load_session_async
from services.validation import parse_bool, parse_round, parse_session_type, parse_year

async_bp = Blueprint("async", __name__, url_prefix="/api")

_JOB_ID_RE = re.compile(r"^\d{4}-\d{1,2}-[A-Z0-9]{1,3}-(light|full)$")


@async_bp.route("/session/load", methods=["POST", "GET"])
@limiter.limit(expensive_limit)
def session_load():
    data = (request.get_json(silent=True) or {}) if request.method == "POST" else request.args
    year = parse_year(data)
    round_num = parse_round(data)
    session_type = parse_session_type(data)
    full = parse_bool(data, "full", False)

    job_id = load_session_async(year, round_num, session_type, full)
    status = get_job_status(job_id) or {"job_id": job_id, "status": "pending", "progress": 0}
    return jsonify({**status, "message": "Session loading started."}), 202


@async_bp.get("/session/status/<job_id>")
def session_status(job_id):
    """
    200 with status pending|running|ready|error (the poll itself succeeded;
    a failed load is reported in the body, not as an HTTP 500), or 404 for
    an unknown job id.
    """
    if not _JOB_ID_RE.match(job_id or ""):
        return jsonify({"error": "Job not found."}), 404
    status_info = get_job_status(job_id)
    if not status_info:
        return jsonify({"error": "Job not found."}), 404
    return jsonify(status_info), 200
