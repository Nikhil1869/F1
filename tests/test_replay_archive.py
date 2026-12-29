"""The local timing archive must work with no provider connection."""

import json

import pytest

from routes import replay_routes


@pytest.fixture()
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(replay_routes, "PRECOMPUTED_DIR", str(tmp_path))
    folder = tmp_path / "lap_replays"
    folder.mkdir()
    race = {"year": 2014, "round": 1, "totalLaps": 1, "name": "Test GP"}
    (folder / "2014.json").write_text(json.dumps([race]))
    race.update(
        version=1,
        track=[[0, 0], [1, 1], [0, 0]],
        timingSource="Recorded timing",
        mapSource="Test map",
        drivers={"AAA": {"position": 1, "spans": [[1, 0, 90000]]}},
    )
    (folder / "2014-1.json").write_text(json.dumps(race))
    return folder


def test_pre_telemetry_season_works_offline(client, archive):
    year = client.get("/api/replay/sessions?year=2014").get_json()
    assert year["archive"]
    first = year["events"][0]
    assert first["hasLapReplay"] and not first["hasTelemetry"]
    reply = client.get("/api/replay/laps?year=2014&round=1")
    assert reply.status_code == 200
    payload = reply.get_json()
    assert payload["provenance"]["status"] == "ESTIMATED"
    assert payload["drivers"]["AAA"]["spans"] == [[1, 0, 90000]]
    assert client.get("/api/replay/telemetry?year=2014&round=1").status_code == 400


@pytest.mark.parametrize(
    "query", ["year=2013", "year=2014&round=-1", "year=2014&round=../1"]
)
def test_invalid_archive_keys(client, query):
    assert client.get("/api/replay/laps?" + query).status_code == 400


@pytest.mark.parametrize(
    "bad", ["{", "[]", '{"version":1,"year":2014,"round":2}', "NaN"]
)
def test_missing_or_corrupt_race(client, archive, bad):
    (archive / "2014-1.json").write_text(bad)
    for rnd in [1, 2]:
        assert client.get(f"/api/replay/laps?year=2014&round={rnd}").status_code == 404
    (archive / "2014-1.json").unlink()
    year = client.get("/api/replay/sessions?year=2014").get_json()
    assert not year["events"][0]["hasLapReplay"]


def test_public_package_installs_all_seasons_without_overwriting(client, tmp_path, monkeypatch):
    from scripts.prepare_public_replays import install
    from scripts.prepare_replay_archive import SEASON_COUNTS

    monkeypatch.setenv("F1LAB_PRECOMPUTED_DIR", str(tmp_path))
    monkeypatch.setattr(replay_routes, "PRECOMPUTED_DIR", str(tmp_path))
    install()
    for year, count in SEASON_COUNTS.items():
        listing = client.get(f"/api/replay/sessions?year={year}").get_json()
        assert listing["archive"]
        assert len(listing["events"]) == count
        assert all(event["hasLapReplay"] for event in listing["events"])

    response = client.get("/api/replay/laps?year=2014&round=4")
    assert response.status_code == 200
    assert response.get_json()["totalLaps"] == 54
    marker = tmp_path / "lap_replays" / "2014-4.json"
    marker.write_text("Existing timing", encoding="utf-8")
    install()
    assert marker.read_text(encoding="utf-8") == "Existing timing"
