"""Every public endpoint rejects malformed input with a JSON 400."""

import pytest


@pytest.mark.parametrize("url", [
    "/api/season/standings?year=abc",
    "/api/season/standings?year=1900",
    "/api/season/standings?year=2999",
    "/api/laptimes/analysis?year=2024&round=99",
    "/api/laptimes/analysis?year=2024&round=-1",
    "/api/strategy?year=2024&round=1&session=XYZ",
    "/api/radar?year=2024&driver=../etc",
    "/api/h2h/compare?year=2024&d1=VER&d2=VER",
    "/api/data/telemetry?d1=VERSTAPPEN&d2=LEC",
    "/api/replay/telemetry?year=2024&round=1&sample_rate=7",
    "/api/replay/telemetry?year=2024&round=1&chunk_size=999999",
    "/api/race/comparison?drivers=VER",
    "/api/calendar/season?year=nope",
])
def test_bad_input_returns_400_json(client, url):
    resp = client.get(url)
    assert resp.status_code == 400, resp.get_data(as_text=True)
    assert resp.is_json and resp.get_json()["error"]


def test_session_load_validates_body(client):
    resp = client.post("/api/session/load", json={"year": "x", "round": 1})
    assert resp.status_code == 400


def test_status_rejects_malformed_job_id(client):
    assert client.get("/api/session/status/../../etc").status_code == 404
    assert client.get("/api/session/status/abc").status_code == 404


def test_ml_predict_validates_year_and_round(client):
    assert client.get("/api/ml/predict?year=1990&round=1").status_code == 400
    assert client.get("/api/ml/predict?year=2024&round=99").status_code == 400
