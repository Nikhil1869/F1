"""OpenF1 client: request budget, retries, cancellations, classification."""

from services import openf1_service
from services.cache_service import get_cached_result


class _Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        return self._payload


def _router(monkeypatch, routes):
    """routes: {endpoint: [responses...]} consumed in order."""
    calls = []

    def fake_get(url, params=None, timeout=None):
        endpoint = url.rsplit("/", 1)[-1]
        calls.append((endpoint, dict(params or {}), timeout))
        queue = routes[endpoint]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(openf1_service._http, "get", fake_get)
    return calls


MEETINGS = [
    {"meeting_key": 1, "meeting_name": "Pre-Season Testing", "date_start": "2024-02-21T07:00:00+00:00", "country_name": "Bahrain"},
    {"meeting_key": 2, "meeting_name": "Bahrain Grand Prix", "date_start": "2024-02-29T11:30:00+00:00", "country_name": "Bahrain"},
    {"meeting_key": 3, "meeting_name": "Cancelled Grand Prix", "date_start": "2024-04-10T11:30:00+00:00", "country_name": "Nowhere", "is_cancelled": True},
    {"meeting_key": 4, "meeting_name": "Saudi Arabian Grand Prix", "date_start": "2024-03-07T13:30:00+00:00", "country_name": "Saudi Arabia"},
]
RACES = [
    {"meeting_key": 2, "session_key": 9472, "date_start": "2024-03-02T15:00:00+00:00", "gmt_offset": "03:00:00"},
    {"meeting_key": 4, "session_key": 9480, "date_start": "2024-03-09T17:00:00+00:00", "gmt_offset": "03:00:00"},
]


def test_schedule_uses_two_requests_and_skips_tests_and_cancellations(flask_app, monkeypatch):
    calls = _router(monkeypatch, {"meetings": [_Resp(200, MEETINGS)], "sessions": [_Resp(200, RACES)]})
    events = openf1_service.get_event_schedule(2024)
    assert [e["name"] for e in events] == ["Bahrain Grand Prix", "Saudi Arabian Grand Prix"]
    assert [e["round"] for e in events] == [1, 2]
    assert events[0]["session_key"] == 9472
    assert events[0]["raceStartUtc"] == "2024-03-02T15:00:00+00:00"
    assert [c[0] for c in calls] == ["meetings", "sessions"]
    assert calls[1][1] == {"year": 2024, "session_name": "Race"}
    assert all(c[2] for c in calls), "every request must have a timeout"


def test_retries_on_429_then_succeeds(flask_app, monkeypatch):
    calls = _router(monkeypatch, {"weather": [_Resp(429, headers={"Retry-After": "1"}),
                                              _Resp(503), _Resp(200, [{"rainfall": 1}])]})
    assert openf1_service.get_weather(1234) == [{"rainfall": 1}]
    assert len(calls) == 3


def test_gives_up_after_bounded_retries_and_caches_nothing(flask_app, monkeypatch):
    calls = _router(monkeypatch, {"meetings": [_Resp(429)]})
    assert openf1_service.get_meetings(2024) == []
    assert len(calls) == openf1_service.MAX_RETRIES + 1
    assert get_cached_result("openf1_meetings_2024") is None


def test_race_results_use_official_classification(flask_app, monkeypatch):
    drivers = [{"driver_number": 1, "name_acronym": "VER", "team_name": "Red Bull Racing"},
               {"driver_number": 16, "name_acronym": "LEC", "team_name": "Ferrari"},
               {"driver_number": 44, "name_acronym": "HAM", "team_name": "Mercedes"}]
    result = [{"driver_number": 44, "position": None, "dnf": True},
              {"driver_number": 16, "position": 2},
              {"driver_number": 1, "position": 1}]
    _router(monkeypatch, {"drivers": [_Resp(200, drivers)], "session_result": [_Resp(200, result)]})
    rows = openf1_service.get_race_results(9472, year=2024)
    assert [(r["driver"], r["position"], r["status"]) for r in rows] == [
        ("VER", 1, "Finished"), ("LEC", 2, "Finished"), ("HAM", None, "DNF")]
    assert rows[0]["classificationSource"] == "session_result"


def test_throttle_enforces_per_second_budget(monkeypatch):
    clock = [0.0]
    sleeps = []
    monkeypatch.setattr(openf1_service.time, "monotonic", lambda: clock[0])

    def fake_sleep(s):
        sleeps.append(s)
        clock[0] += s

    monkeypatch.setattr(openf1_service.time, "sleep", fake_sleep)
    throttle = openf1_service._Throttle(per_second=3, per_minute=30)
    for _ in range(4):
        throttle.wait()
    assert sleeps, "the 4th request inside one second must wait"


def test_connection_errors_fail_fast(flask_app, monkeypatch):
    import requests as _requests
    calls = []

    def down(url, params=None, timeout=None):
        calls.append(url)
        raise _requests.ConnectionError("unreachable")

    monkeypatch.setattr(openf1_service._http, "get", down)
    assert openf1_service.get_meetings(2024) == []
    assert len(calls) == openf1_service.MAX_CONNECT_RETRIES + 1
