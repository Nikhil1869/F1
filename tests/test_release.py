from concurrent.futures import ThreadPoolExecutor

import pytest


def test_noninteractive_provider_for_cli(monkeypatch):
    import sys
    from types import SimpleNamespace

    from services.fastf1_service import prevent_terminal_prompts

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    prevent_terminal_prompts()
    assert not sys.stdin.isatty()
    assert sys.stdin.read() == ""


def test_probe_aliases_are_safe_under_contention(flask_app):
    def get(path):
        with flask_app.test_client() as c:
            return c.get(path).status_code

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(get, ["/ready", "/health"] * 5)) == [200] * 10


def test_mutations_and_private_cache(client):
    assert client.post("/api/auth/login", json=["a"]).status_code == 400
    assert client.post("/api/auth/login", json={"password": []}).status_code == 400
    assert (
        client.post(
            "/api/auth/logout", headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    assert client.get("/api/auth/me").cache_control.no_store


def test_misconfigured_origin_guard():
    from services.client_ip import ClientIPMiddleware

    with pytest.raises(RuntimeError):
        ClientIPMiddleware(None, require_secret=True)


def test_require_postgres_for_production_accounts():
    from config import resolve_accounts_enabled

    with pytest.raises(RuntimeError):
        resolve_accounts_enabled("mysql://u@h/db", True, "true")
