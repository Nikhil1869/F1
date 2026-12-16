import gzip
import hashlib
import json

import pandas as pd
import pytest


def test_missing_metrics_are_not_midpoints():
    from routes.radar_routes import _compute_radar_5_axis

    df = pd.DataFrame([dict(Position=3, GridPosition=0, Points=15, RoundNumber=1)])
    result = _compute_radar_5_axis(df, df, set())
    assert result == dict(
        qualifyingPace=None,
        racePace=60,
        consistency=None,
        overtaking=None,
        wetWeather=None,
    )


def test_replay_shape_cache_and_negotiation(client, monkeypatch):
    from routes import replay_routes as r

    assert not r._valid_replay([])
    assert not r._valid_replay(dict(schemaVersion=4, dt=1, frames=[None]))
    data = dict(
        dt=2.5,
        schemaVersion=4,
        frames=[
            dict(t=i, drivers={"LATE": dict(x=0, y=0, dist=0, lap=2)})
            for i in range(501)
        ],
    )
    assert r._valid_replay(data)
    assert data["frames"][0] == dict(t=0, lap=1, drivers={})
    monkeypatch.setattr(r, "_replay_memory", r.OrderedDict())
    monkeypatch.setattr(r, "_encoded", r.OrderedDict())
    key = r._replay_key(2024, 5, "R", 5)
    r._remember(key, data)
    path = "/api/replay/telemetry?year=2024&round=5&chunk_size=500"
    headers = {"Accept-Encoding": "gzip"}
    first = client.get(path, headers=headers)
    assert first.headers["X-Replay-Cache"] == "miss"
    assert len(json.loads(gzip.decompress(first.data))["frames"]) == 500
    assert client.get(path, headers=headers).headers["X-Replay-Cache"] == "hit"
    assert (
        client.get(path + "&chunk=1", headers=headers).headers["X-Replay-Cache"]
        == "miss"
    )
    assert client.get(path, headers={"Accept-Encoding": "gzip;q=0"}).is_json
    assert (
        "Content-Encoding"
        not in client.get(path, headers={"Accept-Encoding": "gzip;q=0"}).headers
    )
    r._remember(key, {**data, "dt": 1.5})
    assert client.get(path, headers=headers).headers["X-Replay-Cache"] == "miss"


def test_guide_and_historical_data(client):
    def ask(message):
        return client.post("/api/chat", json={"message": message}).get_json()

    answer = ask("Who won 2023 round 1?")
    assert (
        answer["verified"]
        and "P1 VER" in answer["reply"]
        and "F1DB" in answer["source"]
    )
    assert not ask("Who won 2099 round 1?")["verified"]
    assert "fresh tyres" in ask("What is an undercut?")["reply"]


def test_production_model_rejects_replaced_metadata(tmp_path, monkeypatch):
    import config
    from ml import registry

    payload = b"untrusted"
    (tmp_path / "bad.joblib").write_bytes(payload)
    (tmp_path / "bad.json").write_text(
        json.dumps({"artifactSha256": hashlib.sha256(payload).hexdigest()})
    )
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setenv("F1LAB_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("F1LAB_MODEL_VERSION", "bad")
    with pytest.raises(registry.ModelUnavailable, match="integrity"):
        registry.load_model()


def test_budget_counts_distinct_drivers_and_rejects_overspend(client, monkeypatch):
    from routes import fantasy_routes as f

    grid = [
        dict(driver=code, points=points)
        for code, points in zip("ABCDEF", [25, 18, 15, 12, 10, 8])
    ]
    prices = dict.fromkeys("ABCDEF", 20)
    prices.update(A=25, F=15)
    assert f._best_affordable(grid, prices) == 78
    entries = [dict(driver=code, grid=1) for code in "ABCDE"]
    monkeypatch.setattr(f, "_context", lambda: (None, {}, None, entries, 2024, None))
    result = client.post(
        "/api/fantasy/simulate", json=dict(drivers=list("ABCDE"), budgetMode=True)
    )
    assert result.status_code == 400 and "credits" in result.json["error"]
