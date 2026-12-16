"""Optional accounts and rate limiting."""

from extensions import limiter


def test_register_login_me_logout(client):
    assert client.post("/api/auth/register", json={"username": "ab", "password": "longenough"}).status_code == 400
    assert client.post("/api/auth/register", json={"username": "fan_1", "password": "short"}).status_code == 400
    resp = client.post("/api/auth/register", json={"username": "fan_1", "password": "longenough"})
    assert resp.status_code == 201
    assert client.post("/api/auth/register", json={"username": "fan_1", "password": "longenough"}).status_code == 409
    assert client.get("/api/auth/me").get_json()["authenticated"] is True

    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").get_json()["authenticated"] is False
    assert client.post("/api/auth/login", json={"username": "fan_1", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "fan_1", "password": "longenough"}).status_code == 200


def test_saved_replays_require_login_and_are_per_user(client):
    assert client.get("/api/replays/list").status_code == 401
    client.post("/api/auth/register", json={"username": "fan_2", "password": "longenough"})
    assert client.post("/api/replays/save", json={"year": 2024, "eventName": "Bahrain"}).status_code == 201
    assert len(client.get("/api/replays/list").get_json()["replays"]) == 1


def test_public_analytics_do_not_require_login(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/race/live/status").status_code == 200


def test_live_status_is_never_fake_live(client):
    body = client.get("/api/race/live/status").get_json()
    assert body["live"] is False
    snap = client.get("/api/race/live/snapshot").get_json()
    assert snap["isSimulation"] is True


def test_chat_is_rate_limited(flask_app):
    flask_app.config["RATELIMIT_CHAT"] = "2 per minute"
    limiter.enabled = True
    limiter.reset()
    c = flask_app.test_client()
    codes = [c.post("/api/chat/", json={"message": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    resp = c.post("/api/chat/", json={"message": "hi"})
    assert resp.is_json and resp.headers.get("Retry-After")
