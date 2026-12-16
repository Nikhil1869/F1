"""
Shared pytest fixtures.

All external providers are replaced with in-process fakes, so the suite runs
offline and deterministically. Environment variables are set *before* the
application modules are imported because config.py reads them at import.
"""

import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="f1lab-tests-")
os.environ.update({
    "APP_ENV": "development",
    "SECRET_KEY": "test-secret-key-" + "x" * 40,
    "F1LAB_CACHE_DIR": os.path.join(_TMP, "cache"),
    "F1LAB_PRECOMPUTED_DIR": os.path.join(_TMP, "precomputed"),
    "DATABASE_URL": "sqlite:///" + os.path.join(_TMP, "test.db"),
    "LLM_API_KEY": "",
    "PREWARM_ON_START": "false",
})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from tests import fakes  # noqa: E402


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Fail loudly if any test tries to reach the real internet."""
    import requests

    def _blocked(*args, **kwargs):
        raise AssertionError(f"Unexpected network call: {args[:2]}")

    monkeypatch.setattr(requests.Session, "request", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.setattr(requests, "get", _blocked)

    from services import openf1_service
    monkeypatch.setattr(openf1_service._throttle, "wait", lambda: None)
    monkeypatch.setattr(openf1_service, "_sleep", lambda s: None)
    yield


@pytest.fixture
def flask_app(monkeypatch):
    from app import create_app
    from extensions import limiter
    from services import cache_service, fastf1_service, openf1_service

    app = create_app(overrides={"TESTING": True, "RATELIMIT_ENABLED": False})
    limiter.enabled = False
    limiter.reset()

    # Fresh state for every test.
    fastf1_service.clear_memory_cache()
    fastf1_service.reset_jobs()
    openf1_service.clear_memory_cache()
    for name in os.listdir(cache_service._API_CACHE_DIR):
        os.remove(os.path.join(cache_service._API_CACHE_DIR, name))
    for module_name in ("routes.season_routes", "routes.data_routes", "routes.laptimes_routes",
                        "routes.h2h_routes", "routes.ml_routes"):
        module = sys.modules.get(module_name)
        for attr in ("_season_cache", "_data_cache", "_laptimes_cache", "_h2h_cache"):
            cache = getattr(module, attr, None)
            if cache is not None and hasattr(cache, "clear"):
                cache.clear()

    from routes import replay_routes
    with replay_routes._telemetry_jobs_lock:
        replay_routes._telemetry_jobs.clear()
    with replay_routes._replay_memory_lock:
        replay_routes._replay_memory.clear()

    from models import db
    with app.app_context():
        db.drop_all()
        db.create_all()
    yield app
    limiter.enabled = True


@pytest.fixture
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture
def fake_f1(monkeypatch):
    """Install a fake FastF1 world (schedule + sessions). Returns the registry."""
    world = fakes.FakeF1World()
    from services import fastf1_service
    monkeypatch.setattr(fastf1_service, "_session_loader", world.load)
    monkeypatch.setattr(fastf1_service, "get_event_schedule", world.schedule)
    return world


@pytest.fixture
def no_openf1(monkeypatch):
    """OpenF1 returns nothing (as during an outage)."""
    from services import openf1_service
    monkeypatch.setattr(openf1_service, "_get", lambda endpoint, params=None: [])


@pytest.fixture(scope="session", autouse=True)
def _tests_never_touch_shipped_artifacts():
    """The committed model in ml/artifacts is a release artifact: tests must not write there."""
    artifacts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ml", "artifacts")
    before = sorted(os.listdir(artifacts)) if os.path.isdir(artifacts) else []
    yield
    after = sorted(os.listdir(artifacts)) if os.path.isdir(artifacts) else []
    assert after == before, f"tests changed ml/artifacts: {sorted(set(after) ^ set(before))}"
