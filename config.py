"""
Central configuration.

Everything that differs between a developer laptop and the public deployment
is read from environment variables here, so no other module needs to call
os.getenv directly.
"""

import logging
import os
import secrets
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.getenv("F1LAB_CACHE_DIR", os.path.join(BASE_DIR, "fastf1_cache"))
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
PRECOMPUTED_DIR = os.getenv("F1LAB_PRECOMPUTED_DIR", os.path.join(BASE_DIR, "precomputed"))

# ── Cache sub-directories ───────────────────────────────────────────────
API_CACHE_DIR = os.path.join(CACHE_DIR, "api_results")
REPLAY_CACHE_DIR = os.path.join(CACHE_DIR, "replay_cache")

# ── Defaults ────────────────────────────────────────────────────────────
DEFAULT_YEAR = 2024
DEFAULT_ROUND = 1

# FastF1 has usable lap/telemetry data from 2018 onwards.
MIN_SUPPORTED_YEAR = 2018


def current_season_year():
    """The calendar year in UTC — used as the upper bound for season inputs."""
    return datetime.now(timezone.utc).year


# ── ML constants ────────────────────────────────────────────────────────
BASELINE_RACE_LIMIT = 10
ADVANCED_RACE_LIMIT = 15
TEST_SIZE = 0.2
RANDOM_STATE = 42

# ── Telemetry ───────────────────────────────────────────────────────────
TELEMETRY_STEP = 5

# ── OpenF1 API ──────────────────────────────────────────────────────────
OPENF1_BASE_URL = os.getenv("OPENF1_BASE_URL", "https://api.openf1.org/v1")
OPENF1_TIMEOUT = int(os.getenv("OPENF1_TIMEOUT", "10"))
# OpenF1's docs (checked 2026-11-27) publish no numeric limit for free
# historical access. These are conservative defaults, not provider facts —
# tune them with environment variables instead of editing code.
OPENF1_RATE_PER_SECOND = int(os.getenv("OPENF1_RATE_PER_SECOND", "3"))
OPENF1_RATE_PER_MINUTE = int(os.getenv("OPENF1_RATE_PER_MINUTE", "30"))
OPENF1_MAX_RETRIES = int(os.getenv("OPENF1_MAX_RETRIES", "3"))
OPENF1_MAX_CONNECT_RETRIES = int(os.getenv("OPENF1_MAX_CONNECT_RETRIES", "1"))

# ── Data source preference ──────────────────────────────────────────────
DATA_SOURCE_PREFER = os.getenv("DATA_SOURCE_PREFER", "auto")


def _env_bool(name, default=False):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# "production" turns on every safety check below. Anything else is treated
# as development. FLASK_ENV is accepted for backwards compatibility with the
# existing render.yaml / .env files.
APP_ENV = (os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "development").strip().lower()
IS_PRODUCTION = APP_ENV == "production"

# Values that must never be accepted as a real secret: they are public in
# this repository's history and docs.
KNOWN_INSECURE_SECRETS = {
    "",
    "dev-secret-key",
    "change-me-to-something-random",
    "changeme",
    "secret",
}


def resolve_secret_key(raw=None, is_production=None):
    """
    Return the Flask SECRET_KEY to use.

    * Production: the key must be set and must not be a known public default,
      otherwise anyone could forge a signed session cookie and log in as any
      user. Startup fails loudly instead of running insecurely.
    * Development: if unset, a random per-process key is generated. Sessions
      then reset on restart, which is harmless locally.
    """
    raw = os.getenv("SECRET_KEY") if raw is None else raw
    is_production = IS_PRODUCTION if is_production is None else is_production
    value = (raw or "").strip()

    if value in KNOWN_INSECURE_SECRETS or len(value) < 32:
        if is_production:
            raise RuntimeError(
                "SECRET_KEY is missing, too short (<32 chars) or a known public "
                "default. Set a long random SECRET_KEY before starting in production."
            )
        if value:
            log.warning("SECRET_KEY looks insecure; using a random development key instead.")
        return secrets.token_urlsafe(48)
    return value


def database_uri(value, *, neon_direct=False):
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        url = make_url(value)
        if url.drivername == "sqlite":
            return value
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"} and url.database:
            if (url.host or "").lower().endswith((".neon.tech", ".neon.build")):
                if neon_direct:
                    # PgBouncer uses transaction pooling. Alembic needs a direct connection.
                    endpoint, _, region = url.host.lower().partition(".")
                    url = url.set(host=f"{endpoint.removesuffix('-pooler')}.{region}")
                url = url.update_query_dict({"sslmode": "verify-full", "sslrootcert": "system",
                                             "connect_timeout": "10", "channel_binding": "require"})
            return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
    except (ArgumentError, ValueError):
        pass
    raise RuntimeError("DATABASE_URL must reference SQLite or a named PostgreSQL database.")


class Config:
    APP_ENV = APP_ENV
    IS_PRODUCTION = IS_PRODUCTION
    SECRET_KEY = resolve_secret_key()
    DEBUG = _env_bool("FLASK_DEBUG", False) and not IS_PRODUCTION
    PROPAGATE_EXCEPTIONS = False

    # Session cookie hardening. The browser only ever talks to the Next.js
    # origin (API calls are proxied), so the cookie is first-party.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = IS_PRODUCTION

    SQLALCHEMY_DATABASE_URI = database_uri(os.getenv(
        "DATABASE_URL", "sqlite:///" + os.path.join(BASE_DIR, "f1lab.db")
    ))
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    if SQLALCHEMY_DATABASE_URI.startswith("postgresql+"):
        SQLALCHEMY_ENGINE_OPTIONS.update(pool_size=2, max_overflow=2, pool_timeout=10,
                                         pool_recycle=240, connect_args={"prepare_threshold": None})
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Accounts exist only for saved replays. On free hosting the disk is
    # ephemeral and no durable database is configured, so the public demo
    # runs read-only: accounts are OFF in production unless explicitly
    # enabled with a durable database (see resolve_accounts_enabled).
    ACCOUNTS_ENABLED = None  # resolved in create_app()
    # Signed session cookies expire server-side after this many seconds.
    PERMANENT_SESSION_LIFETIME = int(os.getenv("SESSION_LIFETIME_SECONDS", str(7 * 24 * 3600)))

    # Reject request bodies larger than 64 KB — no endpoint needs more.
    MAX_CONTENT_LENGTH = 64 * 1024

    # ── AI chat (server-side only; never exposed to the browser) ─────────
    LLM_API_KEY = os.getenv("LLM_API_KEY", "")
    LLM_API_URL = os.getenv("LLM_API_URL", "https://api.groq.com/openai/v1/chat/completions")
    LLM_MODEL = os.getenv("LLM_MODEL", "llama-3.1-8b-instant")
    LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
    CHAT_MAX_MESSAGE_CHARS = int(os.getenv("CHAT_MAX_MESSAGE_CHARS", "500"))

    # ── Rate limiting (per client IP, per worker process) ────────────────
    RATELIMIT_ENABLED = _env_bool("RATELIMIT_ENABLED", True)
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_DEFAULT = os.getenv("RATELIMIT_DEFAULT", "120 per minute")
    RATELIMIT_EXPENSIVE = os.getenv("RATELIMIT_EXPENSIVE", "10 per minute")
    RATELIMIT_CHAT = os.getenv("RATELIMIT_CHAT", "10 per minute")
    RATELIMIT_AUTH = os.getenv("RATELIMIT_AUTH", "10 per minute")

    # Number of reverse proxies in front of Flask (Render = 1). Used so the
    # rate limiter sees the real client IP instead of the proxy's.
    TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "1" if IS_PRODUCTION else "0"))
    # Shared with the Next.js server (never NEXT_PUBLIC_*). When it matches,
    # the visitor IP forwarded by Vercel is trusted; see services/client_ip.py.
    ORIGIN_SECRET = os.getenv("ORIGIN_SECRET", "")
    # Reject API calls that did not come through the website (health checks excepted).
    REQUIRE_ORIGIN_SECRET = _env_bool("REQUIRE_ORIGIN_SECRET", False)

    # ── Background work ──────────────────────────────────────────────────
    PREWARM_ON_START = _env_bool("PREWARM_ON_START", False)

    # ── Observability ────────────────────────────────────────────────────
    # "json" (one JSON object per line, default in production) or "text".
    LOG_FORMAT = os.getenv("LOG_FORMAT", "json" if IS_PRODUCTION else "text").strip().lower()
    # If set, GET /api/metrics requires "Authorization: Bearer <token>".
    METRICS_TOKEN = os.getenv("METRICS_TOKEN", "")
    # Frontend runtime errors reported to POST /api/client-errors.
    RATELIMIT_CLIENT_ERRORS = os.getenv("RATELIMIT_CLIENT_ERRORS", "20 per minute")


def resolve_accounts_enabled(database_uri, is_production=None, raw=None):
    """
    Decide whether sign-in and saved replays are offered.

    * ACCOUNTS_ENABLED unset: on in development, off in production.
    * Production with accounts on requires a non-SQLite DATABASE_URL, because
      a SQLite file on free hosting is deleted on every redeploy. Startup
      fails instead of silently losing user accounts.
    """
    is_production = IS_PRODUCTION if is_production is None else is_production
    raw = os.getenv("ACCOUNTS_ENABLED") if raw is None else raw
    enabled = (not is_production) if raw in (None, "") else str(raw).strip().lower() in {"1", "true", "yes", "on"}
    if enabled and is_production and not str(database_uri).startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
        raise RuntimeError(
            "ACCOUNTS_ENABLED=true needs a durable database in production. Set DATABASE_URL to a "
            "PostgreSQL database (and install psycopg), or leave accounts disabled."
        )
    return enabled
