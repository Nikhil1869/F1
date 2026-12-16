"""
FastF1 service — single place for ALL FastF1 API interactions.

No route file should ever ``import fastf1`` directly; they use this module.

Loading levels (cheapest first). A richer level always satisfies a request
for a cheaper one, so the same race is never downloaded twice:

* ``results`` — classification only (positions, grid, points, status).
  Enough for standings, head-to-head, calendar podiums and ML data prep.
* ``light``   — results + lap data (+ car telemetry for qualifying, used by
  the telemetry comparison page).
* ``full``    — everything: laps, telemetry, weather, race-control messages.
  Needed by the race replay.

Memory is bounded with an LRU of loaded sessions, concurrent requests for the
same session share one download, and the background job queue used by the
async loading endpoints has a fixed number of workers and a pending-job cap.
"""

import logging
import os
import threading
import time
import uuid
import warnings
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from types import SimpleNamespace

import fastf1
from fastf1.ergast import Ergast
import pandas as pd

from config import CACHE_DIR

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

LEVELS = ("results", "light", "full")
_LEVEL_RANK = {name: i for i, name in enumerate(LEVELS)}

SESSION_CACHE_MAX = int(os.getenv("F1LAB_SESSION_CACHE_MAX", "6"))
RESULTS_CACHE_MAX = int(os.getenv("F1LAB_RESULTS_CACHE_MAX", "64"))
MAX_LOAD_WORKERS = int(os.getenv("F1LAB_MAX_LOAD_WORKERS", "2"))
MAX_PENDING_JOBS = int(os.getenv("F1LAB_MAX_PENDING_JOBS", "6"))
JOB_RETENTION_SECONDS = 30 * 60
FAILED_JOB_RETRY_AFTER = 30
# A load still running after this long is reported as failed. Python threads
# cannot be killed; the HTTP timeouts below make sure the worker does finish.
JOB_TIMEOUT_SECONDS = int(os.getenv("F1LAB_JOB_TIMEOUT_SECONDS", "600"))
# FastF1 makes its live-timing requests without a timeout, so one stalled
# connection could hold a load worker forever. Applied to every FastF1 request.
PROVIDER_CONNECT_TIMEOUT = float(os.getenv("F1LAB_PROVIDER_CONNECT_TIMEOUT", "5"))
PROVIDER_READ_TIMEOUT = float(os.getenv("F1LAB_PROVIDER_READ_TIMEOUT", "30"))


class SessionNotCachedError(LookupError):
    """The session is not in memory and the caller asked not to load it."""


class JobQueueFullError(RuntimeError):
    """Too many background loads are already queued — try again later."""


class SessionDataUnavailable(RuntimeError):
    """
    FastF1 returned a session without classification data.

    FastF1 does not raise when its upstream sources fail: it logs a warning
    and returns a session whose ``results`` is empty. Treating that as a
    successful load made outages look like "nobody scored any points", and
    the empty standings were then cached.
    """


def _has_results(session):
    results = getattr(session, "results", None)
    if results is None or len(results) == 0:
        return False
    if "Abbreviation" in results.columns and results["Abbreviation"].dropna().empty:
        return False
    return True


# ── Cache initialisation ────────────────────────────────────────────────

_cache_initialised = False


def init_cache(cache_dir: str = None):
    """Enable FastF1 disk cache. Must be called once before any data load."""
    global _cache_initialised
    if _cache_initialised:
        return
    d = cache_dir or CACHE_DIR
    os.makedirs(d, exist_ok=True)
    fastf1.Cache.enable_cache(d)
    _install_request_timeout()
    _cache_initialised = True


def _install_request_timeout():
    """Give every FastF1 HTTP request a connect/read timeout and record it in metrics."""
    from fastf1 import req
    from services import metrics

    base = req._SessionWithRateLimiting
    if getattr(base, "_f1lab_timeout", False):
        return
    original_send = base.send

    def send(self, request, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = (PROVIDER_CONNECT_TIMEOUT, PROVIDER_READ_TIMEOUT)
        started = time.monotonic()
        try:
            response = original_send(self, request, **kwargs)
        except Exception:
            metrics.provider_call("fastf1", time.monotonic() - started, ok=False)
            raise
        from_cache = bool(getattr(response, "from_cache", False))
        metrics.provider_call("fastf1", time.monotonic() - started,
                              ok=response.status_code < 400, cached=from_cache)
        return response

    base.send = send
    base._f1lab_timeout = True


# ── Bounded, thread-safe session cache ──────────────────────────────────

_cache_lock = threading.Lock()
_heavy_cache = OrderedDict()    # (year, round, type, level) -> Session   (light/full)
_results_cache = OrderedDict()  # (year, round, type, "results") -> Session
_load_locks = {}


def _store_for(level):
    return _results_cache if level == "results" else _heavy_cache


def _cache_get(key):
    store = _store_for(key[3])
    with _cache_lock:
        session = store.get(key)
        if session is not None:
            store.move_to_end(key)
        return session


def _cache_put(key, session):
    store = _store_for(key[3])
    limit = RESULTS_CACHE_MAX if key[3] == "results" else SESSION_CACHE_MAX
    with _cache_lock:
        store[key] = session
        store.move_to_end(key)
        while len(store) > max(1, limit):
            evicted, _ = store.popitem(last=False)
            log.info("Evicted FastF1 session %s from memory", evicted)


def _lock_for(key):
    with _cache_lock:
        return _load_locks.setdefault(key, threading.Lock())


def clear_memory_cache():
    """Drop all in-memory sessions (used by tests and admin tooling)."""
    with _cache_lock:
        _heavy_cache.clear()
        _results_cache.clear()
        _load_locks.clear()


def _classification(year, round_num, session_type):
    """Read classification data without opening a live timing connection."""
    client = Ergast()
    fetch = {"R": client.get_race_results, "Q": client.get_qualifying_results,
             "S": client.get_sprint_results}[session_type]
    response = fetch(season=year, round=round_num)
    if not response.content or response.content[0].empty:
        return None
    results = response.content[0].rename(columns={
        "driverCode": "Abbreviation", "number": "DriverNumber", "constructorName": "TeamName",
        "position": "Position", "positionText": "ClassifiedPosition", "grid": "GridPosition",
        "status": "Status", "points": "Points", "laps": "Laps", "totalRaceTime": "Time",
    })
    results["FullName"] = results["givenName"] + " " + results["familyName"]
    return SimpleNamespace(results=results, event={"EventName": response.description.iloc[0]["raceName"]})


def prevent_terminal_prompts():
    """A CLI serving requests must never wait for interactive provider login."""
    import io
    import sys

    if sys.stdin is None or sys.stdin.isatty():
        sys.stdin = io.StringIO()


def _session_loader(year, round_num, session_type, level):
    """Download/parse one session. Isolated so tests can replace it."""
    if level == "results" and session_type in {"R", "Q", "S"} and not os.getenv("F1_USERNAME"):
        try:
            classification = _classification(year, round_num, session_type)
            if _has_results(classification):
                return classification
        except Exception:
            log.warning("Classification unavailable for %s/%s/%s", year, round_num, session_type, exc_info=True)
    if level != "results" and year >= 2023 and not os.getenv("F1_USERNAME"):
        from services.openf1_timing import load_timing
        try:
            historical = load_timing(year, round_num, session_type)
            if historical is not None:
                return historical
        except Exception:
            log.warning("OpenF1 timing unavailable for %s/%s/%s", year, round_num, session_type, exc_info=True)
    session = fastf1.get_session(year, round_num, session_type)
    if level == "results":
        session.load(laps=False, telemetry=False, weather=False, messages=False)
    elif level == "light":
        # FastF1 uses race-control messages to flag deleted lap times.
        session.load(laps=True, telemetry=(session_type == "Q"), weather=False, messages=True)
    else:
        session.load(laps=True, telemetry=True, weather=True, messages=True)
    # Session.load can return a classification even when all timing downloads
    # failed. Accessing laps raises DataNotLoadedError in that case.
    if level != "results" and session.laps.empty:
        raise SessionDataUnavailable("No lap timing for the requested session")
    return session


def get_cached_session(year, round_num, session_type="R", level="light"):
    """Return an in-memory session at ``level`` or richer, else None."""
    wanted = _LEVEL_RANK[level]
    for candidate in reversed(LEVELS):          # richest first
        if _LEVEL_RANK[candidate] < wanted:
            break
        session = _cache_get((int(year), int(round_num), session_type, candidate))
        # The timing adapter has finishing positions but no official starting
        # grid. Classification callers use the full results provider.
        if level == "results" and getattr(session, "data_source", None) == "OpenF1":
            continue
        if session is not None:
            return session
    return None


def is_session_cached(year, round_num, session_type="R", level="light"):
    return get_cached_session(year, round_num, session_type, level) is not None


def _get_session_at_level(year, round_num, session_type, level, load_if_missing=True):
    year, round_num = int(year), int(round_num)
    session = get_cached_session(year, round_num, session_type, level)
    if session is not None:
        return session
    if not load_if_missing:
        raise SessionNotCachedError(f"{year} round {round_num} {session_type} is not loaded yet")

    key = (year, round_num, session_type, level)
    with _lock_for(key):  # concurrent callers for the same session wait here
        session = get_cached_session(year, round_num, session_type, level)
        if session is not None:
            return session
        started = time.monotonic()
        session = _session_loader(year, round_num, session_type, level)
        if not _has_results(session):
            # Not cached, so the next request retries the provider.
            raise SessionDataUnavailable(f"No classification data for {key}")
        log.info("Loaded FastF1 %s in %.1fs", key, time.monotonic() - started)
        _cache_put(key, session)
        return session


def get_session(year, round_num, session_type="R", load_if_missing=True):
    """Results + laps (telemetry too for qualifying)."""
    return _get_session_at_level(year, round_num, session_type, "light", load_if_missing)


def get_session_full(year, round_num, session_type="R", load_if_missing=True):
    """Everything — telemetry, weather and race-control messages (replay)."""
    return _get_session_at_level(year, round_num, session_type, "full", load_if_missing)


def get_session_results(year, round_num, session_type="R", load_if_missing=True):
    """Classification only — far cheaper than laps or telemetry."""
    return _get_session_at_level(year, round_num, session_type, "results", load_if_missing)


def load_sessions_concurrent(year, round_nums, session_type="R", max_workers=4, results_only=False):
    """
    Load several sessions in parallel. Returns ``{round_num: session}``.

    Rounds that fail to load are logged and omitted; callers must treat a
    missing round as "data unavailable", never as "no points scored".
    """
    loader = get_session_results if results_only else get_session
    results = {}

    def _load(rnd):
        return rnd, loader(year, rnd, session_type)

    workers = max(1, min(max_workers, len(round_nums) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_load, rnd): rnd for rnd in round_nums}
        for future in as_completed(futures):
            rnd = futures[future]
            try:
                _, session = future.result()
                results[rnd] = session
            except Exception as exc:
                log.warning("Could not load %s round %s %s: %s", year, rnd, session_type, exc)
    return results


# ── Background (async) loading jobs ─────────────────────────────────────

_job_executor = ThreadPoolExecutor(max_workers=MAX_LOAD_WORKERS, thread_name_prefix="f1-load")
_jobs = OrderedDict()
_jobs_lock = threading.Lock()


def _job_id(year, round_num, session_type, level):
    return f"{int(year)}-{int(round_num)}-{session_type}-{level}"


def _set_job(job_id, **updates):
    with _jobs_lock:
        job = _jobs.setdefault(job_id, {})
        job.update(updates, updatedAt=time.time())
        return dict(job)


def _prune_jobs_locked():
    cutoff = time.time() - JOB_RETENTION_SECONDS
    for job_id in list(_jobs):
        job = _jobs[job_id]
        if job.get("status") in {"ready", "error"} and job.get("updatedAt", 0) < cutoff:
            del _jobs[job_id]


def _expire_stuck_jobs_locked(now=None):
    now = now or time.time()
    for job_id, job in _jobs.items():
        if job.get("status") == "running" and now - job.get("startedAt", now) > JOB_TIMEOUT_SECONDS:
            job.update(status="error", progress=100, updatedAt=now, timedOut=True,
                       error="Loading this session took too long and was stopped. Please retry later.")
            log.warning("job_timeout job=%s after=%ss", job_id, JOB_TIMEOUT_SECONDS)


def _run_job(job_id, year, round_num, session_type, level):
    from services import metrics

    started = time.time()
    _set_job(job_id, status="running", progress=10, startedAt=started)
    try:
        _get_session_at_level(year, round_num, session_type, level)
        _set_job(job_id, status="ready", progress=100, error=None, timedOut=False)
        metrics.job_finished("session_load", time.time() - started, ok=True)
    except Exception as exc:
        log.exception("Background load %s failed", job_id)
        metrics.job_finished("session_load", time.time() - started, ok=False, error=type(exc).__name__)
        _set_job(
            job_id,
            status="error",
            progress=100,
            error="The data provider could not supply this session. It may not have run yet, "
                  "or the provider may be temporarily unavailable.",
        )


def load_session_async(year, round_num, session_type="R", full=False):
    """
    Queue a background load and return its job id immediately.

    Job ids are deterministic, so repeated requests for the same session
    share one job instead of starting duplicate downloads.
    """
    level = "full" if full else "light"
    job_id = _job_id(year, round_num, session_type, level)

    if is_session_cached(year, round_num, session_type, level):
        _set_job(job_id, status="ready", progress=100, error=None,
                 year=int(year), round=int(round_num), session=session_type, level=level)
        return job_id

    with _jobs_lock:
        _expire_stuck_jobs_locked()
        _prune_jobs_locked()
        job = _jobs.get(job_id)
        if job and job.get("status") in {"pending", "running"}:
            return job_id
        if job and job.get("status") == "error" and time.time() - job.get("updatedAt", 0) < FAILED_JOB_RETRY_AFTER:
            return job_id
        active = sum(1 for j in _jobs.values() if j.get("status") in {"pending", "running"})
        if active >= MAX_PENDING_JOBS:
            raise JobQueueFullError("Too many sessions are loading right now. Please retry shortly.")
        _jobs[job_id] = {
            "status": "pending", "progress": 0, "error": None,
            "year": int(year), "round": int(round_num), "session": session_type,
            "level": level, "createdAt": time.time(), "updatedAt": time.time(),
            "nonce": uuid.uuid4().hex[:8],
        }

    _job_executor.submit(_run_job, job_id, year, round_num, session_type, level)
    return job_id


def get_job_status(job_id):
    """Public view of a job, or None if unknown."""
    with _jobs_lock:
        _expire_stuck_jobs_locked()
        job = _jobs.get(job_id)
        if not job:
            return None
        return {
            "job_id": job_id,
            "status": job.get("status"),
            "progress": job.get("progress", 0),
            "error": job.get("error"),
            "year": job.get("year"),
            "round": job.get("round"),
            "session": job.get("session"),
        }


def job_counts():
    """Number of jobs per status (for /api/ready and /api/metrics)."""
    with _jobs_lock:
        _expire_stuck_jobs_locked()
        counts = {}
        for job in _jobs.values():
            counts[job.get("status")] = counts.get(job.get("status"), 0) + 1
        return {"workers": MAX_LOAD_WORKERS, "maxPending": MAX_PENDING_JOBS, "byStatus": counts}


def reset_jobs():
    """Forget all job records (tests only)."""
    with _jobs_lock:
        _jobs.clear()


# ── Schedule helpers ────────────────────────────────────────────────────

def get_event_schedule(year):
    """Return the raw FastF1 EventSchedule DataFrame for a year."""
    return fastf1.get_event_schedule(year)


def is_sprint_weekend(event):
    """True for any sprint format (2021-22 'sprint', 2023 'sprint_shootout', 2024+ 'sprint_qualifying')."""
    return "sprint" in str(event.get("EventFormat", "")).lower()


def get_completed_events(year):
    """Completed (non-testing, past-date) events as a list of rows."""
    schedule = get_event_schedule(year)
    now = pd.Timestamp.now()
    return [
        event for _, event in schedule.iterrows()
        if event["EventFormat"] != "testing" and event["EventDate"] <= now
    ]


def get_all_race_events(year):
    """All non-testing events (completed + upcoming)."""
    schedule = get_event_schedule(year)
    return [event for _, event in schedule.iterrows() if event["EventFormat"] != "testing"]


def _normalise_replay_session_key(session_key, round_num=None, session_type="R"):
    """
    Convert the replay session key used by routes into FastF1 arguments.

    Accepted forms:
        (year, round_num)
        (year, round_num, session_type)
        {"year": 2024, "round": 1, "session": "R"}
        year, round_num, session_type positional arguments
    """
    if isinstance(session_key, dict):
        year = session_key.get("year")
        round_value = session_key.get("round") or session_key.get("round_num")
        session_value = session_key.get("session") or session_key.get("session_type") or session_type
    elif isinstance(session_key, (tuple, list)):
        if len(session_key) < 2:
            raise ValueError("Replay session key must include year and round")
        year = session_key[0]
        round_value = session_key[1]
        session_value = session_key[2] if len(session_key) > 2 else session_type
    else:
        year = session_key
        round_value = round_num
        session_value = session_type

    if year is None or round_value is None:
        raise ValueError("FastF1 replay telemetry requires year and round")

    return int(year), int(round_value), str(session_value or "R")


def get_sampled_telemetry(session_key, round_num=None, session_type="R", sample_rate=5):
    """Load a full replay session and return it with the sampling rate to apply."""
    year, round_value, session_value = _normalise_replay_session_key(
        session_key, round_num, session_type
    )
    sample_rate = max(1, int(sample_rate or 1))
    session = get_session_full(year, round_value, session_value)
    return session, sample_rate
