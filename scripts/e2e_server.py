"""
Flask API with deterministic fixture data, for browser end-to-end tests.

It reuses the fakes from tests/fakes.py: a two-race season (one sprint
weekend), a qualifying session with telemetry for two drivers, and a small
synthetic replay. Every provider call is replaced, so the browser tests never
touch FastF1 or OpenF1. All fixture data is synthetic and must never be
presented as real race data — it exists only for automated tests.

    python scripts/e2e_server.py            # serves on 127.0.0.1:5055
"""

import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_tmp = tempfile.mkdtemp(prefix="f1lab-e2e-")
os.environ.update({
    "APP_ENV": "development",
    "SECRET_KEY": "e2e-" + "x" * 40,
    "F1LAB_CACHE_DIR": os.path.join(_tmp, "cache"),
    "F1LAB_PRECOMPUTED_DIR": os.path.join(_tmp, "pre"),
    "DATABASE_URL": "sqlite:///" + os.path.join(_tmp, "e2e.db"),
    # Deterministic "no trained model" state for the browser journeys.
    "F1LAB_MODEL_DIR": os.path.join(_tmp, "no-model"),
    "RATELIMIT_ENABLED": "false",
    "LLM_API_KEY": "",
})

from app import create_app  # noqa: E402
from routes import replay_routes  # noqa: E402
from services import fastf1_service, openf1_service  # noqa: E402
from tests import fakes  # noqa: E402

world = fakes.FakeF1World()
world.sessions[(2, "R")].laps = fakes.FakeLaps([
    {"Driver": driver, "LapNumber": lap, "LapTime": fakes.td(90 + offset + lap),
     "Compound": "MEDIUM", "Stint": 1, "TyreLife": lap}
    for offset, driver in enumerate(("NOR", "VER", "LEC", "HAM"))
    for lap in range(1, 5)
])


def _loader(year, round_num, session_type, level):
    if session_type == "Q":
        return fakes.telemetry_session()
    return world.load(year, round_num, session_type, level)


def _replay(year, round_num, session_type, sample_rate):
    """A synthetic oval with three cars; one retires, one pits."""
    import numpy as np
    n, lap_len = 240, 3000.0
    timeline = [i * 2.5 for i in range(n)]
    track = [[round(1000 * math.cos(a), 1), round(500 * math.sin(a), 1)]
             for a in np.linspace(0, 2 * math.pi, 120)]

    def series(speed_mps, stop_at=None):
        dist = np.array([min(t, stop_at or 1e9) * speed_mps for t in timeline])
        ang = (dist % lap_len) / lap_len * 2 * math.pi
        return {"x": 1000 * np.cos(ang), "y": 500 * np.sin(ang), "dist": dist,
                "lap": 1 + dist // lap_len, "speed": np.full(n, speed_mps * 3.6), "gear": np.full(n, 7),
                "drs": np.zeros(n), "throttle": np.full(n, 100.0), "brake": np.zeros(n)}

    resampled = {"VER": series(62.0), "NOR": series(61.0), "HAM": series(60.0, stop_at=300)}
    info = {
        "VER": {"abbreviation": "VER", "team": "Red Bull Racing", "teamColor": "#3671C6", "position": 1, "isRetired": False},
        "NOR": {"abbreviation": "NOR", "team": "McLaren", "teamColor": "#FF8000", "position": 2, "isRetired": False},
        "HAM": {"abbreviation": "HAM", "team": "Mercedes", "teamColor": "#27F4D2", "position": None, "isRetired": True},
    }
    frames = replay_routes.build_frames(timeline, resampled, info, {}, {"NOR": [(200.0, 225.0)]})
    return {
        "frames": frames, "dt": 2.5, "sampleRate": sample_rate, "track": track, "drsZones": [],
        "drivers": info, "raceControlMessages": [], "totalLaps": int(frames[-1]["lap"]),
        "eventName": "Fixture Grand Prix (synthetic test data)",
        "sessionInfo": {"eventName": "Fixture Grand Prix", "year": year, "rotation": 0},
        "dataNotes": replay_routes.DATA_NOTES + ["E2E FIXTURE — synthetic data for automated tests."],
        "schemaVersion": replay_routes.REPLAY_SCHEMA_VERSION,
    }


fastf1_service._session_loader = _loader
fastf1_service.get_event_schedule = world.schedule
openf1_service._get = lambda endpoint, params=None: []
replay_routes._build_sampled_replay_data = _replay

app = create_app(overrides={"RATELIMIT_ENABLED": False})

if __name__ == "__main__":
    port = int(os.getenv("E2E_API_PORT", "5055"))
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)
