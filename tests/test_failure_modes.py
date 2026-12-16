"""
Provider failure simulation (Phase 3). Each test names the failure it
simulates; docs/LIVE_DATA_VALIDATION.md lists them with their outcomes.
The rule throughout: fail visibly now, recover later, never cache bad data.
"""

import json
import os

import pandas as pd
import pytest
import requests

from services import cache_service, fastf1_service, openf1_service
from services.cache_service import get_cached_result
from tests.fakes import FakeSession, TELEMETRY, telemetry_session


class _Resp:
    def __init__(self, status, payload=None, raise_json=False):
        self.status_code = status
        self._payload = payload
        self._raise = raise_json
        self.headers = {}

    def json(self):
        if self._raise:
            raise ValueError("bad json")
        return self._payload


def _openf1(monkeypatch, responder):
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append(url)
        return responder(len(calls))

    monkeypatch.setattr(openf1_service._http, "get", fake_get)
    return calls


# 1. Provider timeout --------------------------------------------------------
def test_openf1_timeout_returns_empty_and_caches_nothing(flask_app, monkeypatch):
    def raise_timeout(n):
        raise requests.Timeout("read timeout")
    calls = _openf1(monkeypatch, raise_timeout)
    assert openf1_service.get_meetings(2024) == []
    assert len(calls) == openf1_service.MAX_CONNECT_RETRIES + 1
    assert get_cached_result("openf1_meetings_2024") is None


def test_fastf1_timeout_gives_503_then_recovers(client, fake_f1, no_openf1):
    fake_f1.fail.add((1, "R"))
    assert client.get("/api/data/team-points?year=2024&round=1").status_code == 503
    fake_f1.fail.clear()
    assert client.get("/api/data/team-points?year=2024&round=1").status_code == 200


# 2-3. HTTP 429 and 503 ------------------------------------------------------
@pytest.mark.parametrize("status", [429, 503])
def test_openf1_rate_limit_or_outage_recovers_after_retry(flask_app, monkeypatch, status):
    calls = _openf1(monkeypatch, lambda n: _Resp(status) if n == 1 else _Resp(200, [{"meeting_key": 1}]))
    assert openf1_service.get_meetings(2023) == [{"meeting_key": 1}]
    assert len(calls) == 2


@pytest.mark.parametrize("status", [429, 503])
def test_openf1_persistent_429_or_503_is_not_cached(flask_app, monkeypatch, status):
    _openf1(monkeypatch, lambda n: _Resp(status))
    assert openf1_service.get_meetings(2022) == []
    assert get_cached_result("openf1_meetings_2022") is None


# 4. Missing race results ----------------------------------------------------
def test_missing_results_are_unavailable_not_zero_points(client, fake_f1, no_openf1):
    fake_f1.sessions[(1, "R")] = FakeSession(pd.DataFrame(columns=["Abbreviation", "TeamName", "Position", "Points"]))
    resp = client.get("/api/data/team-points?year=2024&round=1")
    assert resp.status_code == 503
    assert resp.get_json()["provenance"]["status"] == "UNAVAILABLE"
    assert get_cached_result("data_team_points_2024_1") is None


# 5. Missing telemetry -------------------------------------------------------
def test_missing_telemetry_for_a_lap_is_a_clean_503(client, monkeypatch):
    session = telemetry_session()
    monkeypatch.setattr(fastf1_service, "_session_loader", lambda *a: session)
    TELEMETRY.pop(("LEC", 2))
    resp = client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC")
    assert resp.status_code == 503
    assert "Traceback" not in resp.get_data(as_text=True)


# 6. Partial session availability --------------------------------------------
def test_partial_season_is_flagged_and_not_persisted(client, fake_f1):
    fake_f1.fail.add((2, "R"))
    body = client.get("/api/season/standings?year=2024").get_json()
    assert body["complete"] is False and body["missingSessions"] == ["2:R"]
    assert body["provenance"]["notes"]
    assert get_cached_result("standings_v2_2024") is None


# 7. Malformed response ------------------------------------------------------
@pytest.mark.parametrize("resp", [
    _Resp(200, raise_json=True),
    _Resp(200, {"detail": "Internal error"}),
    _Resp(200, [None, "x", 3]),
])
def test_malformed_openf1_payloads_are_treated_as_no_data(flask_app, monkeypatch, resp):
    _openf1(monkeypatch, lambda n: resp)
    assert openf1_service.get_meetings(2021) == []
    assert openf1_service.get_event_schedule(2021) == []


def test_malformed_rows_inside_a_list_do_not_crash_schedule(flask_app, monkeypatch):
    meetings = [{"meeting_key": 1}, {"meeting_name": "Odd GP", "date_start": "2024-05-01T10:00:00+00:00"}]
    _openf1(monkeypatch, lambda n: _Resp(200, meetings if n == 1 else []))
    events = openf1_service.get_event_schedule(2024)
    assert [e["name"] for e in events] == ["", "Odd GP"]


# 8. Empty provider response -------------------------------------------------
def test_empty_provider_response_is_not_cached(flask_app, monkeypatch):
    _openf1(monkeypatch, lambda n: _Resp(200, []))
    assert openf1_service.get_meetings(2020) == []
    assert get_cached_result("openf1_meetings_2020") is None


# 9. Cache corruption --------------------------------------------------------
def test_corrupt_api_cache_file_is_ignored_and_rebuilt(client, fake_f1, no_openf1):
    path = cache_service._cache_path("data_team_points_2024_1")
    with open(path, "w") as f:
        f.write('{"teams": [truncated')
    resp = client.get("/api/data/team-points?year=2024&round=1")
    assert resp.status_code == 200
    with open(path) as f:
        assert json.load(f)["drivers"]


def test_corrupt_replay_cache_file_is_ignored(flask_app):
    from routes import replay_routes
    path = replay_routes._cache_path(2024, 9, "R", 5)
    with open(path, "w") as f:
        f.write("not json")
    assert replay_routes._load_replay_cache(2024, 9, "R", 5) is None
    os.remove(path)


def test_replay_cache_from_older_schema_is_ignored(flask_app):
    from routes import replay_routes
    path = replay_routes._cache_path(2024, 10, "R", 5)
    with open(path, "w") as f:
        json.dump({"schemaVersion": 1, "frames": [{"t": 0}]}, f)
    assert replay_routes._load_replay_cache(2024, 10, "R", 5) is None
    os.remove(path)
