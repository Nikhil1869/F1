"""
Every API path the frontend calls must exist on the backend.

Baseline bug: Lap Times called /api/laptimes/races + /api/laptimes/analyze,
Calendar called /api/calendar/schedule, and Strategy/Radar called routes that
were never registered — all returned 404, so those pages never loaded.
"""

import os
import re

import pytest
from werkzeug.exceptions import MethodNotAllowed, NotFound

FRONTEND_SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", "src")
# Matches '/api/...', "/api/..." and `/api/...` string literals.
PATH_RE = re.compile(r"""['"`](/api/[^'"`\s?]*)""")


def _frontend_api_paths():
    found = set()
    for root, _dirs, files in os.walk(FRONTEND_SRC):
        for name in files:
            if name.endswith((".js", ".jsx", ".mjs", ".ts", ".tsx")):
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    for match in PATH_RE.findall(f.read()):
                        if ":path" in match:  # route matcher patterns (src/proxy.js), not API calls
                            continue
                        # Replace template placeholders like ${jobId} with a sample value.
                        # Replay primary keys use Flask's int converter. Background jobs use strings.
                        sample = "1" if match.startswith("/api/replays/delete/") else "2024-1-R-light"
                        path = re.sub(r"\$\{[^}]+\}", sample, match)
                        found.add(path)
    return sorted(found)


PATHS = _frontend_api_paths()


def test_frontend_paths_were_found():
    assert len(PATHS) >= 15, PATHS


@pytest.mark.parametrize("path", PATHS)
def test_frontend_path_exists_on_backend(flask_app, path):
    adapter = flask_app.url_map.bind("localhost")
    for method in ("GET", "POST", "DELETE"):
        try:
            adapter.match(path, method=method)
            return
        except MethodNotAllowed:
            continue
        except NotFound:
            break
    pytest.fail(f"Frontend calls {path} but the backend has no such route")
