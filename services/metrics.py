"""
Lightweight in-process metrics for a single-worker free-tier deployment.

Counters and a bounded sample of recent latencies per route, provider call
counts and latencies, cache hit rates, job durations and process memory.
Everything is kept in memory, costs a few microseconds per request, resets
when the process restarts and is exposed at GET /api/metrics. No user data,
IP addresses or request bodies are stored.
"""

import os
import sys
import threading
import time

try:
    import resource
except ImportError:
    resource = None
from collections import defaultdict, deque

_SAMPLES = 500
_lock = threading.Lock()
_started = time.time()


def _new_series():
    return {"count": 0, "errors": 0, "samples": deque(maxlen=_SAMPLES)}


_routes = defaultdict(_new_series)          # "GET /api/x" -> series
_status = defaultdict(int)                  # "2xx" -> count
_providers = defaultdict(lambda: {"calls": 0, "failures": 0, "fromCache": 0, "samples": deque(maxlen=_SAMPLES)})
_cache = defaultdict(lambda: {"hits": 0, "misses": 0})
_jobs = defaultdict(lambda: {"ok": 0, "failed": 0, "errors": defaultdict(int), "samples": deque(maxlen=200)})
_client_errors = {"count": 0}


def reset():
    """Tests only."""
    with _lock:
        for store in (_routes, _status, _providers, _cache, _jobs):
            store.clear()
        _client_errors["count"] = 0


def request_finished(method, rule, status_code, seconds):
    key = f"{method} {rule}"
    with _lock:
        series = _routes[key]
        series["count"] += 1
        if status_code >= 500:
            series["errors"] += 1
        series["samples"].append(seconds)
        _status[f"{status_code // 100}xx"] += 1


def provider_call(provider, seconds, ok=True, cached=False):
    with _lock:
        p = _providers[provider]
        p["calls"] += 1
        p["failures"] += 0 if ok else 1
        p["fromCache"] += 1 if cached else 0
        if not cached:
            p["samples"].append(seconds)


def cache_lookup(layer, hit):
    with _lock:
        _cache[layer]["hits" if hit else "misses"] += 1


def job_finished(kind, seconds, ok=True, error=None):
    with _lock:
        j = _jobs[kind]
        j["ok" if ok else "failed"] += 1
        if error:
            j["errors"][error] += 1
        j["samples"].append(seconds)


def client_error():
    with _lock:
        _client_errors["count"] += 1


def _percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


def _ms(value):
    return None if value is None else round(value * 1000, 1)



def memory():
    """Return current and peak process memory in MiB."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("page_fault_count", wintypes.DWORD),
                ("peak_working_set", ctypes.c_size_t),
                ("working_set", ctypes.c_size_t),
                ("quota_peak_paged", ctypes.c_size_t),
                ("quota_paged", ctypes.c_size_t),
                ("quota_peak_nonpaged", ctypes.c_size_t),
                ("quota_nonpaged", ctypes.c_size_t),
                ("pagefile_usage", ctypes.c_size_t),
                ("peak_pagefile_usage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)

        get_process = ctypes.windll.kernel32.GetCurrentProcess
        get_process.restype = wintypes.HANDLE

        get_memory = ctypes.windll.psapi.GetProcessMemoryInfo
        get_memory.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        get_memory.restype = wintypes.BOOL

        if get_memory(
            get_process(), ctypes.byref(counters), counters.cb
        ):
            return {
                "rssMb": round(counters.working_set / 1048576, 1),
                "peakRssMb": round(
                    counters.peak_working_set / 1048576, 1
                ),
            }

        return {"rssMb": None, "peakRssMb": None}

    current = None
    try:
        with open(
            f"/proc/{os.getpid()}/status", encoding="ascii"
        ) as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    current = round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass

    peak = None
    if resource is not None:
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1048576 if sys.platform == "darwin" else 1024
        peak = round(value / divisor, 1)

    return {"rssMb": current, "peakRssMb": peak}

def snapshot():
    with _lock:
        routes = {
            key: {"count": s["count"], "errors5xx": s["errors"],
                  "p50Ms": _ms(_percentile(s["samples"], 0.5)), "p95Ms": _ms(_percentile(s["samples"], 0.95))}
            for key, s in sorted(_routes.items())
        }
        providers = {
            name: {"calls": p["calls"], "failures": p["failures"], "fromHttpCache": p["fromCache"],
                   "p50Ms": _ms(_percentile(p["samples"], 0.5)), "p95Ms": _ms(_percentile(p["samples"], 0.95))}
            for name, p in _providers.items()
        }
        caches = {
            layer: {**c, "hitRate": round(c["hits"] / (c["hits"] + c["misses"]), 3) if c["hits"] + c["misses"] else None}
            for layer, c in _cache.items()
        }
        jobs = {
            kind: {"ok": j["ok"], "failed": j["failed"], "errors": dict(j["errors"]),
                   "p50Seconds": _percentile(j["samples"], 0.5), "maxSeconds": max(j["samples"]) if j["samples"] else None}
            for kind, j in _jobs.items()
        }
        total = sum(_status.values())
        errors = _status.get("5xx", 0)
        return {
            "uptimeSeconds": int(time.time() - _started),
            "requests": {"total": total, "byStatus": dict(_status),
                         "errorRate5xx": round(errors / total, 4) if total else None},
            "routes": routes,
            "providers": providers,
            "caches": caches,
            "jobs": jobs,
            "clientErrors": _client_errors["count"],
            "memory": memory(),
        }
