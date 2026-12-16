"""Background session loading and the strategy endpoint that depends on it."""

import threading
import time
from datetime import timedelta


from services import fastf1_service
from tests.fakes import FakeLaps, FakeSession, results_frame


def _wait_for(client, job_id, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/session/status/{job_id}").get_json()
        if body["status"] in {"ready", "error"}:
            return body
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def _race_session():
    laps = FakeLaps([
        {"Driver": d, "LapNumber": n, "Stint": 1 if n <= 2 else 2,
         "Compound": "MEDIUM" if n <= 2 else "HARD", "TyreLife": n if n <= 2 else n - 2,
         "Team": t, "LapTime": timedelta(seconds=90 + n)}
        for d, t in (("VER", "Red Bull Racing"), ("NOR", "McLaren")) for n in (1, 2, 3, 4)
    ])
    results = results_frame([("NOR", "McLaren", 1, 2, 25, "Finished"),
                             ("VER", "Red Bull Racing", 2, 1, 18, "Finished")])
    return FakeSession(results, laps)


def test_load_then_status_then_strategy(client, monkeypatch):
    calls = []

    def loader(year, rnd, st, level):
        calls.append((year, rnd, st, level))
        return _race_session()

    monkeypatch.setattr(fastf1_service, "_session_loader", loader)

    # Not loaded yet → 409 (not a hanging request, not a 500)
    resp = client.get("/api/strategy?year=2024&round=5&session=R")
    assert resp.status_code == 409

    resp = client.post("/api/session/load", json={"year": 2024, "round": 5, "session": "R"})
    assert resp.status_code == 202
    job_id = resp.get_json()["job_id"]
    assert _wait_for(client, job_id)["status"] == "ready"

    resp = client.get("/api/strategy?year=2024&round=5&session=R")
    assert resp.status_code == 200
    body = resp.get_json()
    assert [d["driver"] for d in body["drivers"]] == ["NOR", "VER"]  # finishing order
    stints = body["drivers"][0]["stints"]
    assert [(s["compound"], s["start_lap"], s["end_lap"]) for s in stints] == [("MEDIUM", 1, 2), ("HARD", 3, 4)]
    assert calls == [(2024, 5, "R", "light")]


def test_duplicate_requests_share_one_download(client, monkeypatch):
    gate = threading.Event()
    calls = []

    def slow_loader(year, rnd, st, level):
        calls.append(1)
        gate.wait(2)
        return _race_session()

    monkeypatch.setattr(fastf1_service, "_session_loader", slow_loader)
    ids = {client.post("/api/session/load", json={"year": 2024, "round": 6}).get_json()["job_id"]
           for _ in range(5)}
    gate.set()
    assert len(ids) == 1
    _wait_for(client, ids.pop())
    assert len(calls) == 1


def test_full_session_satisfies_light_request(monkeypatch):
    calls = []
    monkeypatch.setattr(fastf1_service, "_session_loader",
                        lambda y, r, s, level: calls.append(level) or _race_session())
    fastf1_service.get_session_full(2024, 7, "R")
    fastf1_service.get_session(2024, 7, "R")
    fastf1_service.get_session_results(2024, 7, "R")
    assert calls == ["full"]


def test_failed_load_reports_error_without_details(client, monkeypatch):
    def broken(*a):
        raise RuntimeError("secret internal path /opt/x")

    monkeypatch.setattr(fastf1_service, "_session_loader", broken)
    job_id = client.post("/api/session/load", json={"year": 2024, "round": 8}).get_json()["job_id"]
    body = _wait_for(client, job_id)
    assert body["status"] == "error"
    assert "/opt/x" not in body["error"]


def test_job_queue_is_bounded(client, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(fastf1_service, "_session_loader", lambda *a: gate.wait(2) or _race_session())
    monkeypatch.setattr(fastf1_service, "MAX_PENDING_JOBS", 2)
    codes = [client.post("/api/session/load", json={"year": 2024, "round": r}).status_code
             for r in (10, 11, 12)]
    gate.set()
    assert codes == [202, 202, 503]


def test_session_memory_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(fastf1_service, "SESSION_CACHE_MAX", 2)
    monkeypatch.setattr(fastf1_service, "_session_loader", lambda *a: _race_session())
    for rnd in (1, 2, 3):
        fastf1_service.get_session(2023, rnd)
    assert not fastf1_service.is_session_cached(2023, 1)
    assert fastf1_service.is_session_cached(2023, 3)
