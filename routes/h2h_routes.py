"""
Head-to-head comparison of two drivers across one season of Grand Prix
results (sprint races are not included in these statistics).
"""

import logging
import time
import warnings

import numpy as np
import pandas as pd
from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from services.cache_service import MemoryCache, ttl_for_season
from services.data_provider import provider
from services.fastf1_service import load_sessions_concurrent
from services.validation import ValidationError, parse_driver_code, parse_year
from services.provenance import DataStatus, provenance, unavailable_body

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

h2h_bp = Blueprint("h2h", __name__, url_prefix="/api/h2h")

_h2h_cache = MemoryCache(max_entries=8)
_INCOMPLETE_TTL = 5 * 60

METRIC_NOTES = {
    "wins": "Grand Prix wins (P1 finishes).",
    "podiums": "Top-three Grand Prix finishes.",
    "avgFinish": "Mean classified finishing position (lower is better).",
    "avgGrid": "Mean starting grid slot, excluding pit-lane starts (lower is better).",
    "points": "Points from Grand Prix results only — sprint points are not included here.",
    "dnfs": "Races not finished, from the official status text (lapped finishers count as finished).",
    "bestFinish": "Best finishing position of the season.",
    "headToHead": "Races where both drivers were classified and one finished ahead of the other.",
}


def _get_season_results(year):
    cache_key = f"h2h_season_{year}"
    cached = _h2h_cache.get(cache_key)
    if cached is not None and (cached["expires"] is None or time.monotonic() < cached["expires"]):
        return cached["df"]

    schedule = provider.get_event_schedule(year)

    # Collect round numbers for completed races
    completed_events = []
    for _, event in schedule.iterrows():
        if event["EventFormat"] == "testing":
            continue
        if event["EventDate"] > pd.Timestamp.now():
            continue
        completed_events.append(event)

    if not completed_events:
        return pd.DataFrame()

    # Load all sessions concurrently
    round_nums = [int(e["RoundNumber"]) for e in completed_events]
    sessions = load_sessions_concurrent(year, round_nums, max_workers=4, results_only=True)

    frames = []
    for event in completed_events:
        rnd = int(event["RoundNumber"])
        session = sessions.get(rnd)
        if session is None:
            continue
        try:
            results = session.results.copy()
            results["RoundNumber"] = rnd
            results["EventName"] = event["EventName"]
            cols = [
                "RoundNumber", "EventName", "Abbreviation",
                "TeamName", "GridPosition", "Position", "Points", "Status",
            ]
            available = [c for c in cols if c in results.columns]
            frames.append(results[available])
        except Exception as exc:
            log.warning("Skipping unavailable session for %s (%s)", year, type(exc).__name__)
            continue

    if not frames:
        # Races have happened but none could be loaded: the provider is down,
        # which is different from "no data" (404). Callers turn this into 503.
        raise RuntimeError(f"No race results could be loaded for {year}")

    df = pd.concat(frames, ignore_index=True)
    for col in ("Position", "Points", "GridPosition"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    complete = len(sessions) == len(round_nums)
    df.attrs["complete"] = complete
    # An incomplete season (some rounds failed to load) is only kept briefly.
    ttl = ttl_for_season(year) if complete else _INCOMPLETE_TTL
    _h2h_cache.set(cache_key, {"df": df, "expires": None if ttl is None else time.monotonic() + ttl})
    return df


def _compute_radar(driver_df, all_df):
    """Compute normalized 0-100 radar scores for a driver."""
    if driver_df.empty:
        return {"speed": 0, "consistency": 0, "qualifying": 0, "racePace": 0, "overtaking": 0}

    positions = driver_df["Position"].dropna()
    grids = driver_df["GridPosition"].dropna()
    grids = grids[grids > 0]  # 0 = pit-lane start

    # Speed: Based on average finish (lower = better)
    avg_finish = positions.mean() if len(positions) > 0 else 20
    speed = max(0, min(100, (20 - avg_finish) / 19 * 100))

    # Consistency: Based on standard deviation of finishes (lower stddev = more consistent)
    if len(positions) > 1:
        stddev = positions.std()
        consistency = max(0, min(100, (10 - stddev) / 10 * 100))
    else:
        consistency = 50

    # Qualifying: Based on average grid position
    avg_grid = grids.mean() if len(grids) > 0 else 20
    qualifying = max(0, min(100, (20 - avg_grid) / 19 * 100))

    # Race Pace: Based on points per race
    total_points = driver_df["Points"].sum()
    races = len(driver_df)
    pts_per_race = total_points / max(races, 1)
    race_pace = max(0, min(100, pts_per_race / 25 * 100))

    # Overtaking: positions gained per race (grid and finish from the same row)
    paired = driver_df.dropna(subset=["GridPosition", "Position"])
    paired = paired[paired["GridPosition"] > 0]
    gains = (paired["GridPosition"] - paired["Position"]).to_numpy()
    avg_gain = float(np.mean(gains)) if len(gains) > 0 else 0.0
    overtaking = max(0, min(100, 50 + avg_gain * 5))

    return {
        "speed": round(speed, 1),
        "consistency": round(consistency, 1),
        "qualifying": round(qualifying, 1),
        "racePace": round(race_pace, 1),
        "overtaking": round(overtaking, 1),
    }


def _compute_stats(driver_df):
    """Compute aggregate stats for a driver."""
    positions = driver_df["Position"].dropna()
    grids = driver_df["GridPosition"].dropna()
    grids = grids[grids > 0]

    wins = int((positions == 1).sum())
    podiums = int((positions <= 3).sum())
    # None (not 0) when there is no data, so the UI never shows a fake "P0".
    avg_finish = round(float(positions.mean()), 1) if len(positions) > 0 else None
    avg_grid = round(float(grids.mean()), 1) if len(grids) > 0 else None
    total_points = float(driver_df["Points"].sum())
    races = len(driver_df)

    dnfs = 0
    if "Status" in driver_df.columns:
        for status in driver_df["Status"].dropna():
            s_str = str(status)
            # "Finished", "+1 Lap", "+2 Laps" and "Lapped" are all classified finishes.
            if s_str != "Finished" and "Lap" not in s_str:
                dnfs += 1

    best_finish = int(positions.min()) if len(positions) > 0 else None

    return {
        "wins": wins,
        "podiums": podiums,
        "avgFinish": avg_finish,
        "avgGrid": avg_grid,
        "points": total_points,
        "races": races,
        "dnfs": dnfs,
        "bestFinish": best_finish,
    }


@h2h_bp.route("/drivers")
def list_drivers():
    """List all drivers for a given season."""
    year = parse_year(request.args, default=2024)
    try:
        df = _get_season_results(year)
        if df.empty:
            return jsonify({"drivers": []})

        drivers = []
        for drv in df["Abbreviation"].unique():
            drv_rows = df[df["Abbreviation"] == drv]
            team = drv_rows["TeamName"].iloc[-1] if "TeamName" in drv_rows.columns else "Unknown"
            drivers.append({"driver": drv, "team": team})

        drivers.sort(key=lambda d: d["driver"])
        return jsonify({"drivers": drivers, "year": year, "dataSource": "FastF1"})
    except Exception:
        log.exception("H2H driver list failed for %s", year)
        return jsonify({"error": "Could not load the driver list right now."}), 503


@h2h_bp.route("/compare")
@limiter.limit(expensive_limit)
def compare():
    """Compare two drivers head-to-head for a season."""
    year = parse_year(request.args, default=2024)
    d1 = parse_driver_code(request.args, "d1", "VER")
    d2 = parse_driver_code(request.args, "d2", "NOR")
    if d1 == d2:
        raise ValidationError("Choose two different drivers.", "d2")

    try:
        df = _get_season_results(year)
        if df.empty:
            return jsonify({"error": f"No data available for {year}"}), 404

        df1 = df[df["Abbreviation"] == d1].copy()
        df2 = df[df["Abbreviation"] == d2].copy()

        if df1.empty:
            return jsonify({"error": f"No data found for driver {d1} in {year}"}), 404
        if df2.empty:
            return jsonify({"error": f"No data found for driver {d2} in {year}"}), 404

        # Aggregate stats
        stats1 = _compute_stats(df1)
        stats2 = _compute_stats(df2)

        # Radar scores
        radar1 = _compute_radar(df1, df)
        radar2 = _compute_radar(df2, df)

        # Race-by-race comparison
        rounds_d1 = dict(zip(df1["RoundNumber"], df1["Position"]))
        rounds_d2 = dict(zip(df2["RoundNumber"], df2["Position"]))
        event_names = dict(zip(df["RoundNumber"], df["EventName"]))

        all_rounds = sorted(set(rounds_d1.keys()) | set(rounds_d2.keys()))
        race_by_race = []
        h2h_d1_wins = 0
        h2h_d2_wins = 0

        for rnd in all_rounds:
            pos1 = rounds_d1.get(rnd)
            pos2 = rounds_d2.get(rnd)
            event = event_names.get(rnd, f"Round {rnd}")
            short_name = event.replace(" Grand Prix", "")

            entry = {
                "round": rnd,
                "event": short_name,
                "d1Pos": int(pos1) if pd.notna(pos1) else None,
                "d2Pos": int(pos2) if pd.notna(pos2) else None,
            }
            race_by_race.append(entry)

            if pd.notna(pos1) and pd.notna(pos2):
                if pos1 < pos2:
                    h2h_d1_wins += 1
                elif pos2 < pos1:
                    h2h_d2_wins += 1

        team1 = df1["TeamName"].iloc[-1] if "TeamName" in df1.columns else "Unknown"
        team2 = df2["TeamName"].iloc[-1] if "TeamName" in df2.columns else "Unknown"

        return jsonify({
            "year": year,
            "d1": {"code": d1, "team": team1, "stats": stats1, "radar": radar1},
            "d2": {"code": d2, "team": team2, "stats": stats2, "radar": radar2},
            "raceByRace": race_by_race,
            "headToHead": {"d1Wins": h2h_d1_wins, "d2Wins": h2h_d2_wins},
            "teammates": bool(team1 == team2),
            "seasonComplete": bool(df.attrs.get("complete", True)),
            "metricNotes": METRIC_NOTES,
            "dataSource": "FastF1 race classifications",
            "provenance": provenance(DataStatus.HISTORICAL, "FastF1 race classifications"),
        })

    except Exception:
        log.exception("H2H compare failed for %s %s vs %s", year, d1, d2)
        return jsonify(unavailable_body("Could not compare these drivers right now.", "FastF1")), 503
