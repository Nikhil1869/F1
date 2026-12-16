"""Replay frame building: cumulative distance and running order."""

from datetime import timedelta

import numpy as np
import pandas as pd

from routes import replay_routes

LAP_LENGTH = 5000.0


class _Lap:
    def __init__(self, number, start_s, compound="SOFT", life=1):
        self.LapNumber = number
        self.Compound = compound
        self.TyreLife = life
        self._start = start_s

    def get_telemetry(self):
        n = 11
        dist = np.linspace(0, LAP_LENGTH, n)
        times = [timedelta(seconds=self._start + i * 9) for i in range(n)]
        return pd.DataFrame({
            "SessionTime": pd.to_timedelta(times), "Distance": dist,
            "X": dist, "Y": dist * 0, "Speed": [250] * n, "nGear": [7] * n,
            "DRS": [0] * n, "Throttle": [100] * n, "Brake": [False] * n,
        })


class _DriverLaps:
    def __init__(self, laps):
        self._laps = laps
        self.empty = not laps

    def iterlaps(self):
        for i, lap in enumerate(self._laps):
            yield i, lap


class _Laps:
    def __init__(self, by_driver):
        self.by_driver = by_driver

    def pick_drivers(self, number):
        return _DriverLaps(self.by_driver.get(number, []))


class _Session:
    def __init__(self, by_driver):
        self.laps = _Laps(by_driver)


def test_distance_is_cumulative_across_laps():
    session = _Session({"1": [_Lap(1, 0), _Lap(2, 90), _Lap(3, 180)]})
    out = replay_routes._process_single_driver(("1", session, "VER", 1))
    dist = out["data"]["dist"]
    assert np.all(np.diff(dist) >= 0), "distance must never reset at the start/finish line"
    assert dist.max() == 3 * LAP_LENGTH
    assert out["lap_lengths"] == [LAP_LENGTH] * 3


def test_running_order_uses_total_distance_not_distance_into_lap():
    """A car early on lap 3 must rank ahead of a car late on lap 2. With the
    old per-lap distance the second car (4,500 m into its lap) ranked first."""
    session = _Session({
        "1": [_Lap(1, 0), _Lap(2, 90), _Lap(3, 180)],
        "2": [_Lap(1, 5), _Lap(2, 98)],
    })
    leader = replay_routes._process_single_driver(("1", session, "AAA", 1))["data"]
    chaser = replay_routes._process_single_driver(("2", session, "BBB", 1))["data"]
    t = 190.0  # leader ~1,100 m into lap 3; chaser ~4,600 m into lap 2
    lead_d = np.interp(t, leader["t"], leader["dist"])
    chase_d = np.interp(t, chaser["t"], chaser["dist"])
    assert lead_d > chase_d


def test_missing_tyre_life_is_none_not_zero():
    lap = _Lap(1, 0, life=float("nan"))
    session = _Session({"1": [lap]})
    out = replay_routes._process_single_driver(("1", session, "VER", 1))
    assert out["laps_info"][1]["life"] is None


def test_replay_telemetry_returns_202_then_chunks(client, monkeypatch):
    built = {
        "frames": [{"t": i, "lap": 1, "drivers": {}} for i in range(1200)],
        "dt": 2.5, "sampleRate": 5, "track": [[0, 0]], "drsZones": [], "drivers": {},
        "raceControlMessages": [], "sessionInfo": {}, "totalLaps": 1, "eventName": "Test",
        "dataNotes": replay_routes.DATA_NOTES, "schemaVersion": replay_routes.REPLAY_SCHEMA_VERSION,
    }
    monkeypatch.setattr(replay_routes, "_build_sampled_replay_data", lambda *a: built)

    first = client.get("/api/replay/telemetry?year=2024&round=3&sample_rate=5&chunk_size=500")
    assert first.status_code == 202
    for _ in range(100):
        resp = client.get("/api/replay/telemetry?year=2024&round=3&sample_rate=5&chunk_size=500")
        if resp.status_code == 200:
            break
        import time; time.sleep(0.02)
    body = resp.get_json()
    assert body["totalChunks"] == 3 and len(body["frames"]) == 500
    assert body["dataNotes"] and "interpolated" in " ".join(body["dataNotes"])
    last = client.get("/api/replay/telemetry?year=2024&round=3&sample_rate=5&chunk_size=500&chunk=2").get_json()
    assert len(last["frames"]) == 200 and last["hasMore"] is False
    assert client.get("/api/replay/telemetry?year=2024&round=3&sample_rate=5&chunk_size=500&chunk=3").status_code == 404


def test_only_one_replay_build_at_a_time(client, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(replay_routes, "_build_sampled_replay_data", lambda *a: gate.wait(2) and {})
    a = client.get("/api/replay/telemetry?year=2024&round=4")
    b = client.get("/api/replay/telemetry?year=2024&round=5")
    gate.set()
    assert a.status_code == 202
    assert b.status_code == 503 and b.headers["Retry-After"]


# ── Frame building: lap transitions, retirements, pits, end of race ──────

def _series(n, dist, lap, speed=200):
    import numpy as np
    return {"x": np.zeros(n), "y": np.zeros(n), "dist": np.asarray(dist, float),
            "lap": np.asarray(lap, float), "speed": np.full(n, speed), "gear": np.full(n, 7),
            "drs": np.zeros(n), "throttle": np.full(n, 100.0), "brake": np.zeros(n)}


def test_frames_track_lap_transitions_and_running_order():
    n = 300
    timeline = list(range(n))
    lead = _series(n, [i * 20.0 for i in range(n)], [1 + (i * 20) // 5000 for i in range(n)])
    chase = _series(n, [i * 19.0 for i in range(n)], [1 + (i * 19) // 5000 for i in range(n)])
    frames = replay_routes.build_frames(timeline, {"AAA": lead, "BBB": chase}, {}, {})
    assert frames[0]["lap"] == 1 and frames[-1]["lap"] == 2
    f = frames[260]  # AAA is on lap 2 (5,200 m), BBB still on lap 1 (4,940 m)
    assert f["drivers"]["AAA"]["lap"] == 2 and f["drivers"]["BBB"]["lap"] == 1
    order = sorted(f["drivers"], key=lambda c: -f["drivers"][c]["dist"])
    assert order == ["AAA", "BBB"]


def test_retired_driver_stays_in_frame_marked_out():
    n = 400
    dist = [min(i, 250) * 20.0 for i in range(n)]   # stops at frame 250
    frames = replay_routes.build_frames(
        list(range(n)), {"OUT": _series(n, dist, [1] * n)}, {"OUT": {"isRetired": True}}, {})
    # Detected once it has not moved for RETIREMENT_WINDOW frames (stopped at 250).
    assert frames[250 + replay_routes.RETIREMENT_WINDOW]["drivers"]["OUT"]["retired"] is True
    assert frames[-1]["drivers"]["OUT"]["retired"] is True     # never disappears
    assert frames[-1]["drivers"]["OUT"]["dist"] == 5000.0      # frozen where it stopped
    assert frames[100]["drivers"]["OUT"]["retired"] is False


def test_stationary_finisher_is_not_marked_retired():
    n = 400
    dist = [min(i, 250) * 20.0 for i in range(n)]   # finished and parked
    frames = replay_routes.build_frames(
        list(range(n)), {"FIN": _series(n, dist, [1] * n)}, {"FIN": {"isRetired": False}}, {})
    assert frames[-1]["drivers"]["FIN"]["retired"] is False


def test_pit_flag_follows_pit_in_and_out_times():
    n = 100
    frames = replay_routes.build_frames(
        list(range(n)), {"PIT": _series(n, [i * 10.0 for i in range(n)], [1] * n)}, {}, {},
        {"PIT": [(40.0, 62.0)]})
    flags = [f["drivers"]["PIT"]["inPit"] for f in frames]
    assert not flags[39] and flags[40] and flags[62] and not flags[63]


def test_pit_windows_pair_in_lap_with_next_out_lap():
    import pandas as pd
    laps = pd.DataFrame({
        "LapNumber": [1, 2, 3, 4],
        "PitInTime": [pd.NaT, pd.Timedelta(seconds=300), pd.NaT, pd.Timedelta(seconds=700)],
        "PitOutTime": [pd.Timedelta(seconds=10), pd.NaT, pd.Timedelta(seconds=322), pd.NaT],
    })
    assert replay_routes._pit_windows(laps) == [(300.0, 322.0), (700.0, None)]
