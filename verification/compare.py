"""
Compare what the app returns with independent reference data (F1DB).

Every function takes plain JSON (the app's response) and reference rows, and
returns a finding:

    {"check": str, "status": "MATCH" | "DIFF" | "SKIPPED", "details": [...]}

MATCH means the app agrees with the independent source on every compared
value. DIFF lists each disagreement so it can be investigated; it is not
automatically a bug in the app (the source may be wrong, or the FIA may have
changed a result later). SKIPPED says why nothing was compared.
"""

LAP_LENGTH_TOLERANCE = 0.03      # 3 % of the official lap length
LAP_TIME_TOLERANCE_S = 0.0015    # timing is published to the millisecond


def finding(check, details, skipped_reason=None):
    if skipped_reason:
        return {"check": check, "status": "SKIPPED", "details": [skipped_reason]}
    return {"check": check, "status": "DIFF" if details else "MATCH", "details": details}


def _team_mapping_issues(pairs):
    """pairs: [(ref_team, app_team)] -> problems if the naming is not one-to-one."""
    ref_to_app, app_to_ref = {}, {}
    for ref, app in pairs:
        ref_to_app.setdefault(ref, set()).add(app)
        app_to_ref.setdefault(app, set()).add(ref)
    issues = [f"reference team {r!r} appears as {sorted(a)} in the app" for r, a in ref_to_app.items() if len(a) > 1]
    issues += [f"app team {a!r} covers reference teams {sorted(r)}" for a, r in app_to_ref.items() if len(r) > 1]
    return issues


def compare_classification(app_overview, ref_rows):
    """Race (or sprint) classification: finishing order, drivers, teams, retirements."""
    check = "classification"
    drivers = (app_overview or {}).get("drivers") or []
    if not drivers:
        return finding(check, [], "the app returned no classification")
    if not ref_rows:
        return finding(check, [], "no reference classification for this session")
    details = []
    app_codes = {d.get("driver") for d in drivers}
    ref_codes = {r["code"] for r in ref_rows}
    if app_codes != ref_codes:
        details.append(f"driver sets differ: only app {sorted(app_codes - ref_codes)}, "
                       f"only reference {sorted(ref_codes - app_codes)}")
    app_by_code = {d.get("driver"): d for d in drivers}
    for r in ref_rows:
        if r["position"] is None:
            continue
        app = app_by_code.get(r["code"])
        if app is None:
            continue
        app_pos = app.get("classifiedPosition", app.get("position"))
        try:
            app_pos = int(app_pos)
        except (TypeError, ValueError):
            app_pos = None
        if app_pos != r["position"]:
            details.append(f"{r['code']}: app P{app_pos}, reference P{r['position']}")
    if any("classifiedPosition" in d for d in drivers):
        app_out = {d["driver"] for d in drivers if not str(d.get("classifiedPosition", "")).isdigit()}
        ref_out = {r["code"] for r in ref_rows if r["position"] is None}
        if app_out != ref_out:
            details.append(f"not-classified sets differ: app {sorted(app_out)}, reference {sorted(ref_out)}")
    details += _team_mapping_issues([(r["team"], app_by_code[r["code"]].get("team"))
                                     for r in ref_rows if r["code"] in app_by_code])
    return finding(check, details)


def compare_standings(app_standings, ref):
    """Season driver and constructor tables (positions and points)."""
    check = "standings"
    if not app_standings or not app_standings.get("driverStandings"):
        return finding(check, [], "the app returned no standings")
    details = []
    app_d = [(d["position"], d["driver"], float(d["points"])) for d in app_standings["driverStandings"]]
    ref_d = [(r["position"], r["code"], float(r["points"])) for r in ref["drivers"]]
    for got, want in zip(app_d, ref_d):
        if got != want:
            details.append(f"driver P{want[0]}: app {got[1]} {got[2]:g}, reference {want[1]} {want[2]:g}")
    if len(app_d) != len(ref_d):
        details.append(f"driver table length: app {len(app_d)}, reference {len(ref_d)}")
    app_t = [(t["position"], t["team"], float(t["points"])) for t in app_standings.get("teamStandings", [])]
    ref_t = [(r["position"], r["team"], float(r["points"])) for r in ref["constructors"]]
    details += _team_mapping_issues([(w[1], g[1]) for g, w in zip(app_t, ref_t)])
    for got, want in zip(app_t, ref_t):
        if got[0] != want[0] or abs(got[2] - want[2]) > 1e-6:
            details.append(f"constructor P{want[0]}: app {got[1]} {got[2]:g}, reference {want[1]} {want[2]:g}")
    return finding(check, details)


def compare_fastest_lap(app_laptimes, ref_fastest_ms, ref_fastest_lap_no=None):
    """Overall fastest race lap: driver and time."""
    check = "fastest lap"
    laps = (app_laptimes or {}).get("fastestLaps") or []
    if not laps:
        return finding(check, [], "the app returned no lap times")
    if not ref_fastest_ms:
        return finding(check, [], "no reference fastest laps for this race")
    best_code = min(ref_fastest_ms, key=ref_fastest_ms.get)
    best_s = ref_fastest_ms[best_code] / 1000
    top = laps[0]
    details = []
    if top.get("driver") != best_code:
        details.append(f"fastest driver: app {top.get('driver')}, reference {best_code}")
    if abs(float(top.get("time", 0)) - best_s) > LAP_TIME_TOLERANCE_S:
        details.append(f"fastest time: app {top.get('time')} s, reference {best_s:.3f} s")
    if ref_fastest_lap_no is not None and top.get("lap") != ref_fastest_lap_no:
        details.append(f"fastest lap number: app {top.get('lap')}, reference {ref_fastest_lap_no}")
    return finding(check, details)


def compare_pit_stops(app_strategy, ref_counts):
    """Pit stops per driver, from the app's tyre stints (stints - 1)."""
    check = "pit stops"
    drivers = (app_strategy or {}).get("drivers") or []
    if not drivers:
        return finding(check, [], "the app returned no stints")
    if not ref_counts:
        return finding(check, [], "no reference pit stops for this race")
    details = []
    for d in drivers:
        stops = max(len(d.get("stints") or []) - 1, 0)
        ref = ref_counts.get(d.get("driver"), 0)
        if stops != ref:
            details.append(f"{d.get('driver')}: app {stops} (from stints), reference {ref}")
    return finding(check, details)


def check_lap_length(app_telemetry, ref_course_km):
    """Aligned telemetry should span one official lap length (within 3 %)."""
    check = "telemetry lap length"
    distance = (app_telemetry or {}).get("distance") or []
    if not distance:
        return finding(check, [], "the app returned no telemetry")
    if not ref_course_km:
        return finding(check, [], "no reference lap length")
    got_m = float(max(distance))
    want_m = ref_course_km * 1000
    rel = abs(got_m - want_m) / want_m
    details = [] if rel <= LAP_LENGTH_TOLERANCE else [
        f"aligned distance {got_m:.0f} m vs official {want_m:.0f} m ({rel:.1%})"]
    return finding(check, details)


def track_direction(points):
    """CLOCKWISE / ANTI_CLOCKWISE for a closed path in y-up coordinates (shoelace)."""
    if not points or len(points) < 4:
        return None
    area = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        area += x1 * y2 - x2 * y1
    if area == 0:
        return None
    return "ANTI_CLOCKWISE" if area > 0 else "CLOCKWISE"


def check_track_direction(app_replay_basic, ref_direction):
    """Driving direction of the replay track outline vs the official circuit direction."""
    check = "track direction"
    track = (app_replay_basic or {}).get("track") or []
    got = track_direction([tuple(p) for p in track])
    if got is None:
        return finding(check, [], "the app returned no usable track outline")
    if ref_direction not in ("CLOCKWISE", "ANTI_CLOCKWISE"):
        return finding(check, [], "no reference direction")
    return finding(check, [] if got == ref_direction else [f"app {got}, reference {ref_direction}"])


def compare_replay_order(final_frame, ref_rows):
    """Running order in the last replay frame vs the official classification (classified cars)."""
    check = "replay final order"
    cars = (final_frame or {}).get("drivers") or {}
    if not cars:
        return finding(check, [], "no replay frames")
    # Same rule as the replay UI: running cars by race distance, retired cars last.
    order = [code for code, c in sorted(cars.items(),
                                        key=lambda kv: (bool(kv[1].get("retired")), -float(kv[1].get("dist") or 0)))]
    classified = [r["code"] for r in ref_rows if r["position"] is not None]
    details = []
    for i, code in enumerate(classified):
        if i >= len(order) or order[i] != code:
            details.append(f"P{i + 1}: replay {order[i] if i < len(order) else None}, reference {code}")
    return finding(check, details)
