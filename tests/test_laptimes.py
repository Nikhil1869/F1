import time

import pandas as pd
import pytest

from routes import laptimes_routes
from fastf1.exceptions import DataNotLoadedError
from services import fastf1_service
from tests.fakes import FakeSession, results_frame, telemetry_session


def test_filtered_laps_keep_race_distance_and_stint_slope(client, monkeypatch):
    laps = pd.DataFrame({
        "Driver": ["VER"] * 5,
        "LapNumber": [1, 2, 3, 4, 5],
        "LapTime": pd.to_timedelta([90, 91, 92, 93, 94], unit="s"),
        "Deleted": [False, True, False, False, True],
        "Stint": [1] * 5,
        "Compound": ["MEDIUM"] * 5,
    })
    session = FakeSession(results_frame([("VER", "Red Bull", 1, 1, 25, "Finished")]), laps)
    monkeypatch.setattr(laptimes_routes, "get_session", lambda *args, **kwargs: session)

    response = client.get("/api/laptimes/analysis?year=2024&round=1")
    assert response.status_code == 200
    data = response.get_json()
    assert [lap["lap"] for lap in data["driverLaps"]["VER"]] == [1, 3, 4]
    assert data["driverStints"]["VER"][0]["degradation"] == pytest.approx(1.0)
    assert data["totalLaps"] == 5


def test_cold_browser_request_loads_in_background_then_reuses_analysis(client, monkeypatch):
    calls = []

    def load(*args):
        calls.append(args)
        return telemetry_session()

    monkeypatch.setattr(fastf1_service, "_session_loader", load)
    url = "/api/laptimes/analysis?year=2024&round=1&async=true"
    response = client.get(url)
    assert response.status_code == 202
    job_id = response.get_json()["job_id"]
    deadline = time.monotonic() + 5
    while client.get(f"/api/session/status/{job_id}").get_json()["status"] != "ready":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert client.get(url).get_json()["fastestLaps"][0]["driver"] == "VER"
    fastf1_service.clear_memory_cache()
    laptimes_routes._laptimes_cache.clear()
    assert client.get(url).get_json()["provenance"]["status"] == "CACHED"
    assert calls == [(2024, 1, "R", "light")]


def test_missing_timing_is_not_cached_as_a_ready_session(client, monkeypatch):
    class ResultsOnly:
        results = results_frame([("VER", "Red Bull", 1, 1, 25, "Finished")])

        def load(self, **options):
            assert options["laps"] and options["messages"]

        @property
        def laps(self):
            raise DataNotLoadedError("Timing unavailable")

    monkeypatch.setattr(fastf1_service.fastf1, "get_session", lambda *args: ResultsOnly())
    response = client.get("/api/laptimes/analysis?year=2024&round=1")
    assert response.status_code == 503
    assert not fastf1_service.is_session_cached(2024, 1)


def test_timing_cache_does_not_replace_official_grid(client):
    from types import SimpleNamespace

    key = (2024, 5, "R")
    timing = SimpleNamespace(data_source="OpenF1")
    classification = SimpleNamespace(results=results_frame([("VER", "Red Bull", 1, 2, 25, "Finished")]))
    fastf1_service._cache_put((*key, "results"), classification)
    fastf1_service._cache_put((*key, "full"), timing)
    assert fastf1_service.get_cached_session(*key, level="light") is timing
    assert fastf1_service.get_cached_session(*key, level="results") is classification
