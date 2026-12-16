"""Selector catalog endpoints and the distance-aligned telemetry endpoint."""

from types import SimpleNamespace

import pandas as pd

from services import fastf1_service
from tests.fakes import telemetry_session, utc


def test_classification_uses_published_grid_without_live_timing(client, monkeypatch):
    row = {"driverCode": "VER", "number": 1, "constructorName": "Red Bull", "position": 1,
           "positionText": "1", "grid": 3, "points": 25, "status": "Finished",
           "givenName": "Max", "familyName": "Verstappen"}
    response = SimpleNamespace(content=[pd.DataFrame([row])],
                               description=pd.DataFrame([{"raceName": "Test Grand Prix"}]))
    monkeypatch.delenv("F1_USERNAME", raising=False)
    monkeypatch.setattr(fastf1_service.Ergast, "get_race_results", lambda self, **kw: response)
    session = fastf1_service.get_session_results(2024, 1, "R")
    assert session.event["EventName"] == "Test Grand Prix"
    result = session.results.iloc[0]
    assert (result.Abbreviation, result.Position, result.GridPosition, result.Points) == ("VER", 1, 3, 25)


def test_seasons_listed_newest_first(client):
    body = client.get("/api/seasons").get_json()
    assert body["seasons"][0] >= 2026 and body["seasons"][-1] == 2018


def test_events_list_sessions_with_status(client, fake_f1, monkeypatch):
    from routes import catalog_routes
    catalog_routes._events_cache.clear()
    body = client.get("/api/events?year=2024").get_json()
    alpha, beta = body["events"]
    assert [s["id"] for s in alpha["sessions"]] == ["FP1", "FP2", "FP3", "Q", "R"]
    assert [s["id"] for s in beta["sessions"]] == ["FP1", "SQ", "S", "Q", "R"]
    assert alpha["sessions"][-1]["startUtc"] == "2024-03-02T15:00:00Z"
    assert all(s["status"] == "completed" for s in alpha["sessions"])
    assert body["provenance"]["status"] == "HISTORICAL"


def test_event_session_status_uses_the_clock(fake_f1):
    from routes.catalog_routes import build_events
    schedule = fake_f1.schedule(2026)
    events = build_events(2026, schedule, now=utc(2026, 3, 1, 14, 0))
    statuses = {s["id"]: s["status"] for s in events[0]["sessions"]}
    assert statuses == {"FP1": "completed", "FP2": "completed", "FP3": "completed",
                        "Q": "upcoming", "R": "upcoming"}
    assert events[0]["completed"] is False


def test_events_unavailable_is_503(client, monkeypatch):
    from routes import catalog_routes
    catalog_routes._events_cache.clear()

    def down(year):
        raise RuntimeError("provider down")

    monkeypatch.setattr(fastf1_service, "get_event_schedule", down)
    resp = client.get("/api/events?year=2023")
    assert resp.status_code == 503
    assert resp.get_json()["provenance"]["status"] == "UNAVAILABLE"


def _install_session(monkeypatch):
    session = telemetry_session()
    monkeypatch.setattr(fastf1_service, "_session_loader", lambda *a: session)
    return session


def test_session_drivers_come_from_the_session(client, monkeypatch):
    _install_session(monkeypatch)
    body = client.get("/api/session/drivers?year=2024&round=1&session=Q").get_json()
    assert [(d["driver"], d["teamColor"], d["position"]) for d in body["drivers"]] == [
        ("VER", "#3671C6", 1), ("LEC", "#E8002D", 2)]


def test_session_laps_list(client, monkeypatch):
    _install_session(monkeypatch)
    body = client.get("/api/session/laps?year=2024&round=1&session=Q&driver=VER").get_json()
    assert body["fastestLap"] == 2
    assert [(l["lap"], l["lapTime"], l["fastest"]) for l in body["laps"]] == [(1, 90.0, False), (2, 88.0, True)]
    assert client.get("/api/session/laps?year=2024&round=1&session=Q&driver=HAM").status_code == 404


def test_telemetry_is_aligned_on_a_shared_distance_grid(client, monkeypatch):
    _install_session(monkeypatch)
    resp = client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    grid = body["distance"]
    assert grid[0] == 0 and grid[1] == 10
    for code in ("VER", "LEC"):
        for channel in ("speed", "throttle", "brake", "gear", "rpm", "time"):
            assert len(body["drivers"][code][channel]) == len(grid)
    # Fastest laps chosen by default: VER lap 2 (88.0 s), LEC lap 2 (88.5 s)
    assert body["laps"]["VER"]["lap"] == 2 and body["laps"]["LEC"]["lap"] == 2
    # LEC's lap is 4,990 m long: no values invented beyond it
    assert body["drivers"]["LEC"]["speed"][-1] is None
    assert body["drivers"]["VER"]["speed"][-1] is not None
    # Same speed profile (-2 km/h offset) → difference is the offset, at every distance
    diffs = [a - b for a, b in zip(body["drivers"]["VER"]["speed"][:400], body["drivers"]["LEC"]["speed"][:400])
             if a is not None and b is not None]
    assert max(diffs) - min(diffs) < 0.5
    # Gear is a step channel: only whole gears
    assert set(v for v in body["drivers"]["VER"]["gear"] if v is not None) <= {6, 7}
    assert body["delta"][0] == 0 and body["delta"][300] > 0     # LEC slower
    assert body["alignment"]["method"] == "distance"
    assert body["units"]["speed"] == "km/h"
    assert body["provenance"]["status"] == "HISTORICAL"


def test_telemetry_specific_laps_and_same_driver_comparison(client, monkeypatch):
    _install_session(monkeypatch)
    body = client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&lap1=1&d2=VER&lap2=2").get_json()
    assert set(body["drivers"]) == {"VER L1", "VER L2"}
    assert body["delta"][-1] < 0      # lap 2 faster than lap 1


def test_telemetry_missing_lap_is_404_and_cache_reports_age(client, monkeypatch):
    _install_session(monkeypatch)
    assert client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&lap1=9&d2=LEC").status_code == 404
    assert client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&lap1=x&d2=LEC").status_code == 400
    client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC")
    again = client.get("/api/data/telemetry?year=2024&round=1&session=Q&d1=VER&d2=LEC").get_json()
    assert again["provenance"]["status"] == "CACHED"
    assert again["provenance"]["originalStatus"] == "HISTORICAL"
    assert again["provenance"]["cacheAgeSeconds"] >= 0
