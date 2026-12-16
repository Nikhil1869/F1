"""
Gunicorn settings for the Flask API.

Why these values:
* One worker process with threads. FastF1 sessions are large in-memory
  objects, and the async session-loading jobs keep their status in process
  memory, so a single process avoids duplicate downloads and "job not found"
  errors when a poll lands on a different worker. Threads give concurrency
  for the many I/O-bound requests.
* A generous timeout: even with background jobs, some endpoints load a
  season's classifications on a cold cache. Default sync workers (30 s)
  killed these requests mid-load.
* Flask-SocketIO/eventlet were removed: no Socket.IO events were ever
  registered, and the standard gthread worker is simpler and maintained.
"""

import os

bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"
workers = int(os.getenv("WEB_CONCURRENCY", "1"))
if workers != 1:
    raise RuntimeError("Use one worker until session and job state are shared across processes.")
worker_class = "gthread"
threads = int(os.getenv("GUNICORN_THREADS", "8"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
# Recycle the worker periodically to cap memory growth from data libraries.
# Recycling the only worker drops every in-memory FastF1 session and job
# status and stalls requests for ~2 s (measured: p99 2.3 s at 25 users with
# 1000). Memory stayed flat over 2,300 requests (docs/PERFORMANCE_REPORT.md),
# so recycling is a rare safety valve, not routine.
max_requests = int(os.getenv("GUNICORN_MAX_REQUESTS", "10000"))
max_requests_jitter = 1000
accesslog = "-"
access_log_format = '%(h)s %(m)s %(U)s %(s)s %(D)s'
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOGLEVEL", "info")
forwarded_allow_ips = os.getenv("FORWARDED_ALLOW_IPS", "*")
