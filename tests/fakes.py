"""Minimal stand-ins for FastF1 objects used by the routes."""

from datetime import datetime, timedelta, timezone

import pandas as pd


TELEMETRY = {}  # (driver, lap_number) -> DataFrame returned by get_telemetry()


class FakeLap(pd.Series):
    @property
    def _constructor(self):
        return FakeLap

    def get_telemetry(self):
        return TELEMETRY[(self["Driver"], int(self["LapNumber"]))].copy()


class FakeLaps(pd.DataFrame):
    @property
    def _constructor(self):
        return FakeLaps

    @property
    def _constructor_sliced(self):
        return FakeLap

    def pick_drivers(self, identifiers):
        if isinstance(identifiers, str):
            identifiers = [identifiers]
        return self[self["Driver"].isin(identifiers)]

    def pick_fastest(self):
        if self.empty:
            return None
        return self.sort_values("LapTime").iloc[0]


class FakeSession:
    def __init__(self, results, laps=None, event_name="Test Grand Prix"):
        self.results = results
        self.laps = laps if laps is not None else FakeLaps()
        self.event = {"EventName": event_name}

    def get_driver(self, code):
        row = self.results[self.results["Abbreviation"] == code].iloc[0]
        return {"Abbreviation": code, "TeamName": row["TeamName"], "TeamColor": "123456"}


def results_frame(rows):
    """rows: list of (abbr, team, position, grid, points, status)."""
    return pd.DataFrame(
        [{"Abbreviation": a, "TeamName": t, "Position": p, "GridPosition": g,
          "Points": pts, "Status": s} for a, t, p, g, pts, s in rows]
    )


class FakeF1World:
    """Two-race season: round 1 conventional, round 2 sprint weekend."""

    def __init__(self, year=2024):
        self.year = year
        self.calls = []
        self.fail = set()  # {(round, session_type)} that raise on load
        self.events = [
            {"RoundNumber": 1, "EventName": "Alpha Grand Prix", "Country": "Bahrain",
             "EventFormat": "conventional", "EventDate": pd.Timestamp(f"{year}-03-02"),
             "Session1": "Practice 1", "Session1DateUtc": pd.Timestamp(f"{year}-02-28 11:30"),
             "Session2": "Practice 2", "Session2DateUtc": pd.Timestamp(f"{year}-02-28 15:00"),
             "Session3": "Practice 3", "Session3DateUtc": pd.Timestamp(f"{year}-03-01 12:30"),
             "Session4": "Qualifying", "Session4DateUtc": pd.Timestamp(f"{year}-03-01 16:00"),
             "Session5": "Race", "Session5DateUtc": pd.Timestamp(f"{year}-03-02 15:00"),
             "Session5Date": pd.Timestamp(f"{year}-03-02 18:00", tz="Asia/Bahrain")},
            {"RoundNumber": 2, "EventName": "Beta Grand Prix", "Country": "China",
             "EventFormat": "sprint_qualifying", "EventDate": pd.Timestamp(f"{year}-04-21"),
             "Session1": "Practice 1", "Session1DateUtc": pd.Timestamp(f"{year}-04-19 03:30"),
             "Session2": "Sprint Qualifying", "Session2DateUtc": pd.Timestamp(f"{year}-04-19 07:30"),
             "Session3": "Sprint", "Session3DateUtc": pd.Timestamp(f"{year}-04-20 03:00"),
             "Session4": "Qualifying", "Session4DateUtc": pd.Timestamp(f"{year}-04-20 07:00"),
             "Session5": "Race", "Session5DateUtc": pd.Timestamp(f"{year}-04-21 07:00"),
             "Session5Date": pd.Timestamp(f"{year}-04-21 15:00", tz="Asia/Shanghai")},
        ]
        self.sessions = {
            (1, "R"): FakeSession(results_frame([
                ("VER", "Red Bull Racing", 1, 1, 26.0, "Finished"),
                ("NOR", "McLaren", 2, 3, 18.0, "Finished"),
                ("LEC", "Ferrari", 3, 2, 15.0, "Finished"),
                ("HAM", "Mercedes", None, 0, 0.0, "Retired"),
            ]), event_name="Alpha Grand Prix"),
            (2, "R"): FakeSession(results_frame([
                ("NOR", "McLaren", 1, 2, 25.0, "Finished"),
                ("VER", "Red Bull Racing", 2, 1, 18.0, "Finished"),
                ("LEC", "Ferrari", 3, 4, 15.0, "+1 Lap"),
                ("HAM", "Mercedes", 4, 3, 12.0, "Finished"),
            ]), event_name="Beta Grand Prix"),
            (2, "S"): FakeSession(results_frame([
                ("VER", "Red Bull Racing", 1, 1, 8.0, "Finished"),
                ("NOR", "McLaren", 2, 2, 7.0, "Finished"),
                ("HAM", "Mercedes", 3, 3, 6.0, "Finished"),
                ("LEC", "Ferrari", 4, 4, 5.0, "Finished"),
            ]), event_name="Beta Grand Prix"),
        }

    def schedule(self, year):
        df = pd.DataFrame([dict(e) for e in self.events])
        for col in df.columns:
            if col == "EventDate" or (col.startswith("Session") and col.endswith("DateUtc")):
                df[col] = df[col].apply(lambda d: d.replace(year=year))
        return df

    def load(self, year, round_num, session_type, level):
        self.calls.append((year, round_num, session_type, level))
        if (round_num, session_type) in self.fail:
            raise RuntimeError("provider unavailable /secret/internal/path")
        try:
            return self.sessions[(round_num, session_type)]
        except KeyError:
            raise RuntimeError("no such session")


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def td(seconds):
    return timedelta(seconds=seconds)


def telemetry_frame(n, length=5000.0, lap_seconds=90.0, speed_offset=0.0):
    """A synthetic lap: n samples over `length` metres, constant speed profile."""
    import numpy as np
    d = np.linspace(0, length, n)
    t = d / length * lap_seconds
    return pd.DataFrame({
        "Distance": d,
        "Time": pd.to_timedelta(t, unit="s"),
        "Speed": 150 + 100 * np.sin(d / 5000.0 * 6.28) + speed_offset,  # profile fixed in space
        "Throttle": np.where(d % 1000 < 800, 100.0, 0.0),
        "Brake": (d % 1000 >= 800),
        "nGear": np.where(d % 1000 < 500, 6, 7),
        "RPM": 10000 + d / 10,
        "DRS": np.zeros(n),
    })


def telemetry_session():
    """Qualifying session where VER (fast, 400 samples) and LEC (slower, 333 samples) set laps."""
    rows = []
    for drv, team, laps in (("VER", "Red Bull Racing", ((1, 90.0), (2, 88.0))),
                            ("LEC", "Ferrari", ((1, 89.0), (2, 88.5)))):
        for n, secs in laps:
            rows.append({"Driver": drv, "Team": team, "LapNumber": n, "LapTime": timedelta(seconds=secs),
                         "Compound": "SOFT", "PitInTime": pd.NaT, "PitOutTime": pd.NaT,
                         "Deleted": False, "IsAccurate": True, "Stint": 1, "TyreLife": n})
    TELEMETRY.update({
        ("VER", 1): telemetry_frame(400, lap_seconds=90.0),
        ("VER", 2): telemetry_frame(400, lap_seconds=88.0),
        ("LEC", 1): telemetry_frame(333, lap_seconds=89.0),
        ("LEC", 2): telemetry_frame(333, length=4990.0, lap_seconds=88.5, speed_offset=-2),
    })
    results = results_frame([("VER", "Red Bull Racing", 1, 1, 0, "Finished"),
                             ("LEC", "Ferrari", 2, 2, 0, "Finished")])
    results["TeamColor"] = ["3671C6", "E8002D"]
    results["FullName"] = ["Max Verstappen", "Charles Leclerc"]
    return FakeSession(results, FakeLaps(rows), event_name="Alpha Grand Prix")
