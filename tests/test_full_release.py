"""The deployment workflow must reject paid services before any deploy call."""

import pytest

from scripts.release import deploy_full_app as release


@pytest.fixture
def release_env(monkeypatch):
    values = {
        "GITHUB_REPOSITORY": "example/F1",
        "GITHUB_REPOSITORY_ID": "42",
        "RENDER_API_KEY": "fixture",
        "VERCEL_TOKEN": "fixture",
        "RENDER_SERVICE_ID": "srv-fixture",
        "VERCEL_PROJECT_ID": "prj_fixture",
        "VERCEL_TEAM_ID": "team_fixture",
        "FULL_APP_URL": "https://example.vercel.app",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    sha = "a" * 40
    monkeypatch.setattr(release.subprocess, "check_output", lambda *args, **kwargs: sha)
    return sha


def _service(plan):
    return {
        "branch": release.BRANCH,
        "repo": "https://github.com/example/F1.git",
        "serviceDetails": {"plan": plan, "url": "https://api.onrender.com"},
    }


@pytest.mark.parametrize("host", ["render", "vercel"])
def test_release_fails_before_triggering_deployment_on_paid_plan(
    monkeypatch, release_env, host
):
    def api(service, origin, token, method, endpoint, **kwargs):
        assert method == "GET"
        if service == "Render":
            return _service("starter" if host == "render" else "free")
        return {"billing": {"plan": "pro"}}

    monkeypatch.setattr(release, "api", api)
    with pytest.raises(SystemExit, match="Free|Hobby"):
        release.main()


def test_release_pins_both_deployments_and_verifies_proxy(monkeypatch, release_env):
    calls = []

    def api(service, origin, token, method, endpoint, **kwargs):
        if method == "POST":
            calls.append((service, kwargs["json"]))
            return {"id": "dep-fixture"}
        if service == "Render":
            return (
                {"status": "live"}
                if endpoint.endswith("/dep-fixture")
                else _service("free")
            )
        if endpoint.startswith("/v2/teams/"):
            return {"billing": {"plan": "hobby"}}
        return {
            "name": "f1",
            "rootDirectory": "frontend",
            "link": {
                "type": "github",
                "repoId": 42,
                "productionBranch": release.BRANCH,
            },
        }

    class Page:
        text = "F1 Data Lab"
        headers = {"X-Frontend-Commit": release_env}

    def ready(origin, path, **kwargs):
        if path == "/":
            return Page()
        if path == "/health":
            return {"commit": release_env[:12]}
        if path == "/ready":
            return {"status": "ready"}
        if path == "/api/version":
            return {
                "commit": release_env[:12],
                "viaTrustedProxy": True,
                "accountsEnabled": True,
            }
        if path.startswith("/api/replay/laps"):
            return {"fidelity": "historical_timing_estimated_positions"}
        return {"fidelity": "full_telemetry"}

    monkeypatch.setattr(release, "api", api)
    monkeypatch.setattr(release, "check_public", ready)
    monkeypatch.setattr(
        release, "poll", lambda label, check, seconds: check() or pytest.fail(label)
    )
    release.main()
    assert calls[0] == ("Render", {"commitId": release_env})
    assert calls[1][0] == "Vercel"
    assert calls[1][1]["gitSource"]["sha"] == release_env
