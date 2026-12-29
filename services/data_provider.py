"""
Unified data provider — routes data requests to FastF1 or OpenF1.

Strategy:
    - Schedule / Calendar  → OpenF1 first (2 HTTP requests), FastF1 fallback
    - Session listing      → OpenF1 first, FastF1 fallback
    - Basic results        → OpenF1 ``session_result`` first, FastF1 fallback
    - Telemetry / Replay   → FastF1 only (OpenF1 lacks the XY position data used)
    - ML data preparation  → FastF1 only (needs full session.results)

Time handling: every schedule entry carries ``raceStartUtc`` (ISO-8601, UTC)
and ``gmtOffset`` (circuit local offset). Status ("completed", "next",
"upcoming") and countdowns are computed per request from those values, never
cached, so they cannot freeze at the moment the cache was first filled.
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from services import fastf1_service, openf1_service
from services.provenance import DataStatus, provenance

log = logging.getLogger(__name__)

# A race is treated as finished this long after its scheduled start.
RACE_DURATION_ALLOWANCE = timedelta(hours=3)
DEFAULT_RESULTS_BUDGET_SECONDS = 15
F1DB_RESULTS_DIR = Path(__file__).resolve().parents[1] / "data" / "ml"

# ── Country flag mapping (shared with calendar_routes) ───────────────────
COUNTRY_FLAGS = {
    "Bahrain": "🇧🇭", "Saudi Arabia": "🇸🇦", "Australia": "🇦🇺",
    "Japan": "🇯🇵", "China": "🇨🇳", "United States": "🇺🇸",
    "Italy": "🇮🇹", "Monaco": "🇲🇨", "Canada": "🇨🇦",
    "Spain": "🇪🇸", "Austria": "🇦🇹", "Great Britain": "🇬🇧",
    "United Kingdom": "🇬🇧", "Hungary": "🇭🇺", "Belgium": "🇧🇪",
    "Netherlands": "🇳🇱", "Singapore": "🇸🇬", "Mexico": "🇲🇽",
    "Brazil": "🇧🇷", "United Arab Emirates": "🇦🇪",
    "Abu Dhabi": "🇦🇪", "Qatar": "🇶🇦", "Azerbaijan": "🇦🇿",
    "France": "🇫🇷", "Portugal": "🇵🇹", "Turkey": "🇹🇷",
    "Russia": "🇷🇺", "Germany": "🇩🇪", "USA": "🇺🇸",
    "Miami": "🇺🇸", "Las Vegas": "🇺🇸", "Emilia Romagna": "🇮🇹",
}


def _get_flag(event_name, country):
    """Get flag emoji from event name or country."""
    if country in COUNTRY_FLAGS:
        return COUNTRY_FLAGS[country]
    name_lower = (event_name or "").lower()
    for key, flag in COUNTRY_FLAGS.items():
        if key.lower() in name_lower:
            return flag
    return "🏁"


def _sort_events(events):
    return sorted(events, key=lambda event: event.get("raceStartUtc") or event.get("date") or "")


def _to_utc(value):
    """Parse an ISO string / Timestamp into an aware UTC datetime, or None."""
    if value is None or value == "" or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts):
        return None
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.to_pydatetime()


def _iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _format_offset(offset):
    """timedelta → '+03:00'; OpenF1 strings like '03:00:00' → '+03:00'."""
    if offset is None:
        return None
    if isinstance(offset, str):
        text = offset.strip()
        sign = "-" if text.startswith("-") else "+"
        parts = text.lstrip("+-").split(":")
        try:
            return f"{sign}{int(parts[0]):02d}:{int(parts[1]) if len(parts) > 1 else 0:02d}"
        except ValueError:
            return None
    if isinstance(offset, timedelta):
        minutes = int(offset.total_seconds() // 60)
        sign = "-" if minutes < 0 else "+"
        minutes = abs(minutes)
        return f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"
    return None


def _recorded_podiums(year):
    """Index bundled F1DB podiums by round and UTC date for schedule matching."""
    from ml.predict import load_history

    try:
        history = load_history(data_dir=F1DB_RESULTS_DIR)
        if history.empty:
            return {}
        podium_rows = history[(history["year"] == year) & history["position"].isin([1, 2, 3])]
        return {
            (int(round_num), date[:10]): ordered[["driver", "team"]].to_dict("records")
            for (round_num, date), rows in podium_rows.groupby(["round", "date"])
            if (ordered := rows.sort_values("position"))["position"].tolist() == [1, 2, 3]
        }
    except (OSError, ValueError, KeyError):
        log.warning("Could not read bundled F1DB podiums for %s", year, exc_info=True)
        return {}


class DataProvider:
    """Routes data requests to FastF1 or OpenF1."""

    # ── Schedule ─────────────────────────────────────────────────────

    def get_event_schedule(self, year: int):
        """Raw FastF1 EventSchedule DataFrame (routes depend on its schema)."""
        return fastf1_service.get_event_schedule(year)

    def get_schedule_entries(self, year: int):
        """
        Normalised schedule: list of dicts with round, name, country, date,
        raceStartUtc, gmtOffset, meeting_key, session_key, source.
        """
        try:
            events = openf1_service.get_event_schedule(year)
            if events:
                return [dict(e, source="OpenF1") for e in _sort_events(events)]
        except Exception:
            log.exception("OpenF1 schedule failed for %s", year)
        return self._fastf1_schedule_to_list(year)

    # Backwards-compatible name used by older routes.
    get_event_schedule_fast = get_schedule_entries

    def _fastf1_schedule_to_list(self, year):
        try:
            schedule = fastf1_service.get_event_schedule(year)
        except Exception:
            log.exception("FastF1 schedule failed for %s", year)
            return []
        events = []
        for _, event in schedule.iterrows():
            if event["EventFormat"] == "testing":
                continue
            race_utc = _to_utc(event.get("Session5DateUtc"))
            local = event.get("Session5Date")
            offset = None
            try:
                offset = local.utcoffset() if local is not None and not pd.isna(local) else None
            except Exception:
                offset = None
            events.append({
                "round": int(event["RoundNumber"]),
                "name": event["EventName"],
                "country": event.get("Country", ""),
                "date": str(event.get("EventDate", ""))[:10],
                "raceStartUtc": _iso_utc(race_utc),
                "gmtOffset": _format_offset(offset),
                "meeting_key": None,
                "session_key": None,
                "source": "FastF1",
            })
        return events

    # ── Session listing (for replay / laptimes dropdowns) ────────────

    def get_session_list(self, year: int, completed_only=True, now=None):
        events = self.get_schedule_entries(year)
        if not completed_only:
            return events
        now = now or datetime.now(timezone.utc)
        return [e for e in events if self._status(e, now) == "completed"]

    # ── Calendar ─────────────────────────────────────────────────────

    @staticmethod
    def _race_start(entry):
        start = _to_utc(entry.get("raceStartUtc"))
        if start is None and entry.get("date"):
            # Date-only fallback: assume 12:00 UTC so the race day is not
            # marked completed at midnight.
            start = _to_utc(f"{entry['date']}T12:00:00Z")
        return start

    def _status(self, entry, now):
        start = self._race_start(entry)
        if start is None:
            return "upcoming"
        return "completed" if now >= start + RACE_DURATION_ALLOWANCE else "upcoming"

    def _podium_for(self, year, entry):
        session_key = entry.get("session_key")
        if session_key:
            results = openf1_service.get_race_results(session_key, year=year)
            if results:
                return [{"driver": r["driver"], "team": r["team"]} for r in results[:3]], "OpenF1"
        session = fastf1_service.get_session_results(year, entry["round"], "R")
        res = session.results.copy()
        res["Position"] = pd.to_numeric(res["Position"], errors="coerce")
        res = res.dropna(subset=["Position"]).sort_values("Position").head(3)
        podium = [{"driver": row.get("Abbreviation", "???"), "team": row.get("TeamName", "Unknown")}
                  for _, row in res.iterrows()]
        return podium, "FastF1"

    def get_calendar_data(self, year: int, now=None, results_budget_s=DEFAULT_RESULTS_BUDGET_SECONDS):
        """
        Calendar with podiums for completed races.

        Use recorded podiums when the round and date match. Provider lookups
        for races outside the snapshot share the existing results budget.
        """
        now = now or datetime.now(timezone.utc)
        entries = self.get_schedule_entries(year)
        if not entries:
            return None

        deadline = time.monotonic() + max(0, results_budget_s)
        recorded_podiums = _recorded_podiums(year)
        races, next_race, pending = [], None, 0
        sources = {entries[0].get("source", "unknown")}

        for entry in entries:
            start = self._race_start(entry)
            status = self._status(entry, now)
            race = {
                "round": entry["round"],
                "name": entry["name"],
                "country": entry.get("country", ""),
                "date": entry.get("date", ""),
                "raceStartUtc": _iso_utc(start) if entry.get("raceStartUtc") else None,
                "gmtOffset": entry.get("gmtOffset"),
                "flag": _get_flag(entry["name"], entry.get("country", "")),
                "status": status,
                "winner": None,
                "podium": [],
                "resultsPending": False,
            }

            if status == "completed":
                lookup_date = start.date().isoformat() if entry.get("raceStartUtc") and start else entry.get("date")
                podium = recorded_podiums.get((entry["round"], lookup_date))
                if podium:
                    sources.add("F1DB")
                    race["podium"] = podium
                    race["winner"] = podium[0]["driver"]
                elif time.monotonic() < deadline:
                    try:
                        podium, src = self._podium_for(year, entry)
                        sources.add(src)
                        race["podium"] = podium
                        race["winner"] = podium[0]["driver"] if podium else None
                        race["resultsPending"] = not podium
                    except Exception:
                        log.warning("No results yet for %s round %s", year, entry["round"], exc_info=True)
                        race["resultsPending"] = True
                else:
                    race["resultsPending"] = True
                pending += int(race["resultsPending"])
            elif next_race is None:
                race["status"] = "next"
                next_race = {
                    "round": race["round"],
                    "name": race["name"],
                    "country": race["country"],
                    "flag": race["flag"],
                    "date": race["date"],
                    "raceStartUtc": race["raceStartUtc"],
                    "gmtOffset": race["gmtOffset"],
                    "countdownSeconds": max(0, int((start - now).total_seconds())) if start else None,
                }
            races.append(race)

        return {
            "year": int(year),
            "races": races,
            "nextRace": next_race,
            "completedRaces": sum(1 for r in races if r["status"] == "completed"),
            "totalRaces": len(races),
            "resultsPending": pending,
            "generatedAt": _iso_utc(now),
            "sources": sorted(sources),
            "provenance": provenance(
                DataStatus.HISTORICAL, " + ".join(sorted(sources)), retrieved_at=now,
                notes=["Status and countdown are derived from the published schedule, not live timing."]
                + ([f"{pending} race result(s) still loading."] if pending else []),
            ),
            "timeNote": "Race start times are stored in UTC. Status is derived from the published schedule, "
                        "not from live timing.",
        }

    # ── Sessions (always FastF1 for telemetry) ───────────────────────

    def get_session(self, year: int, round_num: int, session_type: str = "R"):
        return fastf1_service.get_session(year, round_num, session_type)

    def get_session_full(self, year: int, round_num: int, session_type: str = "R"):
        return fastf1_service.get_session_full(year, round_num, session_type)

    def load_sessions_concurrent(self, year, round_nums, session_type="R", max_workers=4, results_only=False):
        return fastf1_service.load_sessions_concurrent(
            year, round_nums, session_type, max_workers, results_only=results_only
        )


# Module-level singleton
provider = DataProvider()
