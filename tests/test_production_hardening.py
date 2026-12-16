"""Production hardening: accounts gate, sessions, CSRF guard, headers, ops endpoints, logs, jobs, ML artifacts."""

import json
import logging
import os
import time

import pytest
import requests

import config
from app import JsonFormatter, create_app
from services import fastf1_service, metrics


# ── Accounts (public demo is read-only by default in production) ──────────────

def test_accounts_default_off_in_production_and_on_in_development():
    assert config.resolve_accounts_enabled("sqlite:///x.db", is_production=True, raw=None) is False
    assert config.resolve_accounts_enabled("sqlite:///x.db", is_production=False, raw=None) is True


def test_accounts_on_sqlite_refused_in_production():
    with pytest.raises(RuntimeError, match="durable database"):
        config.resolve_accounts_enabled("sqlite:///x.db", is_production=True, raw="true")
    assert config.resolve_accounts_enabled("postgresql://u@h/db", is_production=True, raw="true") is True


@pytest.fixture
def readonly_client(flask_app):
    flask_app.config["ACCOUNTS_ENABLED"] = False
    return flask_app.test_client()


def test_disabled_accounts_explain_themselves(readonly_client):
    for method, url in (("POST", "/api/auth/login"), ("POST", "/api/auth/register"),
                        ("POST", "/api/replays/save"), ("GET", "/api/replays/list")):
        resp = readonly_client.open(url, method=method, json={"username": "abc", "password": "x" * 10})
        assert resp.status_code == 503, url
        assert resp.get_json()["accountsEnabled"] is False
    me = readonly_client.get("/api/auth/me").get_json()
    assert me == {"authenticated": False, "user": None, "accountsEnabled": False}


def test_login_sets_expiring_session_and_logout_clears_it(client):
    assert client.post("/api/auth/register", json={"username": "racer_1", "password": "longenough1"}).status_code == 201
    client.post("/api/auth/logout")
    resp = client.post("/api/auth/login", json={"username": "racer_1", "password": "longenough1"})
    assert resp.status_code == 200
    cookie = resp.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Expires=" in cookie  # permanent session: validated server-side for age
    assert client.get("/api/auth/me").get_json()["authenticated"] is True
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").get_json()["authenticated"] is False


def test_unknown_user_and_wrong_password_get_the_same_answer(client):
    client.post("/api/auth/register", json={"username": "racer_2", "password": "longenough2"})
    client.post("/api/auth/logout")
    a = client.post("/api/auth/login", json={"username": "nobody_here", "password": "whatever12"})
    b = client.post("/api/auth/login", json={"username": "racer_2", "password": "wrongpass12"})
    assert a.status_code == b.status_code == 401
    assert a.get_json() == b.get_json()


def test_session_cookie_is_secure_in_production_config():
    assert config.Config.SESSION_COOKIE_HTTPONLY is True
    assert config.Config.SESSION_COOKIE_SAMESITE == "Lax"
    assert config.Config.SESSION_COOKIE_SECURE == config.IS_PRODUCTION


# ── CSRF guard and headers ───────────────────────────────────────────────────

def test_non_json_bodies_on_state_changing_requests_are_refused(client):
    resp = client.post("/api/auth/login", data="username=a&password=b",
                       content_type="application/x-www-form-urlencoded")
    assert resp.status_code == 415
    assert client.post("/api/auth/logout").status_code == 200  # no body: fine


def test_security_headers_on_api_responses(client, flask_app):
    resp = client.get("/api/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in resp.headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" not in resp.headers
    flask_app.config["IS_PRODUCTION"] = True
    assert "max-age" in client.get("/api/health").headers["Strict-Transport-Security"]


def test_request_id_is_sanitised(client):
    resp = client.get("/api/health", headers={"X-Request-ID": "abc; Set-Cookie=x <script>"})
    assert resp.headers["X-Request-ID"].isalnum()
    assert client.get("/api/health", headers={"X-Request-ID": "trace-123"}).headers["X-Request-ID"] == "trace-123"


def test_unhandled_errors_do_not_leak_details(client, flask_app):
    @flask_app.get("/api/_boom_test")
    def _boom():
        raise RuntimeError("secret internals at /srv/app.py line 9")

    resp = client.get("/api/_boom_test")
    assert resp.status_code == 500
    body = resp.get_data(as_text=True)
    assert "secret internals" not in body and "Traceback" not in body
    assert resp.get_json()["requestId"]


def test_oversized_body_rejected(client):
    resp = client.post("/api/chat/", data=json.dumps({"message": "x" * 70_000}), content_type="application/json")
    assert resp.status_code == 413


# ── Operational endpoints ────────────────────────────────────────────────────

def test_ready_reports_local_checks_without_calling_providers(client, monkeypatch):
    def no_network(*_a, **_k):
        raise AssertionError("readiness must not call a provider")

    monkeypatch.setattr(requests.Session, "send", no_network)
    resp = client.get("/api/ready")
    body = resp.get_json()
    assert resp.status_code == 200 and body["status"] == "ready"
    assert body["checks"]["cacheDisk"]["ok"] is True
    assert body["checks"]["providers"]["critical"] is False
    assert body["checks"]["model"]["critical"] is False


def test_ready_fails_when_cache_disk_is_unwritable(client, monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    import app as app_module
    monkeypatch.setattr(app_module, "CACHE_DIR", str(blocker / "cache"))
    resp = client.get("/api/ready")
    assert resp.status_code == 503
    assert resp.get_json()["checks"]["cacheDisk"]["ok"] is False


def test_metrics_counts_requests_and_can_require_a_token(client, flask_app):
    metrics.reset()
    client.get("/api/health")
    client.get("/api/does-not-exist")
    snap = client.get("/api/metrics").get_json()
    assert snap["routes"]["GET /api/health"]["count"] == 1
    assert snap["requests"]["byStatus"]["4xx"] >= 1
    assert snap["memory"]["peakRssMb"] > 0
    flask_app.config["METRICS_TOKEN"] = "t0ken"
    assert client.get("/api/metrics").status_code == 404
    assert client.get("/api/metrics", headers={"Authorization": "Bearer t0ken"}).status_code == 200


def test_client_errors_are_logged_truncated(client, caplog):
    with caplog.at_level(logging.WARNING, logger="f1lab"):
        resp = client.post("/api/client-errors", json={"page": "/telemetry", "message": "boom" * 500,
                                                       "stack": "s" * 10_000})
    assert resp.status_code == 204
    record = next(r for r in caplog.records if "frontend exception" in r.getMessage())
    assert len(record.fields["message"]) == 500 and len(record.fields["stack"]) == 2000


def test_json_logs_are_parseable_and_redact_secrets():
    record = logging.LogRecord("f1lab", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    record.fields = {"route": "/api/x", "password": "hunter2", "Authorization": "Bearer abc"}
    line = json.loads(JsonFormatter().format(record))
    assert line["msg"] == "hello world" and line["route"] == "/api/x"
    assert line["password"] == "[redacted]" and line["Authorization"] == "[redacted]"
    assert {"ts", "level", "env"} <= set(line)


# ── Jobs and provider timeouts ───────────────────────────────────────────────

def test_stuck_job_is_reported_as_timed_out(monkeypatch):
    fastf1_service.reset_jobs()
    monkeypatch.setattr(fastf1_service, "JOB_TIMEOUT_SECONDS", 5)
    fastf1_service._jobs["2024-1-R-light"] = {"status": "running", "startedAt": time.time() - 60,
                                              "updatedAt": time.time() - 60, "year": 2024, "round": 1}
    status = fastf1_service.get_job_status("2024-1-R-light")
    assert status["status"] == "error" and "too long" in status["error"]
    fastf1_service.reset_jobs()


def test_fastf1_requests_get_a_timeout():
    from fastf1 import req

    seen = {}

    class Adapter(requests.adapters.HTTPAdapter):
        def send(self, request, **kwargs):
            seen["timeout"] = kwargs.get("timeout")
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b"{}"
            resp.url = request.url
            return resp

    session = req._SessionWithRateLimiting()
    session.mount("https://", Adapter())
    # send() directly: the suite's network guard patches Session.request.
    session.send(requests.Request("GET", "https://example.invalid/data.json").prepare())
    assert seen["timeout"] == (fastf1_service.PROVIDER_CONNECT_TIMEOUT, fastf1_service.PROVIDER_READ_TIMEOUT)


# ── ML artifacts are only loaded when intact ─────────────────────────────────

def test_model_with_bad_hash_or_bad_name_is_not_loaded(tmp_path, monkeypatch):
    from ml import registry

    (tmp_path / "LATEST").write_text("m1\n")
    (tmp_path / "m1.joblib").write_bytes(b"not a pickle we wrote")
    (tmp_path / "m1.json").write_text(json.dumps({"modelVersion": "m1", "artifactSha256": "0" * 64}))
    monkeypatch.setenv("F1LAB_MODEL_DIR", str(tmp_path))
    registry.clear_cache()
    with pytest.raises(registry.ModelUnavailable, match="integrity"):
        registry.load_model()
    monkeypatch.setenv("F1LAB_MODEL_VERSION", "../../etc/passwd")
    with pytest.raises(registry.ModelUnavailable, match="not valid"):
        registry.load_model()
    registry.clear_cache()


def test_create_app_refuses_sqlite_accounts_in_production(monkeypatch):
    class Prod(config.Config):
        IS_PRODUCTION = True
        ACCOUNTS_ENABLED = None
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join("/tmp", "never-created.db")

    monkeypatch.setenv("ACCOUNTS_ENABLED", "true")
    with pytest.raises(RuntimeError, match="durable database"):
        create_app(Prod)


def test_large_json_is_gzipped_only_when_accepted(client, flask_app):
    import gzip as _gzip

    from flask import jsonify

    @flask_app.get("/api/_big_test")
    def _big():
        return jsonify({"speed": list(range(2000))})

    plain = client.get("/api/_big_test")
    assert "Content-Encoding" not in plain.headers
    zipped = client.get("/api/_big_test", headers={"Accept-Encoding": "gzip, br"})
    assert zipped.headers["Content-Encoding"] == "gzip" and "Accept-Encoding" in zipped.headers["Vary"]
    assert json.loads(_gzip.decompress(zipped.get_data())) == plain.get_json()
    assert len(zipped.get_data()) < len(plain.get_data()) / 2
    small = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert "Content-Encoding" not in small.headers
