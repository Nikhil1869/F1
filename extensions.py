"""
Flask extensions shared across blueprints.

Kept in their own module so route files can import them without importing
``app`` (which would create circular imports).
"""

from flask import current_app
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# Limits come from config (RATELIMIT_* keys) so they can be tuned per
# environment without code changes. Storage is in-memory per worker by
# default; set RATELIMIT_STORAGE_URI=redis://... to share across workers.
limiter = Limiter(key_func=get_remote_address, headers_enabled=True)


def expensive_limit():
    """For endpoints that load sessions, train models, or build replays."""
    return current_app.config.get("RATELIMIT_EXPENSIVE", "10 per minute")


def chat_limit():
    return current_app.config.get("RATELIMIT_CHAT", "10 per minute")


def auth_limit():
    return current_app.config.get("RATELIMIT_AUTH", "10 per minute")
