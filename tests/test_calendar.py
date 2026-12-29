"""Calendar status and countdown are computed per request in UTC."""

from services.data_provider import DataProvider
from tests.fakes import utc

ENTRIES = [
    {"round": 1, "name": "Alpha Grand Prix", "country": "Bahrain", "date": "2026-03-01",
     "raceStartUtc": "2026-03-01T15:00:00+00:00", "gmtOffset": "+03:00", "session_key": 11},
    {"round": 2, "name": "Beta Grand Prix", "country": "Japan", "date": "2026-04-05",
     "raceStartUtc": "2026-04-05T05:00:00+00:00", "gmtOffset": "+09:00", "session_key": 12},
    {"round": 3, "name": "Gamma Grand Prix", "country": "Italy", "date": "2026-05-10",
     "raceStartUtc": "2026-05-10T13:00:00+00:00", "gmtOffset": "+02:00", "session_key": 13},
]


def _provider(monkeypatch, podium=None, fail=False):
    p = DataProvider()
    monkeypatch.setattr(p, "get_schedule_entries", lambda year: [dict(e, source="OpenF1") for e in ENTRIES])

    def podium_for(year, entry):
        if fail:
            raise RuntimeError("not published")
        return podium or [{"driver": "VER", "team": "RBR"}, {"driver": "NOR", "team": "MCL"},
                          {"driver": "LEC", "team": "FER"}], "OpenF1"

    monkeypatch.setattr(p, "_podium_for", podium_for)
    return p


def test_status_and_countdown_follow_the_clock(monkeypatch):
    p = _provider(monkeypatch)
    now = utc(2026, 4, 5, 4, 0, 0)  # one hour before round 2
    data = p.get_calendar_data(2026, now=now)
    assert [r["status"] for r in data["races"]] == ["completed", "next", "upcoming"]
    assert data["nextRace"]["round"] == 2
    assert data["nextRace"]["countdownSeconds"] == 3600
    assert data["nextRace"]["raceStartUtc"] == "2026-04-05T05:00:00Z"
    assert data["nextRace"]["gmtOffset"] == "+09:00"
    assert data["races"][0]["winner"] == "VER"
    assert data["generatedAt"] == "2026-04-05T04:00:00Z"

    later = p.get_calendar_data(2026, now=utc(2026, 4, 5, 9, 0, 0))  # after round 2 + 3h
    assert [r["status"] for r in later["races"]] == ["completed", "completed", "next"]


def test_race_in_progress_is_not_marked_completed(monkeypatch):
    p = _provider(monkeypatch)
    data = p.get_calendar_data(2026, now=utc(2026, 4, 5, 6, 0, 0))  # 1h after start
    assert data["races"][1]["status"] == "next"
    assert data["nextRace"]["countdownSeconds"] == 0


def test_missing_results_are_flagged_pending_not_blank(monkeypatch):
    p = _provider(monkeypatch, fail=True)
    data = p.get_calendar_data(2026, now=utc(2026, 6, 1))
    assert data["resultsPending"] == 3
    assert all(r["resultsPending"] and r["winner"] is None for r in data["races"])


def test_results_budget_bounds_request_time(monkeypatch):
    p = _provider(monkeypatch)
    data = p.get_calendar_data(2026, now=utc(2026, 6, 1), results_budget_s=0)
    assert data["resultsPending"] == 3


def test_recorded_podium_does_not_call_the_provider(monkeypatch):
    p = _provider(monkeypatch, fail=True)
    monkeypatch.setattr(p, "get_schedule_entries", lambda year: [
        {**ENTRIES[0], "name": "Bahrain Grand Prix", "date": "2024-03-02",
         "raceStartUtc": "2024-03-02T15:00:00Z", "source": "OpenF1"},
    ])
    data = p.get_calendar_data(2024, now=utc(2024, 3, 3), results_budget_s=0)
    assert data["sources"] == ["F1DB", "OpenF1"]
    assert data["resultsPending"] == 0
    assert [row["driver"] for row in data["races"][0]["podium"]] == ["VER", "PER", "SAI"]


def test_calendar_route_never_caches_response(client, monkeypatch):
    from services import data_provider
    monkeypatch.setattr(data_provider.provider, "get_calendar_data",
                        lambda year: {"year": year, "races": [], "nextRace": None})
    resp = client.get("/api/calendar/season?year=2024")
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"


def test_calendar_unavailable_is_503(client, monkeypatch):
    from services import data_provider
    monkeypatch.setattr(data_provider.provider, "get_calendar_data", lambda year: None)
    assert client.get("/api/calendar/season?year=2024").status_code == 503


def test_fastf1_schedule_fallback_carries_utc_and_offset(fake_f1):
    entries = DataProvider()._fastf1_schedule_to_list(2024)
    assert entries[0]["raceStartUtc"] == "2024-03-02T15:00:00Z"
    assert entries[0]["gmtOffset"] == "+03:00"
    assert entries[1]["gmtOffset"] == "+08:00"
