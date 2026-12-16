"""
GET /api/season/standings — championship standings and progression.

Points are summed from every points-scoring session of each completed
weekend: the Grand Prix *and*, on sprint weekends, the Sprint. The previous
version only loaded Grand Prix sessions, so every season since 2021 showed
totals that were too low.

Only classification data is loaded (no laps or telemetry), which keeps a
full-season computation cheap enough to run on a small server.
"""

import logging
import warnings
from datetime import datetime, timezone

import pandas as pd
from flask import Blueprint, jsonify, request

from extensions import expensive_limit, limiter
from services.cache_service import MemoryCache, get_cached_result, save_cached_result, ttl_for_season
from services.data_provider import provider
from services.fastf1_service import is_sprint_weekend, load_sessions_concurrent
from services.standings import classified_position, rank
from services.validation import parse_year
from services.provenance import DataStatus, as_cached, provenance, unavailable_body

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

season_bp = Blueprint("season", __name__, url_prefix="/api/season")

_season_cache = MemoryCache(max_entries=16, ttl=15 * 60)


def _points_by_round(year, completed):
    """
    Return (rows, missing) where rows is a list of per-round dicts:
        {"round", "label", "driver_points": {drv: pts}, "team_points": {team: pts},
         "driver_team": {drv: team}}
    and missing lists "<round>:<session>" entries that could not be loaded.
    """
    race_rounds = [int(e["RoundNumber"]) for e in completed]
    sprint_rounds = [int(e["RoundNumber"]) for e in completed if is_sprint_weekend(e)]

    races = load_sessions_concurrent(year, race_rounds, "R", max_workers=4, results_only=True)
    sprints = load_sessions_concurrent(year, sprint_rounds, "S", max_workers=4, results_only=True) if sprint_rounds else {}

    missing = [f"{r}:R" for r in race_rounds if r not in races]
    missing += [f"{r}:S" for r in sprint_rounds if r not in sprints]

    rows = []
    for event in completed:
        rnd = int(event["RoundNumber"])
        row = {
            "round": rnd,
            "label": str(event["EventName"]).replace(" Grand Prix", ""),
            "driver_points": {},
            "team_points": {},
            "driver_team": {},
            "loaded": rnd in races,
        }
        row["driver_finishes"], row["team_finishes"] = {}, {}
        row["classified"], row["classified_teams"] = set(), set()
        for session in (races.get(rnd), sprints.get(rnd)):
            if session is None:
                continue
            is_grand_prix = session is races.get(rnd)
            for _, res in session.results.iterrows():
                drv = res.get("Abbreviation")
                if not drv or pd.isna(drv):
                    continue
                team = res.get("TeamName") or "Unknown"
                pts = pd.to_numeric(res.get("Points"), errors="coerce")
                pts = 0.0 if pd.isna(pts) else float(pts)
                row["driver_points"][drv] = row["driver_points"].get(drv, 0.0) + pts
                row["team_points"][team] = row["team_points"].get(team, 0.0) + pts
                row["driver_team"][drv] = team
                pos = classified_position(res)
                if pos is not None:
                    row["classified"].add(drv)
                    row["classified_teams"].add(team)
                if is_grand_prix:
                    row["driver_finishes"].setdefault(drv, []).append(pos)
                    row["team_finishes"].setdefault(team, []).append(pos)
        rows.append(row)
    return rows, missing


def build_standings(year, completed):
    rows, missing = _points_by_round(year, completed)

    driver_totals, team_totals, driver_team = {}, {}, {}
    driver_finishes, team_finishes = {}, {}
    ever_classified, teams_classified = set(), set()
    driver_progression, team_progression = {}, {}
    labels = []

    for idx, row in enumerate(rows):
        labels.append(row["label"])
        for drv, pts in row["driver_points"].items():
            driver_totals[drv] = driver_totals.get(drv, 0.0) + pts
            driver_team[drv] = row["driver_team"][drv]
        for team, pts in row["team_points"].items():
            team_totals[team] = team_totals.get(team, 0.0) + pts
        ever_classified |= row.get("classified", set())
        teams_classified |= row.get("classified_teams", set())
        for drv, positions in row.get("driver_finishes", {}).items():
            driver_finishes.setdefault(drv, []).extend(positions)
        for team, positions in row.get("team_finishes", {}).items():
            team_finishes.setdefault(team, []).extend(positions)
        # Snapshot cumulative totals after this round for everyone seen so far.
        for drv in driver_totals:
            series = driver_progression.setdefault(drv, [0.0] * idx)
            series.append(driver_totals[drv])
        for team in team_totals:
            series = team_progression.setdefault(team, [0.0] * idx)
            series.append(team_totals[team])

    # As in the official tables: entries never classified in any session and
    # without points are not listed, and ties are broken by countback on
    # Grand Prix results.
    driver_totals = {d: p for d, p in driver_totals.items() if p > 0 or d in ever_classified}
    team_totals = {t: p for t, p in team_totals.items() if p > 0 or t in teams_classified}
    sorted_drivers = rank(driver_totals, driver_finishes)
    sorted_teams = rank(team_totals, team_finishes)
    top_drivers = [d for d, _ in sorted_drivers[:10]]

    return {
        "year": int(year),
        "rounds": labels,
        "racesLoaded": sum(1 for r in rows if r["loaded"]),
        "racesCompleted": len(rows),
        "sprintsIncluded": sum(1 for e in completed if is_sprint_weekend(e)),
        "missingSessions": missing,
        "complete": not missing,
        "driverStandings": [
            {"position": i + 1, "driver": d, "team": driver_team.get(d), "points": float(p)}
            for i, (d, p) in enumerate(sorted_drivers)
        ],
        "teamStandings": [
            {"position": i + 1, "team": t, "points": float(p)} for i, (t, p) in enumerate(sorted_teams)
        ],
        "driverProgression": {d: [float(v) for v in driver_progression[d]] for d in top_drivers},
        "teamProgression": {t: [float(v) for v in team_progression[t]] for t in team_progression},
        "leader": sorted_drivers[0][0] if sorted_drivers else None,
        "totalDrivers": len(driver_totals),
        "dataSource": "FastF1 session classifications (Grand Prix + Sprint)",
        "provenance": provenance(DataStatus.HISTORICAL, "FastF1 classifications",
                                 notes=[] if not missing else [f"{len(missing)} session(s) could not be loaded."]),
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes": [
            "Totals are recomputed from session classifications. Points later changed by "
            "stewards or the FIA may differ from the official standings until the data provider updates.",
        ],
    }


@season_bp.route("/standings")
@limiter.limit(expensive_limit)
def standings():
    year = parse_year(request.args, default=2024)
    cache_key = f"standings_v2_{year}"  # v2: countback tie-break

    hit = _season_cache.get(cache_key)
    if hit:
        return jsonify(as_cached(hit))
    disk = get_cached_result(cache_key, max_age=ttl_for_season(year))
    if disk:
        _season_cache.set(cache_key, disk)
        return jsonify(as_cached(disk))

    try:
        schedule = provider.get_event_schedule(year)
    except Exception:
        log.exception("Schedule unavailable for %s", year)
        return jsonify(unavailable_body("The season schedule is unavailable right now. Please try again later.",
                                        "FastF1")), 503

    now = pd.Timestamp.now()
    completed = [
        e for _, e in schedule.iterrows()
        if e["EventFormat"] != "testing" and e["EventDate"] < now
    ]
    if not completed:
        return jsonify({"error": f"No completed races found for {year} yet."}), 404

    result = build_standings(year, completed)
    if result["racesLoaded"] == 0 or not result["driverStandings"]:
        return jsonify(unavailable_body("Race results are unavailable from the data provider right now.",
                                        "FastF1")), 503

    _season_cache.set(cache_key, result)
    if result["complete"]:
        # Only complete seasons go to disk; partial ones are retried soon.
        save_cached_result(cache_key, result)
    return jsonify(result)
