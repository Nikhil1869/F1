"""Adapt historical OpenF1 timing to the lap interface used by the analysis routes."""

import re

import numpy as np
import pandas as pd
from fastf1.core import Lap, Laps

from services import openf1_service as api
from services.cache_service import ttl_for_season


SESSION_NAMES = {"R": "Race", "Q": "Qualifying", "S": "Sprint", "SQ": "Sprint Qualifying",
                 "SS": "Sprint Shootout", **{f"FP{i}": f"Practice {i}" for i in range(1, 4)}}
CAR_CHANNELS = {"speed": "Speed", "rpm": "RPM", "n_gear": "nGear", "drs": "DRS",
                "throttle": "Throttle", "brake": "Brake"}


class TimingLap(Lap):
    def get_telemetry(self):
        return self.session.trace(self)

    def get_pos_data(self):
        return self.get_telemetry().dropna(subset=["X", "Y"])


class TimingLaps(Laps):
    @property
    def _constructor_sliced_horizontal(self):
        return TimingLap


class TimingSession:
    data_source = "OpenF1"

    def __init__(self, event, key, results, rows, messages):
        self.event = {"EventName": event["name"], "Country": event["country"], "EventDate": event["date"]}
        self.key = key
        self.results = results
        self.drivers = results["DriverNumber"].tolist()
        self.t0_date = rows["LapStartDate"].min()
        self.laps = TimingLaps(rows, session=self)
        self._samples = {}
        self.race_control_messages = pd.DataFrame(messages).rename(columns={
            "message": "Message", "date": "Time", "category": "Category", "flag": "Flag",
            "scope": "Scope", "sector": "Sector", "driver_number": "RacingNumber"})
        if not self.race_control_messages.empty:
            self.race_control_messages["Time"] = pd.to_datetime(
                self.race_control_messages["Time"], utc=True, format="mixed") - self.t0_date

    def get_driver(self, driver):
        match = self.results
        return match[(match["DriverNumber"] == str(driver)) | (match["Abbreviation"] == driver)].iloc[0]

    def _driver_samples(self, driver):
        if driver in self._samples:
            return self._samples[driver]
        params = {"session_key": self.key, "driver_number": int(driver)}
        cars = pd.DataFrame(api._get("car_data", params)).rename(columns=CAR_CHANNELS)
        if cars.empty:
            raise ValueError(f"OpenF1 has no car samples for driver {driver}")
        cars["date"] = pd.to_datetime(cars["date"], format="mixed", utc=True)
        cars = cars.dropna(subset=["date", *CAR_CHANNELS.values()]).sort_values("date").drop_duplicates("date")
        cars = cars.set_index("date")[list(CAR_CHANNELS.values())].copy()
        cars["Throttle"] = cars["Throttle"].clip(0, 100)
        cars["Brake"] = cars["Brake"].gt(0)
        position = pd.DataFrame(api._get("location", params))
        cars["X"] = cars["Y"] = np.nan
        if not position.empty:
            position["date"] = pd.to_datetime(position["date"], utc=True, format="mixed")
            position = position.dropna(subset=["date", "x", "y"]).sort_values("date").drop_duplicates("date")
            if not position.empty:
                pt = (position["date"] - self.t0_date).dt.total_seconds()
                ct = (cars.index - self.t0_date).total_seconds()
                for column in ("x", "y"):
                    cars[column.upper()] = np.interp(ct, pt, position[column], left=np.nan, right=np.nan)
        self._samples[driver] = cars
        return cars

    def trace(self, lap):
        start, end = lap["LapStartDate"], lap["EndDate"]
        samples = self._driver_samples(lap["DriverNumber"])
        trace = samples.loc[start:end].copy() if pd.notna(end) else samples.iloc[:0].copy()
        trace["Time"] = trace.index - start
        trace["SessionTime"] = trace.index - self.t0_date
        seconds = trace["Time"].dt.total_seconds()
        speed = trace["Speed"] / 3.6
        trace["Distance"] = ((speed + speed.shift()) * 0.5 * seconds.diff()).fillna(0).cumsum()
        return trace


def load_timing(year, rnd, session_type):
    event = next((e for e in api.get_event_schedule(year) if e["round"] == rnd), None)
    if not event:
        return None
    key = event.get("session_key")
    if session_type != "R":
        sessions = api.get_sessions(meeting_key=event["meeting_key"], session_name=SESSION_NAMES[session_type])
        key = next((s["session_key"] for s in sessions if not s.get("is_cancelled")), None)
    if not key:
        return None
    def fetch(endpoint):
        return api._cached_fetch(f"openf1_timing_{key}_{endpoint}",
                                 lambda: api._get(endpoint, {"session_key": key}), ttl_for_season(year))
    entries = api.get_drivers(key)
    raw_laps = fetch("laps")
    if not entries or not raw_laps:
        return None
    classification = {r["driver_number"]: r for r in fetch("session_result")}
    drivers = []
    for entry in entries:
        number = entry["driver_number"]
        row = classification.get(number, {})
        if not entry.get("name_acronym"):
            continue
        status = next((flag.upper() for flag in ("dnf", "dns", "dsq") if row.get(flag)), "Finished")
        drivers.append({"DriverNumber": str(number), "Abbreviation": entry["name_acronym"],
                        "FullName": entry.get("full_name"), "FirstName": entry.get("first_name"),
                        "LastName": entry.get("last_name"), "TeamName": entry.get("team_name") or "Unknown",
                        "TeamColor": entry.get("team_colour") or "888888", "Position": row.get("position"),
                        "Status": status if row else "Unknown", "Points": row.get("points")})
    results = pd.DataFrame(drivers)
    if results.empty:
        return None
    laps = pd.DataFrame(raw_laps).rename(columns={"lap_number": "LapNumber", "driver_number": "DriverNumber"})
    laps["DriverNumber"] = laps["DriverNumber"].astype(str)
    laps = laps.merge(results[["DriverNumber", "Abbreviation", "TeamName"]], on="DriverNumber").rename(
        columns={"Abbreviation": "Driver", "TeamName": "Team"})
    laps["LapStartDate"] = pd.to_datetime(laps["date_start"], utc=True, format="mixed", errors="coerce")
    laps = laps.dropna(subset=["LapNumber", "LapStartDate"]).sort_values(["Driver", "LapNumber"])
    if laps.empty:
        return None
    for source, dest in [("lap_duration", "LapTime"), *[(f"duration_sector_{i}", f"Sector{i}Time") for i in (1, 2, 3)]]:
        laps[dest] = pd.to_timedelta(pd.to_numeric(laps[source], errors="coerce"), unit="s")
    laps["EndDate"] = (laps["LapStartDate"] + laps["LapTime"]).fillna(laps.groupby("Driver")["LapStartDate"].shift(-1))
    laps["Stint"], laps["Compound"], laps["TyreLife"] = np.nan, "UNKNOWN", np.nan
    for stint in fetch("stints"):
        first, last = stint.get("lap_start"), stint.get("lap_end")
        if first is None or last is None:
            continue
        mask = (laps["DriverNumber"] == str(stint["driver_number"])) & laps["LapNumber"].between(first, last)
        laps.loc[mask, "Stint"] = stint["stint_number"]
        laps.loc[mask, "Compound"] = stint.get("compound") or "UNKNOWN"
        if stint.get("tyre_age_at_start") is not None:
            laps.loc[mask, "TyreLife"] = stint["tyre_age_at_start"] + laps.loc[mask, "LapNumber"] - first + 1
    origin = laps["LapStartDate"].min()
    laps["PitInTime"] = pd.Series(pd.NaT, index=laps.index, dtype="timedelta64[ns]")
    laps["PitOutTime"] = (laps["LapStartDate"] - origin).where(laps["is_pit_out_lap"].eq(True))
    for pit in fetch("pit"):
        number = pit.get("lap_number")
        if number is None or not pit.get("date"):
            continue
        driver = laps["DriverNumber"] == str(pit["driver_number"])
        entry = pd.Timestamp(pit["date"]) - origin
        laps.loc[driver & (laps["LapNumber"] == number), "PitInTime"] = entry
        if pit.get("lane_duration") is not None:
            laps.loc[driver & (laps["LapNumber"] == number + 1), "PitOutTime"] = entry + pd.Timedelta(seconds=pit["lane_duration"])
    messages = fetch("race_control")
    laps["Deleted"] = False
    for msg in messages:
        match = re.search(r"CAR (\d+) .*?TIME (\d+):(\d+\.\d+) (DELETED|REINSTATED)", msg.get("message") or "")
        if match:
            seconds = int(match[2]) * 60 + float(match[3])
            mask = (laps["DriverNumber"] == match[1]) & np.isclose(laps["LapTime"].dt.total_seconds(), seconds, rtol=0, atol=0.0005)
            laps.loc[mask, "Deleted"] = match[4] == "DELETED"
    timed = laps["LapTime"].where(~laps["Deleted"])
    laps["IsPersonalBest"] = timed.eq(timed.groupby(laps["Driver"]).transform("min"))
    return TimingSession(event, key, results, laps.reset_index(drop=True), messages)
