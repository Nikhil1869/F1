"""
Work out the real client IP behind proxies without trusting spoofable headers.

Request path in production:  browser -> Vercel (Next.js /api rewrite) -> Render's proxy -> Gunicorn.

* Render's proxy appends the IP that connected to it, so the last
  X-Forwarded-For entry is always trustworthy (TRUSTED_PROXY_COUNT=1).
* Vercel sets X-Forwarded-For to the visitor's IP, so for traffic that really
  came through Vercel the second-to-last entry is the visitor. Anyone can call
  the Render URL directly and invent that entry, so it is trusted only when
  the request carries the shared ORIGIN_SECRET, which the Next.js server adds
  (frontend/src/proxy.js) and a browser cannot know.

The secret header is removed from the request before Flask sees it, so it is
never logged. Requests that fail the check fall back to the safe one-hop rule.
"""

import hmac

ORIGIN_HEADER = "HTTP_X_ORIGIN_SECRET"
ALWAYS_ALLOWED = ("/api/health", "/api/ready", "/health", "/ready")


class ClientIPMiddleware:
    def __init__(self, app, trusted_hops=0, origin_secret=None, require_secret=False):
        self.app = app
        self.trusted_hops = max(0, int(trusted_hops))
        self.origin_secret = origin_secret or ""
        if require_secret and len(self.origin_secret.strip()) < 32:
            raise RuntimeError("REQUIRE_ORIGIN_SECRET requires ORIGIN_SECRET with at least 32 characters.")
        self.require_secret = require_secret

    def __call__(self, environ, start_response):
        supplied = environ.pop(ORIGIN_HEADER, "")
        via_proxy = bool(self.origin_secret) and hmac.compare_digest(
            supplied.encode("utf-8"), self.origin_secret.encode("utf-8"))
        environ["f1lab.via_trusted_proxy"] = via_proxy

        if self.require_secret and not via_proxy and environ.get("PATH_INFO", "") not in ALWAYS_ALLOWED:
            body = b'{"error": "Please use the F1 Data Lab website; the API is not public."}'
            start_response("403 FORBIDDEN", [("Content-Type", "application/json"),
                                             ("Content-Length", str(len(body)))])
            return [body]

        hops = self.trusted_hops + (1 if via_proxy and self.trusted_hops else 0)
        forwarded = [p.strip() for p in environ.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if hops and len(forwarded) >= hops:
            environ["f1lab.direct_peer"] = environ.get("REMOTE_ADDR")
            environ["REMOTE_ADDR"] = forwarded[-hops]
        if self.trusted_hops:
            proto = [p.strip() for p in environ.get("HTTP_X_FORWARDED_PROTO", "").split(",") if p.strip()]
            if proto:
                environ["wsgi.url_scheme"] = proto[-1]
        return self.app(environ, start_response)
