"""
Real-data regression test for championship standings.

Feeds the official 2024, 2025 and 2026 (to date) Grand Prix and Sprint
classifications from F1DB (tests/data/f1db, CC BY 4.0) through the app's
standings code in the shape FastF1 returns them, then compares every
position and points total with the official standings. Offline and
deterministic: the provider is replaced, the calculation is the real one.
"""

import os

import pandas as pd
import pytest

from routes import season_routes

DATA = os.path.join(os.path.dirname(__file__), "data", "f1db")
RESULTS = pd.read_csv(os.path.join(DATA, "results.csv"))
STANDINGS = pd.read_csv(os.path.join(DATA, "standings.csv"))

# Constructor totals that the FIA changed outside session classifications.
# None in 2024-2026; listed here so any future case is explicit.
KNOWN_ADJUSTMENTS = {}


class _Session:
    def __init__(self, rows):
        self.results = pd.DataFrame({
            "Abbreviation": rows["code"].tolist(),
            "TeamName": rows["team"].tolist(),
            "Points": rows["points"].astype(float).tolist(),
            # FastF1 gives "1".."20" for classified cars and a letter otherwise.
            "ClassifiedPosition": rows["classified"].astype(str).tolist(),
        })


def _fake_loader(year):
    def load(_year, rounds, session_type="R", **_kwargs):
        sel = RESULTS[(RESULTS["year"] == year) & (RESULTS["session"] == session_type)]
        return {r: _Session(sel[sel["round"] == r]) for r in rounds if not sel[sel["round"] == r].empty}
    return load


def _events(year):
    sel = RESULTS[RESULTS["year"] == year]
    sprint_rounds = set(sel[sel["session"] == "S"]["round"])
    return [{"RoundNumber": r, "EventName": f"Round {r} Grand Prix",
             "EventFormat": "sprint_qualifying" if r in sprint_rounds else "conventional"}
            for r in sorted(sel["round"].unique())]


@pytest.mark.parametrize("year", sorted(RESULTS["year"].unique()))
def test_standings_match_official_tables(monkeypatch, year):
    monkeypatch.setattr(season_routes, "load_sessions_concurrent", _fake_loader(year))
    result = season_routes.build_standings(year, _events(year))
    official = STANDINGS[STANDINGS["year"] == year]

    assert result["complete"] is True
    got_drivers = [(d["position"], d["driver"], d["points"]) for d in result["driverStandings"]]
    want_drivers = [(int(r.position), r.entry, float(r.points))
                    for r in official[official["kind"] == "driver"].itertuples()]
    assert got_drivers == want_drivers

    got_teams = [(t["position"], t["team"], t["points"]) for t in result["teamStandings"]]
    want_teams = [(int(r.position), r.entry, float(r.points))
                  for r in official[official["kind"] == "constructor"].itertuples()]
    assert got_teams == want_teams


def test_sprint_points_are_included_2024_china():
    """2024 Chinese GP weekend (round 5) was a sprint weekend: VER scored 8 + 25."""
    sel = RESULTS[(RESULTS["year"] == 2024) & (RESULTS["round"] == 5) & (RESULTS["code"] == "VER")]
    assert set(sel["session"]) == {"R", "S"}
    assert sel["points"].sum() == 33.0


def test_alphabetical_order_would_be_wrong():
    """Guards the reason for countback: 2024 P20/P21 are tied on 4 points."""
    official = STANDINGS[(STANDINGS["year"] == 2024) & (STANDINGS["kind"] == "driver")]
    tied = official[official["points"] == 4.0].sort_values("position")["entry"].tolist()
    assert tied == ["ZHO", "LAW"]
    assert sorted(tied) != tied


def test_never_classified_driver_is_not_listed(monkeypatch):
    """Official tables omit drivers with no classified finish and no points (e.g. 2017 BUT, DIR)."""
    extra = pd.DataFrame([{"year": 2024, "round": 1, "session": "R", "code": "XXX", "team": "Haas F1 Team",
                           "classified": "R", "points": 0.0}])
    data = pd.concat([RESULTS, extra], ignore_index=True)
    monkeypatch.setattr(season_routes, "load_sessions_concurrent", lambda _y, rounds, session_type="R", **_k: {
        r: _Session(data[(data.year == 2024) & (data.session == session_type) & (data["round"] == r)])
        for r in rounds if not data[(data.year == 2024) & (data.session == session_type) & (data["round"] == r)].empty})
    result = season_routes.build_standings(2024, _events(2024))
    assert "XXX" not in [d["driver"] for d in result["driverStandings"]]
    assert len(result["driverStandings"]) == 24
