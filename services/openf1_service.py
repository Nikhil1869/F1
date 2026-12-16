"""
OpenF1 service — REST client for schedule and classification data.

API docs: https://openf1.org/docs  ·  Base URL: https://api.openf1.org/v1

Contract notes (checked against the public docs, Nov 2026):
* Historical data from 2023 onwards is free and needs no authentication;
  real-time data during a session needs a paid account. This app only uses
  historical data.
* The docs (checked 2026-11-27) do not publish a numeric limit for free
  historical access. A shared, thread-safe throttle keeps requests inside a
  conservative, configurable budget (OPENF1_RATE_PER_SECOND /
  OPENF1_RATE_PER_MINUTE), and HTTP 429 / 5xx responses are retried a
  bounded number of times (OPENF1_MAX_RETRIES).
* ``meetings`` and ``sessions`` expose ``is_cancelled``; cancelled events are
  excluded from the calendar.
* ``session_result`` is the official classification (position, dnf, dns,
  dsq). It replaces the old heuristic of taking each driver's last
  ``/position`` sample, which mis-ordered retirements.

Failures return an empty list (never raise) and are never written to the
disk cache, so a transient outage cannot become a permanent empty page.
"""

import logging
from secrets import SystemRandom
import threading
import time
from collections import deque

import requests

from services import metrics

from config import (
    OPENF1_BASE_URL,
    OPENF1_MAX_CONNECT_RETRIES,
    OPENF1_MAX_RETRIES,
    OPENF1_RATE_PER_MINUTE,
    OPENF1_RATE_PER_SECOND,
    OPENF1_TIMEOUT,
)
from services.cache_service import (
    MemoryCache,
    TTL_SCHEDULE_CURRENT,
    get_cached_result,
    save_cached_result,
    ttl_for_season,
)

log = logging.getLogger(__name__)

SOURCE_NAME = "OpenF1"
MAX_RETRIES = OPENF1_MAX_RETRIES                  # HTTP 429 / 5xx: the server answered, worth waiting
MAX_CONNECT_RETRIES = OPENF1_MAX_CONNECT_RETRIES  # connection errors/timeouts: likely down, fail fast
_MEMORY_TTL = 300  # seconds

_mem = MemoryCache(max_entries=512, ttl=_MEMORY_TTL)
_http = requests.Session()
_http.headers.update({"User-Agent": "F1DataLab/1.0 (+unofficial fan project)"})


# ── Rate limiter (configurable; shared by all threads) ──────────────────
class _Throttle:
    def __init__(self, per_second=OPENF1_RATE_PER_SECOND, per_minute=OPENF1_RATE_PER_MINUTE):
        self.per_second = per_second
        self.per_minute = per_minute
        self._stamps = deque()
        self._lock = threading.Lock()

    def wait(self):
        while True:
            with self._lock:
                now = time.monotonic()
                while self._stamps and now - self._stamps[0] > 60:
                    self._stamps.popleft()
                last_second = sum(1 for t in self._stamps if now - t < 1)
                if len(self._stamps) < self.per_minute and last_second < self.per_second:
                    self._stamps.append(now)
                    return
                if len(self._stamps) >= self.per_minute:
                    delay = 60 - (now - self._stamps[0]) + 0.05
                else:
                    delay = 0.35
            time.sleep(min(max(delay, 0.05), 5))


_throttle = _Throttle()


def _sleep(seconds):
    time.sleep(seconds)


def _get(endpoint, params=None):
    """
    GET an OpenF1 endpoint. Returns parsed JSON (usually a list) or [] on
    any failure. Retries 429/5xx/timeouts with exponential backoff.
    """
    url = f"{OPENF1_BASE_URL}/{endpoint}"
    for attempt in range(MAX_RETRIES + 1):
        _throttle.wait()
        started = time.monotonic()
        try:
            resp = _http.get(url, params=params, timeout=OPENF1_TIMEOUT)
            metrics.provider_call("openf1", time.monotonic() - started, ok=resp.status_code < 400)
        except requests.RequestException as exc:
            metrics.provider_call("openf1", time.monotonic() - started, ok=False)
            log.warning("[OpenF1] %s failed (attempt %d): %s", endpoint, attempt + 1, type(exc).__name__)
            if attempt >= MAX_CONNECT_RETRIES:
                return []
            _sleep(1 + SystemRandom().random() * 0.25)
            continue

        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt >= MAX_RETRIES:
                log.warning("[OpenF1] %s gave HTTP %s after %d attempts", endpoint, resp.status_code, attempt + 1)
                return []
            retry_after = resp.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else 2 ** attempt
            except ValueError:
                delay = 2 ** attempt
            _sleep(max(0, min(delay, 10)) + SystemRandom().random() * 0.25)
            continue

        if resp.status_code == 404:
            return []
        if resp.status_code >= 400:
            log.warning("[OpenF1] %s returned HTTP %s", endpoint, resp.status_code)
            return []
        try:
            data = resp.json()
        except ValueError:
            log.warning("[OpenF1] %s returned invalid JSON", endpoint)
            return []
        # Every OpenF1 endpoint returns a JSON array. Anything else (e.g. an
        # error object) is treated as "no data" rather than parsed blindly.
        if not isinstance(data, list):
            log.warning("[OpenF1] %s returned %s instead of a list", endpoint, type(data).__name__)
            return []
        return [row for row in data if isinstance(row, dict)]
    return []


def _cached_fetch(cache_key, fetch, disk_ttl):
    """Memory → disk → network. Empty results are never cached."""
    hit = _mem.get(cache_key)
    if hit:
        return hit
    disk = get_cached_result(cache_key, max_age=disk_ttl)
    if disk:
        _mem.set(cache_key, disk)
        return disk
    data = fetch()
    if data:
        save_cached_result(cache_key, data)
        _mem.set(cache_key, data)
    return data


def clear_memory_cache():
    _mem.clear()


# ── Meetings & Sessions ─────────────────────────────────────────────────

def get_meetings(year: int):
    return _cached_fetch(
        f"openf1_meetings_{int(year)}",
        lambda: _get("meetings", {"year": int(year)}),
        _schedule_ttl(year),
    )


def get_sessions(meeting_key=None, year=None, session_type=None, session_name=None):
    params = {}
    if meeting_key:
        params["meeting_key"] = int(meeting_key)
    if year:
        params["year"] = int(year)
    if session_type:
        params["session_type"] = session_type
    if session_name:
        params["session_name"] = session_name
    key = "openf1_sessions_" + "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    return _cached_fetch(key, lambda: _get("sessions", params), _schedule_ttl(year))


def _schedule_ttl(year):
    ttl = ttl_for_season(year)
    return None if ttl is None else max(ttl, TTL_SCHEDULE_CURRENT)


# ── Drivers ──────────────────────────────────────────────────────────────

def get_drivers(session_key: int):
    """Drivers for a session, de-duplicated by driver_number."""
    if not session_key:
        return []

    def fetch():
        data = _get("drivers", {"session_key": int(session_key)})
        seen = {}
        for d in data or []:
            seen[d.get("driver_number")] = d
        return list(seen.values())

    return _cached_fetch(f"openf1_drivers_{int(session_key)}", fetch, None)


# ── Raw endpoints (not cached — used for small, specific lookups) ───────

def get_positions(session_key: int, driver_number=None):
    params = {"session_key": int(session_key)}
    if driver_number:
        params["driver_number"] = int(driver_number)
    return _get("position", params)


def get_laps(session_key: int, driver_number=None):
    params = {"session_key": int(session_key)}
    if driver_number:
        params["driver_number"] = int(driver_number)
    return _get("laps", params)


def get_stints(session_key: int, driver_number=None):
    params = {"session_key": int(session_key)}
    if driver_number:
        params["driver_number"] = int(driver_number)
    return _get("stints", params)


def get_race_control(session_key: int):
    return _get("race_control", {"session_key": int(session_key)})


def get_weather(session_key: int):
    if not session_key:
        return []
    return _cached_fetch(
        f"openf1_weather_{int(session_key)}",
        lambda: _get("weather", {"session_key": int(session_key)}),
        None,
    )


def get_session_result(session_key: int):
    """Official classification rows for a session (empty if not published)."""
    if not session_key:
        return []
    return _get("session_result", {"session_key": int(session_key)})


# ── Schedule helper ──────────────────────────────────────────────────────

def _is_cancelled(item):
    return bool(item.get("is_cancelled"))


def get_event_schedule(year: int):
    """
    Build the season schedule from two requests (meetings + race sessions).

    Returns a list of dicts sorted by date:
        round, name, country, date, meeting_key, session_key,
        raceStartUtc, gmtOffset

    The previous implementation issued one ``sessions`` request per meeting
    (~25 requests in a burst), which exceeded the free-tier limit and cached
    ``session_key: None`` for races that 429'd.
    """
    year = int(year)

    def fetch():
        meetings = _get("meetings", {"year": year})
        if not meetings:
            return []
        race_sessions = _get("sessions", {"year": year, "session_name": "Race"}) or []
        race_by_meeting = {
            s.get("meeting_key"): s for s in race_sessions if not _is_cancelled(s)
        }

        events = []
        for m in sorted(meetings, key=lambda item: item.get("date_start") or ""):
            name = m.get("meeting_name", "") or ""
            lowered = name.lower()
            if "test" in lowered or "pre-season" in lowered or _is_cancelled(m):
                continue
            race = race_by_meeting.get(m.get("meeting_key"))
            events.append({
                "round": len(events) + 1,
                "name": name,
                "country": m.get("country_name", ""),
                "date": (race or m).get("date_start", "")[:10] if (race or m).get("date_start") else "",
                "meeting_key": m.get("meeting_key"),
                "session_key": race.get("session_key") if race else None,
                "raceStartUtc": race.get("date_start") if race else None,
                "gmtOffset": (race or m).get("gmt_offset"),
            })
        return events

    return _cached_fetch(f"openf1_schedule_{year}", fetch, _schedule_ttl(year))


# ── Race results (aggregate) ─────────────────────────────────────────────

def _classification_rows(session_key):
    """
    Prefer the official ``session_result`` classification. Fall back to the
    last ``position`` sample per driver only if it is unavailable.
    """
    rows = get_session_result(session_key)
    parsed = []
    for row in rows or []:
        dn = row.get("driver_number")
        if dn is None:
            continue
        status = "DSQ" if row.get("dsq") else "DNS" if row.get("dns") else "DNF" if row.get("dnf") else "Finished"
        parsed.append({"driver_number": dn, "position": row.get("position"), "status": status})
    if parsed:
        return parsed, "session_result"

    final = {}
    for p in get_positions(session_key) or []:
        dn, pos = p.get("driver_number"), p.get("position")
        if dn is not None and pos is not None:
            final[dn] = pos
    return ([{"driver_number": dn, "position": pos, "status": "Unknown"} for dn, pos in final.items()],
            "position_fallback")


RESULTS_TTL_UNKNOWN_YEAR = 24 * 60 * 60


def get_race_results(session_key: int, year=None):
    """
    Normalised race results sorted by position. Unclassified drivers
    (position missing) are listed last with ``position: None``.

    ``year`` lets the cache keep finished seasons indefinitely while recent
    results (which can still change after stewards' decisions) expire.
    """
    if not session_key:
        return []

    def fetch():
        drivers = get_drivers(session_key)
        rows, method = _classification_rows(session_key)
        if not drivers or not rows:
            return []
        driver_map = {d.get("driver_number"): d for d in drivers}
        results = []
        for row in rows:
            info = driver_map.get(row["driver_number"], {})
            results.append({
                "position": row["position"],
                "driver": info.get("name_acronym") or "???",
                "team": info.get("team_name") or "Unknown",
                "full_name": info.get("full_name", ""),
                "driver_number": row["driver_number"],
                "status": row["status"],
                "classificationSource": method,
            })
        results.sort(key=lambda x: (x["position"] is None, x["position"] or 99))
        return results

    ttl = ttl_for_season(year) if year else RESULTS_TTL_UNKNOWN_YEAR
    return _cached_fetch(f"openf1_race_results_{int(session_key)}", fetch, ttl)
