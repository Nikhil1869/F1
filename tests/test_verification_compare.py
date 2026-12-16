"""The independent-reference comparisons must detect real disagreements (offline)."""

import os

import pandas as pd

from verification import compare

DATA = os.path.join(os.path.dirname(__file__), "data", "f1db")
RESULTS = pd.read_csv(os.path.join(DATA, "results.csv"))


def _ref_rows(year, rnd, session="R"):
    sel = RESULTS[(RESULTS.year == year) & (RESULTS["round"] == rnd) & (RESULTS.session == session)]
    return [{"position": int(r.classified) if str(r.classified).isdigit() else None,
             "code": r.code, "team": r.team} for r in sel.itertuples()]


def _app_overview(rows, team_names=None):
    team_names = team_names or {}
    return {"drivers": [{"position": i + 1, "driver": r["code"], "team": team_names.get(r["team"], r["team"]),
                         "classifiedPosition": str(r["position"]) if r["position"] else "R"}
                        for i, r in enumerate(rows)]}


def test_classification_matches_including_retirements_and_renamed_teams():
    ref = _ref_rows(2024, 1)  # 2024 Bahrain Grand Prix
    # Provider spells team names differently; a consistent one-to-one mapping is fine.
    app = _app_overview(ref, {"Red Bull": "Red Bull Racing", "Kick Sauber": "Kick Sauber"})
    assert compare.compare_classification(app, ref)["status"] == "MATCH"


def test_classification_detects_swapped_positions_and_wrong_team():
    ref = _ref_rows(2024, 3)  # 2024 Australian Grand Prix
    app = _app_overview(ref)
    first, second = app["drivers"][0], app["drivers"][1]
    first["classifiedPosition"], second["classifiedPosition"] = "2", "1"
    app["drivers"][5]["team"] = app["drivers"][0]["team"]
    result = compare.compare_classification(app, ref)
    assert result["status"] == "DIFF"
    assert any("app P2, reference P1" in d for d in result["details"])
    assert any("covers reference teams" in d for d in result["details"])


def test_classification_detects_missing_retirement():
    ref = _ref_rows(2024, 3)
    app = _app_overview(ref)
    retired = next(d for d in app["drivers"] if d["classifiedPosition"] == "R")
    retired["classifiedPosition"] = "20"
    result = compare.compare_classification(app, ref)
    assert result["status"] == "DIFF"
    assert any("not-classified" in d for d in result["details"])


def test_sprint_classification_2024_china():
    ref = _ref_rows(2024, 5, "S")
    assert ref[0]["code"] == "VER"
    assert compare.compare_classification(_app_overview(ref), ref)["status"] == "MATCH"


def test_fastest_lap_and_pit_stops():
    app = {"fastestLaps": [{"driver": "VER", "time": 92.608, "lap": 39}]}
    assert compare.compare_fastest_lap(app, {"VER": 92608, "LEC": 93000}, 39)["status"] == "MATCH"
    wrong = compare.compare_fastest_lap(app, {"VER": 93000, "LEC": 92500}, 39)
    assert wrong["status"] == "DIFF" and len(wrong["details"]) == 2

    strategy = {"drivers": [{"driver": "VER", "stints": [{}, {}, {}]}, {"driver": "LEC", "stints": [{}, {}]}]}
    assert compare.compare_pit_stops(strategy, {"VER": 2, "LEC": 1})["status"] == "MATCH"
    assert compare.compare_pit_stops(strategy, {"VER": 2, "LEC": 2})["status"] == "DIFF"


def test_lap_length_and_direction():
    assert compare.check_lap_length({"distance": [0, 2500, 5390]}, 5.412)["status"] == "MATCH"
    assert compare.check_lap_length({"distance": [0, 2500, 4700]}, 5.412)["status"] == "DIFF"
    # Square driven left -> up -> right -> down in y-up coordinates is clockwise.
    clockwise = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]
    assert compare.track_direction([tuple(p) for p in clockwise]) == "CLOCKWISE"
    assert compare.check_track_direction({"track": clockwise}, "CLOCKWISE")["status"] == "MATCH"
    assert compare.check_track_direction({"track": clockwise[::-1]}, "CLOCKWISE")["status"] == "DIFF"


def test_replay_order_uses_distance_and_puts_retired_cars_last():
    frame = {"drivers": {"LEC": {"dist": 300000.0}, "VER": {"dist": 300100.0},
                         "SAI": {"dist": 1000.0, "retired": True}, "NOR": {"dist": 299000.0}}}
    ref = [{"position": 1, "code": "VER"}, {"position": 2, "code": "LEC"},
           {"position": 3, "code": "NOR"}, {"position": None, "code": "SAI"}]
    assert compare.compare_replay_order(frame, ref)["status"] == "MATCH"
    ref[0], ref[1] = {"position": 1, "code": "LEC"}, {"position": 2, "code": "VER"}
    assert compare.compare_replay_order(frame, ref)["status"] == "DIFF"


def test_skipped_when_nothing_to_compare():
    assert compare.compare_classification({}, [])["status"] == "SKIPPED"
    assert compare.compare_standings(None, {"drivers": [], "constructors": []})["status"] == "SKIPPED"
