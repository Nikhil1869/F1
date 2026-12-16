"""Cache safety: path containment, empty-result poisoning, expiry, versioning."""

import json
import os
import time

import pytest

from services import cache_service
from services.cache_service import (
    MemoryCache,
    get_cached_result,
    safe_cache_key,
    save_cached_result,
)


@pytest.mark.parametrize("raw", [
    "../../../etc/passwd",
    "data_telemetry_VER_LEC_../../frontend/package",
    "a/b\\c:d",
    "x" * 500,
    "ml_predict_resp_Bahrain Grand Prix",
])
def test_cache_paths_always_stay_inside_cache_dir(raw):
    path = cache_service._cache_path(raw)
    root = os.path.realpath(cache_service._API_CACHE_DIR)
    assert os.path.realpath(path).startswith(root + os.sep)
    stem = os.path.basename(path)
    assert "/" not in stem and "\\" not in stem and ".." not in stem
    assert len(stem) < 200


def test_distinct_unsafe_keys_do_not_collide():
    assert safe_cache_key("a/b") != safe_cache_key("a_b")


@pytest.mark.parametrize("empty", [None, {}, [], ""])
def test_empty_results_are_never_persisted(flask_app, empty):
    assert save_cached_result("poison_test", empty) is False
    assert get_cached_result("poison_test") is None


def test_round_trip_and_expiry(flask_app):
    assert save_cached_result("ttl_test", {"a": 1})
    assert get_cached_result("ttl_test") == {"a": 1}
    path = cache_service._cache_path("ttl_test")
    old = time.time() - 3600
    os.utime(path, (old, old))
    assert get_cached_result("ttl_test", max_age=60) is None
    assert get_cached_result("ttl_test", max_age=None) == {"a": 1}


def test_unversioned_files_from_old_releases_are_ignored(flask_app):
    # e.g. the empty standings file the old code wrote during an outage
    legacy = os.path.join(cache_service._API_CACHE_DIR, "standings_2024.json")
    with open(legacy, "w") as f:
        json.dump({"driverStandings": []}, f)
    assert get_cached_result("standings_2024") is None


def test_corrupt_cache_file_is_ignored(flask_app):
    with open(cache_service._cache_path("corrupt"), "w") as f:
        f.write("{not json")
    assert get_cached_result("corrupt") is None


def test_memory_cache_is_bounded_lru():
    cache = MemoryCache(max_entries=2)
    cache["a"] = 1
    cache["b"] = 2
    _ = cache["a"]          # a becomes most recent
    cache["c"] = 3          # evicts b
    assert "a" in cache and "c" in cache and "b" not in cache
    assert len(cache) == 2


def test_memory_cache_ttl(monkeypatch):
    cache = MemoryCache(ttl=10)
    now = [1000.0]
    monkeypatch.setattr(cache_service.time, "monotonic", lambda: now[0])
    cache["k"] = "v"
    assert cache.get("k") == "v"
    now[0] += 11
    assert cache.get("k") is None


def test_season_ttl_policy(monkeypatch):
    monkeypatch.setattr(cache_service, "current_season_year", lambda: 2026)
    assert cache_service.ttl_for_season(2026) == cache_service.TTL_CURRENT_SEASON
    assert cache_service.ttl_for_season(2025) == cache_service.TTL_PREVIOUS_SEASON
    assert cache_service.ttl_for_season(2019) is None


def test_outage_does_not_poison_dashboard(client, fake_f1, no_openf1):
    """Baseline bug: an outage wrote {"teams": [], "drivers": []} to disk and
    it was served forever. Now the request fails and nothing is cached."""
    fake_f1.fail.add((1, "R"))
    resp = client.get("/api/data/team-points?year=2024&round=1")
    assert resp.status_code == 503
    assert get_cached_result("data_team_points_2024_1") is None

    fake_f1.fail.clear()
    resp = client.get("/api/data/team-points?year=2024&round=1")
    assert resp.status_code == 200
    assert resp.get_json()["drivers"][0]["Abbreviation"] == "VER"
