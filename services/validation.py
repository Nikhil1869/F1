"""
Request-parameter validation shared by every route.

Each helper either returns a clean value or raises ``ValidationError``, which
the app-level error handler turns into a JSON 400 response. Validating early
means bad input can never reach FastF1 / OpenF1, a cache filename, or a
background job.
"""

import re

from config import MIN_SUPPORTED_YEAR, current_season_year

MAX_ROUND = 30

# FastF1 session identifiers we expose publicly.
SESSION_TYPES = {"R", "Q", "S", "SQ", "SS", "FP1", "FP2", "FP3"}

# Replay sampling choices. A whitelist (rather than any positive int) keeps
# the number of distinct expensive replay jobs bounded.
REPLAY_SAMPLE_RATES = {2, 5, 10}

_DRIVER_CODE_RE = re.compile(r"^[A-Z]{3}$")
_EVENT_NAME_RE = re.compile(r"^[\w .'\-À-ÿ]{3,80}$")


class ValidationError(ValueError):
    """Raised for client input that fails validation (→ HTTP 400)."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


def _raw(args, name, default):
    value = args.get(name, default)
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    return value


def parse_int(args, name, default, minimum, maximum):
    value = _raw(args, name, default)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{name}' must be a whole number.", name)
    if not (minimum <= number <= maximum):
        raise ValidationError(f"'{name}' must be between {minimum} and {maximum}.", name)
    return number


def parse_year(args, name="year", default=None, minimum=MIN_SUPPORTED_YEAR):
    default = current_season_year() if default is None else default
    return parse_int(args, name, default, minimum, current_season_year())


def parse_round(args, name="round", default=1):
    return parse_int(args, name, default, 1, MAX_ROUND)


def parse_session_type(args, name="session", default="R"):
    value = str(_raw(args, name, default)).strip().upper()
    if value not in SESSION_TYPES:
        allowed = ", ".join(sorted(SESSION_TYPES))
        raise ValidationError(f"'{name}' must be one of: {allowed}.", name)
    return value


def parse_driver_code(args, name, default=None):
    value = str(_raw(args, name, default) or "").strip().upper()
    if not _DRIVER_CODE_RE.match(value):
        raise ValidationError(f"'{name}' must be a three-letter driver code such as VER.", name)
    return value


def parse_driver_list(args, name="drivers", default="", min_count=2, max_count=3):
    raw = str(_raw(args, name, default) or "")
    codes = [c.strip().upper() for c in raw.split(",") if c.strip()]
    if not (min_count <= len(codes) <= max_count):
        raise ValidationError(f"'{name}' must list {min_count}-{max_count} driver codes.", name)
    for code in codes:
        if not _DRIVER_CODE_RE.match(code):
            raise ValidationError(f"'{code}' is not a valid three-letter driver code.", name)
    if len(set(codes)) != len(codes):
        raise ValidationError("Each driver can only be selected once.", name)
    return codes


def parse_choice(args, name, default, choices, cast=str):
    value = _raw(args, name, default)
    try:
        value = cast(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{name}' has an invalid value.", name)
    if value not in choices:
        allowed = ", ".join(str(c) for c in sorted(choices))
        raise ValidationError(f"'{name}' must be one of: {allowed}.", name)
    return value


def parse_bool(args, name, default=False):
    value = _raw(args, name, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def parse_event_name(args, name="event_name", default=None):
    value = str(_raw(args, name, default) or "").strip()
    if not _EVENT_NAME_RE.match(value):
        raise ValidationError(f"'{name}' is not a valid Grand Prix name.", name)
    return value
