"""AI chat: server-side key, fallbacks, limits, no leakage."""

import requests

from routes import chat_routes


def test_without_key_returns_clear_fallback(client):
    body = client.post("/api/chat/", json={"message": "who won?"}).get_json()
    assert body["aiAvailable"] is False
    assert body["verified"] is False
    assert "not verified" in body["disclaimer"]


def test_rejects_empty_and_oversized_messages(client):
    assert client.post("/api/chat/", json={"message": "  "}).status_code == 400
    assert client.post("/api/chat/", json={"message": "x" * 501}).status_code == 400
    # Non-JSON bodies are refused before reaching the route (CSRF guard): 415.
    assert client.post("/api/chat/", data="not json", content_type="text/plain").status_code == 415


def test_upstream_errors_are_generic(flask_app, client, monkeypatch):
    flask_app.config["LLM_API_KEY"] = "sk-test-secret"

    def boom(*a, **k):
        raise requests.ConnectionError("dial tcp 10.0.0.7: refused; key=sk-test-secret")

    monkeypatch.setattr(chat_routes.requests, "post", boom)
    resp = client.post("/api/chat/", json={"message": "hi"})
    text = resp.get_data(as_text=True)
    assert resp.status_code == 502
    assert "sk-test-secret" not in text and "10.0.0.7" not in text


def test_timeout_is_set_and_context_is_sanitised(flask_app, client, monkeypatch):
    flask_app.config["LLM_API_KEY"] = "sk-test"
    seen = {}

    class _Ok:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Box box."}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen.update(timeout=timeout, messages=json["messages"])
        return _Ok()

    monkeypatch.setattr(chat_routes.requests, "post", fake_post)
    body = client.post("/api/chat/", json={
        "message": "status?",
        "context": {"lap": 12, "position": "3", "speed": 1e9, "driver": "<img src=x>", "evil": "x"},
    }).get_json()
    assert body["reply"] == "Box box." and body["source"] == "llm" and body["verified"] is False
    assert seen["timeout"] == flask_app.config["LLM_TIMEOUT"]
    context_msgs = [m["content"] for m in seen["messages"] if "context" in m["content"]]
    assert context_msgs and "lap=12" in context_msgs[0] and "position=3" in context_msgs[0]
    assert "speed" not in context_msgs[0] and "img" not in context_msgs[0] and "evil" not in context_msgs[0]


def test_timeout_maps_to_504(flask_app, client, monkeypatch):
    flask_app.config["LLM_API_KEY"] = "sk-test"

    def slow(*a, **k):
        raise requests.Timeout()

    monkeypatch.setattr(chat_routes.requests, "post", slow)
    assert client.post("/api/chat/", json={"message": "hi"}).status_code == 504
