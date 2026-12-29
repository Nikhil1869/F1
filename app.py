"""
Flask API for F1 Data Lab.

``create_app()`` builds a fully configured application; the module-level
``app`` object is what Gunicorn serves (``gunicorn app:app``).
"""

import gzip
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from config import APP_ENV, BASE_DIR, CACHE_DIR, Config, resolve_accounts_enabled
from services import metrics
from services.client_ip import ClientIPMiddleware
from services.runtime_security import block_unused_image_math
from services.validation import ValidationError

block_unused_image_math()


def _read_version():
    try:
        with open(os.path.join(BASE_DIR, "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip() or "0.0.0"
    except OSError:
        return "0.0.0"


API_VERSION = _read_version()
GIT_SHA = (os.getenv("RENDER_GIT_COMMIT") or os.getenv("GIT_SHA") or "")[:12] or None

log = logging.getLogger("f1lab")

# Keys whose values must never reach the logs, wherever they appear.
_REDACTED = {"password", "token", "secret", "authorization", "cookie", "session", "api_key", "apikey"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line: what free hosting log viewers search best."""

    def format(self, record):
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "env": APP_ENV,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in getattr(record, "fields", {}).items():
            entry[key] = "[redacted]" if key.lower() in _REDACTED else value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)[-4000:]
        return json.dumps(entry, default=str)


def _configure_logging(fmt):
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter() if fmt == "json" else
                             logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    logging.getLogger("fastf1").setLevel(logging.WARNING)


def _error_category(status):
    if status == 429:
        return "rate_limited"
    if status in (502, 503, 504):
        return "unavailable"
    if status >= 500:
        return "server_error"
    if status in (401, 403):
        return "auth"
    if status >= 400:
        return "client_error"
    return None


def _register_error_handlers(app):
    from services.fastf1_service import JobQueueFullError

    @app.errorhandler(ValidationError)
    def _validation(exc):
        body = {"error": exc.message}
        if exc.field:
            body["field"] = exc.field
        return jsonify(body), 400

    @app.errorhandler(JobQueueFullError)
    def _queue_full(exc):
        resp = jsonify({"error": str(exc)})
        resp.headers["Retry-After"] = "15"
        return resp, 503

    @app.errorhandler(HTTPException)
    def _http(exc):
        if exc.code == 404:
            message = "Not found."
        elif exc.code == 429:
            message = "Too many requests. Please slow down and try again shortly."
        elif exc.code == 413:
            message = "Request body too large."
        else:
            message = exc.description
        resp = jsonify({"error": message})
        resp.status_code = exc.code or 500
        if exc.code == 429:
            try:
                retry_after = int(exc.limit.limit.get_expiry())
            except Exception:
                retry_after = 60
            resp.headers["Retry-After"] = str(retry_after)
        return resp

    @app.errorhandler(Exception)
    def _unhandled(exc):
        log.exception("Unhandled error on %s %s (request %s)", request.method, request.path,
                      getattr(g, "request_id", "-"),
                      extra={"fields": {"requestId": getattr(g, "request_id", None), "route": request.path,
                                        "errorCategory": "server_error", "errorType": type(exc).__name__}})
        return jsonify({
            "error": "Something went wrong on our side. Please try again.",
            "requestId": getattr(g, "request_id", None),
        }), 500


_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


GZIP_MIN_BYTES = 1024


def _maybe_gzip(resp):
    """Compress JSON bodies over 1 KB when the client accepts gzip (telemetry: ~73% smaller)."""
    if (resp.status_code != 200 or resp.direct_passthrough or resp.mimetype != "application/json"
            or "Content-Encoding" in resp.headers
            or request.accept_encodings["gzip"] <= 0):
        return
    data = resp.get_data()
    if len(data) < GZIP_MIN_BYTES:
        return
    resp.set_data(gzip.compress(data, compresslevel=5))
    resp.headers["Content-Encoding"] = "gzip"
    resp.vary.add("Accept-Encoding")


def _register_request_hooks(app):
    @app.before_request
    def _start():
        raw_id = request.headers.get("X-Request-ID", "")
        g.request_id = raw_id[:64] if raw_id.replace("-", "").isalnum() else uuid.uuid4().hex[:12]
        g.started = time.monotonic()
        # State-changing requests with a body must be JSON. Browsers cannot send
        # application/json cross-site without a CORS preflight (which this API
        # never grants), so this blocks form-based CSRF on top of SameSite=Lax.
        if (request.method in _MUTATING and request.path.startswith("/api/")
                and (request.content_length or 0) > 0 and not request.is_json):
            return jsonify({"error": "Requests with a body must use Content-Type: application/json."}), 415
        if request.method in _MUTATING and request.path.startswith("/api/"):
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                return jsonify({"error": "Cross-site changes are forbidden."}), 403
            if request.is_json and request.get_data() and not isinstance(request.get_json(silent=True), dict):
                return jsonify({"error": "A valid JSON object is required."}), 400
        return None

    @app.after_request
    def _finish(resp):
        resp.headers["X-Request-ID"] = getattr(g, "request_id", "")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        # JSON only: nothing may be framed, scripted or loaded from these responses.
        resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if app.config.get("IS_PRODUCTION"):
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if resp.status_code >= 400:
            resp.headers["Cache-Control"] = "no-store"
        if request.path.startswith(("/api/auth/", "/api/replays/", "/api/chat")):
            resp.headers["Cache-Control"] = "private, no-store"
        _maybe_gzip(resp)
        elapsed = time.monotonic() - getattr(g, "started", time.monotonic())
        if request.path.startswith("/api/"):
            rule = request.url_rule.rule if request.url_rule else "unmatched"
            metrics.request_finished(request.method, rule, resp.status_code, elapsed)
            if request.path not in ("/api/health", "/api/ready"):
                fields = {"requestId": getattr(g, "request_id", "-"), "method": request.method,
                          "route": rule, "path": request.path, "status": resp.status_code,
                          "durationMs": round(elapsed * 1000, 1)}
                category = _error_category(resp.status_code)
                if category:
                    fields["errorCategory"] = category
                log.log(logging.WARNING if resp.status_code >= 500 else logging.INFO,
                        "request id=%s method=%s path=%s status=%s ms=%.0f", fields["requestId"],
                        request.method, request.path, resp.status_code, elapsed * 1000,
                        extra={"fields": fields})
        return resp


def _register_ops_routes(app):
    from extensions import limiter

    started = time.time()

    @app.get("/health")
    @app.get("/api/health")
    @limiter.exempt
    def health():
        """Liveness: the process is up and serving. Never calls a provider."""
        return jsonify({"status": "ok", "version": API_VERSION, "commit": GIT_SHA,
                        "time": int(time.time()), "uptimeSeconds": int(time.time() - started)})

    @app.get("/api/version")
    def version():
        return jsonify({"version": API_VERSION, "commit": GIT_SHA, "environment": APP_ENV,
                        "accountsEnabled": bool(app.config.get("ACCOUNTS_ENABLED")),
                        # For post-deployment checks: did this request come through the website?
                        "viaTrustedProxy": bool(request.environ.get("f1lab.via_trusted_proxy"))})

    @app.get("/ready")
    @app.get("/api/ready")
    @limiter.exempt
    def ready():
        """
        Readiness: can this instance do its job? Critical checks are local
        (cache disk, database when accounts are on, job queue). External
        racing-data providers are optional dependencies: they are reported
        from recent traffic and never called here.
        """
        from services.fastf1_service import job_counts

        checks = {}
        probe = os.path.join(CACHE_DIR, f".ready-{uuid.uuid4().hex}")
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(probe, "w", encoding="ascii") as fh:
                fh.write("ok")
            os.remove(probe)
            checks["cacheDisk"] = {"ok": True, "critical": True}
        except OSError as exc:
            checks["cacheDisk"] = {"ok": False, "critical": True, "error": type(exc).__name__}

        if app.config.get("ACCOUNTS_ENABLED"):
            from sqlalchemy import text

            from models import db
            try:
                db.session.execute(text('SELECT id FROM "user" LIMIT 0'))
                db.session.execute(text("SELECT user_id FROM saved_replay LIMIT 0"))
                db.session.execute(text("SELECT user_id FROM fantasy_team LIMIT 0"))
                checks["database"] = {"ok": True, "critical": True}
            except Exception as exc:
                checks["database"] = {"ok": False, "critical": True, "error": type(exc).__name__}
        else:
            checks["database"] = {"ok": True, "critical": False, "note": "accounts disabled; no database needed"}

        jobs = job_counts()
        active = jobs["byStatus"].get("pending", 0) + jobs["byStatus"].get("running", 0)
        checks["jobQueue"] = {"ok": active < jobs["maxPending"], "critical": True, "active": active,
                              "maxPending": jobs["maxPending"]}

        try:
            from ml.registry import ModelUnavailable, load_model
            try:
                _, meta = load_model()
                checks["model"] = {"ok": True, "critical": False, "version": meta.get("modelVersion")}
            except ModelUnavailable as exc:
                checks["model"] = {"ok": False, "critical": False, "note": str(exc)}
        except Exception as exc:  # pragma: no cover - import problems
            checks["model"] = {"ok": False, "critical": False, "error": type(exc).__name__}

        providers = metrics.snapshot()["providers"]
        checks["providers"] = {
            "ok": True, "critical": False,
            "note": "optional external services; not called by this check",
            "recent": {name: {"calls": p["calls"], "failures": p["failures"]} for name, p in providers.items()},
        }
        ok = all(c["ok"] for c in checks.values() if c.get("critical"))
        return jsonify({"status": "ready" if ok else "not_ready", "version": API_VERSION, "checks": checks}), \
            (200 if ok else 503)

    @app.get("/api/metrics")
    @limiter.exempt
    def metrics_view():
        token = app.config.get("METRICS_TOKEN")
        if token and request.headers.get("Authorization", "") != f"Bearer {token}":
            return jsonify({"error": "Not found."}), 404
        return jsonify({"version": API_VERSION, **metrics.snapshot()})

    @app.post("/api/client-errors")
    @limiter.limit(lambda: app.config.get("RATELIMIT_CLIENT_ERRORS", "20 per minute"))
    def client_errors():
        """Frontend runtime errors (error boundary). Logged, never stored."""
        data = request.get_json(silent=True) or {}
        fields = {
            "requestId": getattr(g, "request_id", None),
            "errorCategory": "frontend_exception",
            "page": str(data.get("page", ""))[:200],
            "message": str(data.get("message", ""))[:500],
            "digest": str(data.get("digest", ""))[:64],
            "stack": str(data.get("stack", ""))[:2000],
        }
        metrics.client_error()
        log.warning("frontend exception on %s: %s", fields["page"], fields["message"], extra={"fields": fields})
        return "", 204


def _register_blueprints(app):
    from routes.async_routes import async_bp
    from routes.auth_routes import auth_bp
    from routes.calendar_routes import calendar_bp
    from routes.catalog_routes import catalog_bp
    from routes.chat_routes import chat_bp
    from routes.data_routes import data_bp
    from routes.fantasy_routes import fantasy_bp
    from routes.h2h_routes import h2h_bp
    from routes.laptimes_routes import laptimes_bp
    from routes.ml_routes import ml_bp
    from routes.race_routes import race_bp
    from routes.radar_routes import radar_bp
    from routes.replay_routes import replay_bp
    from routes.season_routes import season_bp
    from routes.strategy_routes import strategy_bp

    for bp in (data_bp, ml_bp, chat_bp, replay_bp, season_bp, fantasy_bp, auth_bp, h2h_bp,
               laptimes_bp, calendar_bp, race_bp, strategy_bp, radar_bp, async_bp, catalog_bp):
        app.register_blueprint(bp)
    _register_ops_routes(app)


def _start_prewarm(app):
    def _prewarm():
        try:
            from services.fastf1_service import get_session_results
            log.info("Pre-warm: loading 2024 round 1 results")
            get_session_results(2024, 1)
            log.info("Pre-warm: done")
        except Exception:
            log.warning("Pre-warm failed (non-fatal)", exc_info=True)

    threading.Thread(target=_prewarm, name="prewarm", daemon=True).start()


def create_app(config_object=Config, overrides=None):
    _configure_logging(getattr(config_object, "LOG_FORMAT", "text"))
    from services.fastf1_service import init_cache
    init_cache(CACHE_DIR)

    app = Flask(__name__)
    app.config.from_object(config_object)
    if overrides:
        app.config.update(overrides)
    if app.config.get("ACCOUNTS_ENABLED") is None:
        app.config["ACCOUNTS_ENABLED"] = resolve_accounts_enabled(
            app.config["SQLALCHEMY_DATABASE_URI"], is_production=app.config.get("IS_PRODUCTION"))

    # Client IP for rate limiting and logs: trusts TRUSTED_PROXY_COUNT hops
    # (Render's proxy), plus Vercel's hop only for requests carrying the
    # shared ORIGIN_SECRET. A fixed higher count would let anyone calling the
    # API directly spoof their IP. See services/client_ip.py.
    proxies = int(app.config.get("TRUSTED_PROXY_COUNT", 0) or 0)
    app.wsgi_app = ClientIPMiddleware(app.wsgi_app, proxies, app.config.get("ORIGIN_SECRET", ""),
                                      app.config.get("REQUIRE_ORIGIN_SECRET", False))

    from extensions import limiter
    from models import db, login_manager

    db.init_app(app)
    login_manager.init_app(app)
    limiter.init_app(app)

    _register_error_handlers(app)
    _register_request_hooks(app)
    _register_blueprints(app)

    if app.config["ACCOUNTS_ENABLED"] and not app.config.get("IS_PRODUCTION"):
        with app.app_context():
            db.create_all()

    if app.config.get("PREWARM_ON_START"):
        _start_prewarm(app)

    log.info("startup version=%s env=%s accounts=%s proxies=%s origin_secret=%s", API_VERSION, APP_ENV,
             app.config["ACCOUNTS_ENABLED"], proxies, bool(app.config.get("ORIGIN_SECRET")),
             extra={"fields": {"event": "startup", "version": API_VERSION, "commit": GIT_SHA}})
    return app


app = create_app()


if __name__ == "__main__":
    if app.config["IS_PRODUCTION"]:
        raise SystemExit("Use gunicorn -c gunicorn.conf.py app:app in production.")
    from services.fastf1_service import prevent_terminal_prompts

    prevent_terminal_prompts()
    app.run(host="127.0.0.1", port=5000, debug=app.config["DEBUG"], threaded=True)
