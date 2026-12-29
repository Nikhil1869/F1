"""Deploy a CI-verified GitHub revision to the configured free services."""

import os
import re
import subprocess
import time
from urllib.parse import urlsplit

import requests

BRANCH = "nikhil/f1-production-ready"


def required(name, pattern):
    value = os.environ.get(name, "")
    if not re.fullmatch(pattern, value):
        raise SystemExit(f"Missing or invalid configuration for {name}.")
    return value


def api(service, origin, token, method, endpoint, **kwargs):
    try:
        response = requests.request(
            method,
            f"{origin}{endpoint}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=25,
            allow_redirects=False,
            **kwargs,
        )
        if response.status_code not in (200, 201, 202):
            raise SystemExit(
                f"{service} {method} returned HTTP {response.status_code}."
            )
        return response.json()
    except (requests.RequestException, ValueError):
        raise SystemExit(f"{service} returned an unreadable response.") from None


def poll(label, check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(8)
    raise SystemExit(f"Timed out waiting for {label}.")


def check_public(origin, path, *, json_result=True):
    try:
        response = requests.get(origin + path, timeout=12, allow_redirects=False)
        if response.status_code == 200:
            return response.json() if json_result else response
    except (requests.RequestException, ValueError):
        pass
    return None


def validate_origin(value, suffix):
    host = urlsplit(value).hostname or ""
    if not host.endswith(suffix) or value != f"https://{host}":
        raise SystemExit(f"Expected a provider HTTPS origin ending in {suffix}.")
    return value


def main():
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise SystemExit("Could not verify the checkout revision.")
    repo_id = int(required("GITHUB_REPOSITORY_ID", r"\d+"))
    backend_id = required("RENDER_SERVICE_ID", r"srv-[a-z0-9]+")
    project_id = required("VERCEL_PROJECT_ID", r"prj_[a-zA-Z0-9]+")
    team_id = required("VERCEL_TEAM_ID", r"team_[a-zA-Z0-9]+")
    site = validate_origin(os.environ.get("FULL_APP_URL", ""), ".vercel.app")
    render_key = required("RENDER_API_KEY", r"[^\s]+")
    vercel_key = required("VERCEL_TOKEN", r"[^\s]+")

    def render(method, endpoint, **kwargs):
        return api(
            "Render", "https://api.render.com", render_key, method, endpoint, **kwargs
        )

    def vercel(method, endpoint, **kwargs):
        return api(
            "Vercel",
            "https://api.vercel.com",
            vercel_key,
            method,
            endpoint,
            params={"teamId": team_id},
            **kwargs,
        )

    service_path = f"/v1/services/{backend_id}"
    service = render("GET", service_path)
    details = service.get("serviceDetails") or {}
    expected_repo = "https://github.com/" + required(
        "GITHUB_REPOSITORY", r"[\w.-]+/[\w.-]+"
    )
    if (
        details.get("plan") != "free"
        or service.get("branch") != BRANCH
        or (service.get("repo") or "").removesuffix(".git").lower()
        != expected_repo.lower()
    ):
        raise SystemExit(
            "Render must use a Free web service linked to the candidate branch."
        )
    backend = validate_origin(details.get("url", ""), ".onrender.com")
    team = vercel("GET", f"/v2/teams/{team_id}")
    if (team.get("billing") or {}).get("plan") != "hobby":
        raise SystemExit("Vercel must use a Hobby team.")
    project = vercel("GET", f"/v9/projects/{project_id}")
    link = project.get("link") or {}
    if (
        project.get("rootDirectory") != "frontend"
        or link.get("type") != "github"
        or str(link.get("repoId")) != str(repo_id)
        or link.get("productionBranch") != BRANCH
    ):
        raise SystemExit(
            "Vercel must be linked to the frontend directory on the candidate branch."
        )

    deployment = render("POST", service_path + "/deploys", json={"commitId": sha})
    deployment_id = deployment["id"]
    if not re.fullmatch(r"dep-[a-z0-9]+", deployment_id):
        raise SystemExit("Unexpected Render deployment identifier.")

    def render_ready():
        status = render("GET", service_path + f"/deploys/{deployment_id}").get("status")
        if status in {
            "build_failed",
            "update_failed",
            "canceled",
            "deactivated",
            "pre_deploy_failed",
        }:
            raise SystemExit(f"Render deploy stopped with status {status}.")
        if status != "live":
            return False
        health = check_public(backend, "/health") or {}
        ready = check_public(backend, "/ready") or {}
        return health.get("commit") == sha[:12] and ready.get("status") == "ready"

    poll("the verified Render revision", render_ready, 600)
    vercel(
        "POST",
        "/v13/deployments",
        json={
            "name": project["name"],
            "project": project_id,
            "target": "production",
            "gitSource": {
                "type": "github",
                "repoId": repo_id,
                "ref": BRANCH,
                "sha": sha,
            },
        },
    )

    def frontend_ready():
        page = check_public(site, "/", json_result=False)
        version = check_public(site, "/api/version") or {}
        timing = check_public(site, "/api/replay/laps?year=2014&round=1") or {}
        telemetry = (
            check_public(site, "/api/replay/telemetry?year=2024&round=5&chunk=0") or {}
        )
        return bool(
            page is not None
            and "F1 Data Lab" in page.text
            and page.headers.get("X-Frontend-Commit") == sha
            and version.get("commit") == sha[:12]
            and version.get("viaTrustedProxy")
            and version.get("accountsEnabled")
            and timing.get("fidelity") == "historical_timing_estimated_positions"
            and telemetry.get("fidelity") == "full_telemetry"
        )

    poll("the public frontend and both replay formats", frontend_ready, 600)
    print(f"Verified the F1 Data Lab frontend and backend at {site} ({sha}).")


if __name__ == "__main__":
    main()
