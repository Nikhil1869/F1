"""
Load scenario for F1 Data Lab against the fixture-backed API.

Run only against a local or explicitly approved disposable server. Never
point this at FastF1/OpenF1 or at the public free-tier deployment.

A virtual user behaves like a person exploring a race: dashboard, standings,
calendar, a driver comparison, telemetry, lap times and a replay chunk, with
0.5-1.5 s of think time between requests.
"""

from locust import HttpUser, between, task

YEAR, ROUND = 2024, 1


class Visitor(HttpUser):
    wait_time = between(0.5, 1.5)

    @task(3)
    def dashboard(self):
        self.client.get("/api/data/team-points", name="dashboard")

    @task(3)
    def standings(self):
        self.client.get(f"/api/season/standings?year={YEAR}", name="standings")

    @task(2)
    def calendar(self):
        self.client.get(f"/api/calendar/season?year={YEAR}", name="calendar")

    @task(2)
    def race_overview(self):
        self.client.get(f"/api/race/overview?year={YEAR}&round={ROUND}", name="race overview")

    @task(2)
    def telemetry(self):
        self.client.get(f"/api/data/telemetry?year={YEAR}&round={ROUND}&session=Q&d1=VER&d2=LEC",
                        name="telemetry compare")

    @task(2)
    def session_drivers(self):
        self.client.get(f"/api/session/drivers?year={YEAR}&round={ROUND}&session=R", name="session drivers")

    @task(1)
    def head_to_head(self):
        self.client.get(f"/api/h2h/compare?year={YEAR}&d1=VER&d2=LEC", name="head to head")

    @task(1)
    def replay_chunk(self):
        with self.client.get(f"/api/replay/telemetry?year={YEAR}&round={ROUND}&sample_rate=5",
                             name="replay chunk", catch_response=True) as resp:
            if resp.status_code in (200, 202):
                resp.success()

    @task(1)
    def health(self):
        self.client.get("/api/health", name="health")
