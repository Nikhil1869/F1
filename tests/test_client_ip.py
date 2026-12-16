"""Client IP behind Vercel + Render: spoof-proof by default, visitor IP only with the shared secret."""

from services.client_ip import ClientIPMiddleware

SECRET = "s" * 64


def _run(mw_kwargs, headers, path="/api/x", remote="10.0.0.9"):
    seen = {}

    def app(environ, start_response):
        seen.update(environ)
        start_response("200 OK", [])
        return [b"ok"]

    environ = {"PATH_INFO": path, "REMOTE_ADDR": remote, "wsgi.url_scheme": "http"}
    environ.update({f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()})
    status = {}
    body = ClientIPMiddleware(app, **mw_kwargs)(environ, lambda s, h: status.setdefault("s", s))
    return seen, status.get("s"), b"".join(body)


def test_through_vercel_with_secret_uses_visitor_ip_and_hides_secret():
    seen, status, _ = _run({"trusted_hops": 1, "origin_secret": SECRET},
                           {"X-Forwarded-For": "203.0.113.7, 76.76.21.9", "X-Origin-Secret": SECRET,
                            "X-Forwarded-Proto": "https"})
    assert seen["REMOTE_ADDR"] == "203.0.113.7"
    assert seen["f1lab.via_trusted_proxy"] is True
    assert "HTTP_X_ORIGIN_SECRET" not in seen
    assert seen["wsgi.url_scheme"] == "https"


def test_direct_call_cannot_spoof_its_ip():
    # Attacker calls Render directly and invents an X-Forwarded-For entry.
    seen, _, _ = _run({"trusted_hops": 1, "origin_secret": SECRET},
                      {"X-Forwarded-For": "1.2.3.4, 198.51.100.20", "X-Origin-Secret": "wrong"})
    assert seen["REMOTE_ADDR"] == "198.51.100.20"
    assert seen["f1lab.via_trusted_proxy"] is False


def test_without_a_configured_secret_only_one_hop_is_trusted():
    seen, _, _ = _run({"trusted_hops": 1, "origin_secret": ""},
                      {"X-Forwarded-For": "1.2.3.4, 198.51.100.20", "X-Origin-Secret": ""})
    assert seen["REMOTE_ADDR"] == "198.51.100.20"


def test_local_development_trusts_nothing():
    seen, _, _ = _run({"trusted_hops": 0}, {"X-Forwarded-For": "1.2.3.4"})
    assert seen["REMOTE_ADDR"] == "10.0.0.9"


def test_require_secret_blocks_direct_api_calls_but_not_health_checks():
    kwargs = {"trusted_hops": 1, "origin_secret": SECRET, "require_secret": True}
    _, status, body = _run(kwargs, {"X-Forwarded-For": "1.2.3.4"})
    assert status.startswith("403") and b"not public" in body
    _, status, _ = _run(kwargs, {"X-Forwarded-For": "1.2.3.4"}, path="/api/health")
    assert status.startswith("200")
    _, status, _ = _run(kwargs, {"X-Forwarded-For": "1.2.3.4, 5.6.7.8", "X-Origin-Secret": SECRET})
    assert status.startswith("200")


def test_rate_limits_key_on_the_derived_client_ip(flask_app):
    from extensions import limiter

    flask_app.config["RATELIMIT_ENABLED"] = True
    limiter.enabled = True
    client = flask_app.test_client()
    flask_app.wsgi_app.trusted_hops = 1  # as in production
    seen = set()

    @flask_app.get("/api/_ip_test")
    def _ip():
        from flask import request
        seen.add(request.remote_addr)
        return {"ip": request.remote_addr}

    client.get("/api/_ip_test", headers={"X-Forwarded-For": "1.1.1.1, 9.9.9.9"})
    client.get("/api/_ip_test", headers={"X-Forwarded-For": "2.2.2.2, 9.9.9.9"})
    assert seen == {"9.9.9.9"}  # spoofed first entries ignored without the secret
    limiter.enabled = False
