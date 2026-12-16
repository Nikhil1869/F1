"""Season standings must include sprint points and never cache partial data."""

from services.cache_service import get_cached_result


def test_standings_include_sprint_points(client, fake_f1):
    resp = client.get("/api/season/standings?year=2024")
    assert resp.status_code == 200
    body = resp.get_json()
    points = {row["driver"]: row["points"] for row in body["driverStandings"]}
    # Round 1 GP + round 2 GP + round 2 Sprint
    assert points == {"VER": 26 + 18 + 8, "NOR": 18 + 25 + 7, "LEC": 15 + 15 + 5, "HAM": 0 + 12 + 6}
    assert body["sprintsIncluded"] == 1
    assert body["complete"] is True
    assert body["leader"] == "VER"
    teams = {row["team"]: row["points"] for row in body["teamStandings"]}
    assert teams["McLaren"] == 50
    # Progression series are aligned with the round labels
    assert body["rounds"] == ["Alpha", "Beta"]
    assert all(len(v) == 2 for v in body["driverProgression"].values())
    assert body["driverProgression"]["VER"] == [26, 52]
    assert get_cached_result("standings_v2_2024") is not None
    # Only classification data is loaded — never laps or telemetry.
    assert {c[3] for c in fake_f1.calls} == {"results"}


def test_partial_season_is_flagged_and_not_written_to_disk(client, fake_f1):
    fake_f1.fail.add((2, "S"))
    body = client.get("/api/season/standings?year=2024").get_json()
    assert body["complete"] is False
    assert body["missingSessions"] == ["2:S"]
    assert get_cached_result("standings_v2_2024") is None


def test_total_outage_returns_503(client, fake_f1):
    fake_f1.fail.update({(1, "R"), (2, "R"), (2, "S")})
    resp = client.get("/api/season/standings?year=2024")
    assert resp.status_code == 503
    assert get_cached_result("standings_v2_2024") is None


def test_fastf1_silent_failure_is_not_treated_as_zero_points(client, fake_f1):
    """FastF1 returns sessions with empty results (instead of raising) when its
    sources are down. Found in the production smoke test: this produced a
    200 response with empty standings that was then cached."""
    import pandas as pd
    from tests.fakes import FakeSession

    empty = FakeSession(pd.DataFrame(columns=["Abbreviation", "TeamName", "Position", "Points"]))
    for key in list(fake_f1.sessions):
        fake_f1.sessions[key] = empty
    resp = client.get("/api/season/standings?year=2024")
    assert resp.status_code == 503
    assert get_cached_result("standings_v2_2024") is None


def test_empty_session_is_not_kept_in_memory(fake_f1):
    import pandas as pd
    import pytest
    from services import fastf1_service
    from tests.fakes import FakeSession

    fake_f1.sessions[(1, "R")] = FakeSession(pd.DataFrame(columns=["Abbreviation"]))
    with pytest.raises(fastf1_service.SessionDataUnavailable):
        fastf1_service.get_session_results(2024, 1)
    assert not fastf1_service.is_session_cached(2024, 1, level="results")


def test_h2h_outage_is_503_not_404(client, fake_f1):
    fake_f1.fail.update({(1, "R"), (2, "R")})
    resp = client.get("/api/h2h/compare?year=2024&d1=VER&d2=NOR")
    assert resp.status_code == 503


def test_h2h_compare_metrics(client, fake_f1):
    body = client.get("/api/h2h/compare?year=2024&d1=VER&d2=HAM").get_json()
    ver, ham = body["d1"]["stats"], body["d2"]["stats"]
    assert ver["wins"] == 1 and ver["points"] == 44  # GP points only (sprint excluded)
    assert ham["dnfs"] == 1 and ham["avgGrid"] == 3.0  # pit-lane start (grid 0) excluded
    assert ham["avgFinish"] == 4.0  # DNF with no classified position is excluded
    assert body["headToHead"] == {"d1Wins": 1, "d2Wins": 0}
    assert body["teammates"] is False
    assert "sprint" in body["metricNotes"]["points"].lower()
