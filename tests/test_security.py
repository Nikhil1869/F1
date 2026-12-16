"""P0 security regressions: secrets, session forgery, error disclosure."""

import pytest
from flask import Flask
from flask.sessions import SecureCookieSessionInterface

from config import resolve_secret_key


class TestSecretKey:
    @pytest.mark.parametrize("value", ["", "dev-secret-key", "change-me-to-something-random", "short"])
    def test_production_refuses_missing_default_or_short_keys(self, value):
        with pytest.raises(RuntimeError):
            resolve_secret_key(value, is_production=True)

    def test_production_accepts_long_random_key(self):
        key = "k" * 48
        assert resolve_secret_key(key, is_production=True) == key

    def test_development_replaces_insecure_key_with_random_one(self):
        first = resolve_secret_key("dev-secret-key", is_production=False)
        second = resolve_secret_key("dev-secret-key", is_production=False)
        assert first != "dev-secret-key"
        assert len(first) >= 32
        assert first != second  # random per process


def _forge_cookie(secret, user_id):
    forger = Flask("attacker")
    forger.secret_key = secret
    serializer = SecureCookieSessionInterface().get_signing_serializer(forger)
    return serializer.dumps({"_user_id": str(user_id), "_fresh": True})


def test_cookie_signed_with_old_public_default_key_is_rejected(flask_app, client):
    """Baseline bug: with SECRET_KEY unset, 'dev-secret-key' was used and a
    forged cookie authenticated as any user."""
    from models import User, db

    with flask_app.app_context():
        user = User(username="victim")
        user.set_password("correct horse battery")
        db.session.add(user)
        db.session.commit()
        victim_id = user.id

    client.set_cookie("session", _forge_cookie("dev-secret-key", victim_id))
    resp = client.get("/api/replays/list")
    assert resp.status_code == 401
    assert resp.get_json()["error"]


def test_unhandled_errors_return_generic_json_without_traceback(flask_app):
    @flask_app.get("/api/__boom")
    def boom():
        raise RuntimeError("database password is hunter2 at /srv/app/secret.py")

    resp = flask_app.test_client().get("/api/__boom")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 500
    assert resp.is_json
    assert "Traceback" not in body and "hunter2" not in body and "/srv/app" not in body
    assert resp.get_json()["requestId"]


def test_provider_failure_details_are_not_leaked(client, monkeypatch):
    from services import openf1_service

    def explode(*a, **k):
        raise RuntimeError("upstream failure at /home/deploy/.cache/secret")

    monkeypatch.setattr(openf1_service, "get_event_schedule", explode)
    resp = client.get("/api/replay/basic?year=2024&round=1")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 503
    assert "Traceback" not in body and "/home/deploy" not in body and "trace" not in resp.get_json()


def test_unknown_routes_return_json_404(client):
    resp = client.get("/api/does-not-exist")
    assert resp.status_code == 404
    assert resp.is_json


def test_security_headers_present(client):
    resp = client.get("/api/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Request-ID"]


def test_debug_mode_off_by_default(flask_app):
    assert flask_app.config["DEBUG"] is False


def test_legacy_html_auth_routes_removed(client):
    # They rendered templates that no longer exist and always returned 500.
    for path in ("/login", "/register", "/logout"):
        assert client.get(path).status_code == 404
