"""
Centralised caching layer — JSON files on disk + bounded in-memory caches.

Rules this module enforces (each one fixes a bug found in the audit):

* Cache keys are sanitised before they become filenames, so user-supplied
  values can never escape the cache directory or create unbounded names.
* Every key is namespaced with ``CACHE_SCHEMA_VERSION``. Bumping it
  invalidates older files (e.g. results poisoned by an upstream outage, or
  replay data computed with the old distance bug) without manual cleanup.
* Callers can pass ``max_age`` so data for an in-progress season expires,
  while finished historical seasons can be kept indefinitely.
* ``save_cached_result`` refuses empty payloads so a provider outage is not
  persisted and served forever.
* Writes are atomic (temp file + rename) so concurrent workers never read a
  half-written file.
"""

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict

from config import API_CACHE_DIR, current_season_year

log = logging.getLogger(__name__)

CACHE_SCHEMA_VERSION = "v2"

_API_CACHE_DIR = API_CACHE_DIR
os.makedirs(_API_CACHE_DIR, exist_ok=True)

_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_.-]")
_MAX_KEY_LEN = 120

# Time-to-live presets (seconds)
TTL_CURRENT_SEASON = 15 * 60          # results can change after every session
TTL_SCHEDULE_CURRENT = 6 * 60 * 60    # calendars change rarely, but do change
TTL_PREVIOUS_SEASON = 7 * 24 * 60 * 60  # late penalties/corrections still possible


def ttl_for_season(year):
    """How long cached data for ``year`` may be served."""
    try:
        year = int(year)
    except (TypeError, ValueError):
        return TTL_CURRENT_SEASON
    current = current_season_year()
    if year >= current:
        return TTL_CURRENT_SEASON
    if year == current - 1:
        return TTL_PREVIOUS_SEASON
    return None  # older seasons are final


def safe_cache_key(raw_key):
    """
    Turn an arbitrary string into a safe, bounded filename stem.

    Characters outside ``[A-Za-z0-9_.-]`` are replaced, ``..`` sequences are
    removed, and long or altered keys get a short hash suffix so two
    different inputs can never collide.
    """
    raw_key = str(raw_key)
    cleaned = _SAFE_KEY_RE.sub("_", raw_key).replace("..", "_").strip("._")
    if cleaned != raw_key or len(cleaned) > _MAX_KEY_LEN:
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:12]
        cleaned = f"{cleaned[:_MAX_KEY_LEN]}_{digest}"
    return f"{CACHE_SCHEMA_VERSION}_{cleaned or 'empty'}"


def _cache_path(cache_key):
    path = os.path.join(_API_CACHE_DIR, f"{safe_cache_key(cache_key)}.json")
    # Defence in depth: the resolved path must stay inside the cache dir.
    root = os.path.realpath(_API_CACHE_DIR)
    if os.path.commonpath([root, os.path.realpath(path)]) != root:
        raise ValueError("cache key resolves outside the cache directory")
    return path


def is_empty_payload(data):
    """True for None / empty containers — results that must never be cached."""
    if data is None:
        return True
    if isinstance(data, (list, tuple, set, dict, str)) and len(data) == 0:
        return True
    return False


def get_cached_result(cache_key, max_age=None):
    """Read a previously-saved JSON result, or None if missing/expired/corrupt."""
    from services import metrics

    data = _read_cached_result(cache_key, max_age)
    metrics.cache_lookup("disk", data is not None)
    return data


def _read_cached_result(cache_key, max_age=None):
    path = _cache_path(cache_key)
    try:
        if max_age is not None and (time.time() - os.path.getmtime(path)) > max_age:
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("Ignoring unreadable cache file %s: %s", path, exc)
        return None
    return None if is_empty_payload(data) else data


def save_cached_result(cache_key, data):
    """Persist a JSON-serialisable result. Empty results are skipped."""
    if is_empty_payload(data):
        log.info("Not caching empty result for %s", cache_key)
        return False
    path = _cache_path(cache_key)
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(dir=_API_CACHE_DIR, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp_path, path)
        return True
    except (OSError, TypeError, ValueError) as exc:
        log.warning("Could not write cache file %s: %s", path, exc)
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


# ── Thread-safe, bounded, TTL-aware in-memory cache ─────────────────────
class MemoryCache:
    """
    Small LRU cache used by route modules.

    ``max_entries`` bounds memory; ``ttl`` (seconds) bounds staleness. The
    dict-style API (``in``, ``[]``) is kept for compatibility with existing
    route code.
    """

    _MISSING = object()

    def __init__(self, max_entries=256, ttl=None):
        self._store = OrderedDict()
        self._lock = threading.Lock()
        self.max_entries = max_entries
        self.ttl = ttl

    def _expired(self, stored_at, ttl):
        ttl = self.ttl if ttl is None else ttl
        return ttl is not None and (time.monotonic() - stored_at) > ttl

    def get(self, key, default=None, ttl=None):
        from services import metrics

        with self._lock:
            entry = self._store.get(key, self._MISSING)
            if entry is self._MISSING:
                metrics.cache_lookup("memory", False)
                return default
            stored_at, value = entry
            if self._expired(stored_at, ttl):
                del self._store[key]
                metrics.cache_lookup("memory", False)
                return default
            self._store.move_to_end(key)
            metrics.cache_lookup("memory", True)
            return value

    def set(self, key, value):
        with self._lock:
            self._store[key] = (time.monotonic(), value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self):
        with self._lock:
            self._store.clear()

    def __contains__(self, key):
        return self.get(key, self._MISSING) is not self._MISSING

    def __getitem__(self, key):
        value = self.get(key, self._MISSING)
        if value is self._MISSING:
            raise KeyError(key)
        return value

    def __setitem__(self, key, value):
        self.set(key, value)

    def __len__(self):
        with self._lock:
            return len(self._store)
