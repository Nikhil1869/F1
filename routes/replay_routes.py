"""
Race replay API.

    GET /api/replay/sessions   — races available for a season
    GET /api/replay/laps       — locally prepared lap timing and circuit outline
    GET /api/replay/basic      — fast metadata (event, entry list) from OpenF1
    GET /api/replay/telemetry  — chunked replay frames built from FastF1

Building a replay downloads full telemetry for every driver and can take
minutes on a cold cache, so ``/telemetry`` answers ``202`` while a bounded
background job prepares the data, then serves it in chunks.

What the frames contain (also returned as ``dataNotes``):
* Car X/Y, speed, gear, throttle, brake and DRS come from FastF1 telemetry,
  resampled onto a common clock with linear interpolation — positions
  between samples are estimates.
* The running order is derived from cumulative distance; it is not the
  official timing-screen order.
* The safety-car marker is an animation driven by track-status timing; the
  real car's position is not in the data.
"""

import gzip
import uuid
import json
import logging
import os
import threading
import warnings
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import numpy as np
import pandas as pd
from flask import Blueprint, Response, jsonify, request
from scipy.spatial import cKDTree

from config import CACHE_DIR, DEFAULT_YEAR, PRECOMPUTED_DIR
from extensions import limiter
from ml_models.tyre_model import estimate_tyre_wear_pct
from services import fastf1_service, openf1_service
from services.data_provider import provider
from services.provenance import DataStatus, provenance
from services.validation import (
    REPLAY_SAMPLE_RATES,
    parse_choice,
    parse_int,
    parse_round,
    parse_session_type,
    parse_year,
)

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

replay_bp = Blueprint("replay", __name__, url_prefix="/api/replay")

# Bump when the frame format or its calculation changes; old cache files are
# then ignored automatically. v3 = cumulative distance fix; v4 = inPit/retired fields.
REPLAY_SCHEMA_VERSION = 4

REPLAY_CACHE_DIR = os.path.join(CACHE_DIR, "replay_cache")
os.makedirs(REPLAY_CACHE_DIR, exist_ok=True)
os.makedirs(PRECOMPUTED_DIR, exist_ok=True)

DT = 0.5
DEFAULT_SAMPLE_RATE = 5
DEFAULT_REPLAY_CHUNK_SIZE = 1500
MIN_REPLAY_CHUNK_SIZE = 500
MAX_REPLAY_CHUNK_SIZE = 2000
MAX_CONCURRENT_REPLAY_JOBS = int(os.getenv("F1LAB_MAX_REPLAY_JOBS", "1"))

DATA_NOTES = [
    "Car positions, speed, gear, throttle, brake and DRS come from FastF1 telemetry.",
    "Values between telemetry samples are linearly interpolated onto a shared clock, so positions are approximate.",
    "The running order is calculated from distance travelled; it can differ briefly from official timing.",
    "The safety-car marker is animated from track-status timing — the real safety car's position is not in the data.",
    "Tyre wear is a simple heuristic estimate from compound and tyre age, not measured data.",
]

_telemetry_jobs = {}
_telemetry_jobs_lock = threading.Lock()
_replay_memory = OrderedDict()   # small LRU of parsed replay payloads
_replay_memory_lock = threading.Lock()
_REPLAY_MEMORY_MAX = 2
_encoded = OrderedDict()
_disk_lock = threading.Lock()
_encode_locks = [threading.Lock() for _ in range(8)]
_MAX_ENCODED_BYTES = 8 * 1024 * 1024


def _chunk_response(key, data, payload):
    """Bound gzip reuse by bytes. Only serve a hit for the same parsed replay."""
    if request.accept_encodings["gzip"] <= 0:
        response = jsonify(payload)
        response.vary.add("Accept-Encoding")
        return response
    cache_key = (key, payload["chunkIndex"], payload["chunkSize"])
    with _encode_locks[hash(cache_key) % len(_encode_locks)]:
        with _replay_memory_lock:
            body = _encoded.get(cache_key) if _replay_memory.get(key) is data else None
            if body is not None:
                _encoded.move_to_end(cache_key)
        hit = body is not None
        if not hit:
            body = gzip.compress(jsonify(payload).get_data(), compresslevel=5)
            with _replay_memory_lock:
                if _replay_memory.get(key) is data:
                    _encoded[cache_key] = body
                    while sum(map(len, _encoded.values())) > _MAX_ENCODED_BYTES or len(_encoded) > 32:
                        _encoded.popitem(last=False)
    response = Response(body, mimetype="application/json")
    response.headers["Content-Encoding"] = "gzip"
    response.headers["X-Replay-Cache"] = "hit" if hit else "miss"
    response.vary.add("Accept-Encoding")
    return response

TEAM_COLORS = {
    "Red Bull Racing": "#3671C6",
    "Ferrari": "#E8002D",
    "Mercedes": "#27F4D2",
    "McLaren": "#FF8000",
    "Aston Martin": "#229971",
    "Alpine": "#FF87BC",
    "Williams": "#64C4FF",
    "AlphaTauri": "#6692FF",
    "RB": "#6692FF",
    "Racing Bulls": "#6692FF",
    "Kick Sauber": "#52E252",
    "Alfa Romeo": "#C92D4B",
    "Haas F1 Team": "#B6BABD",
}


def _team_colour(row, team):
    raw = str(row.get("TeamColor") or "").strip().lstrip("#")
    if len(raw) == 6 and all(c in "0123456789abcdefABCDEF" for c in raw):
        return f"#{raw}"
    return TEAM_COLORS.get(team, "#FFFFFF")


def _replay_key(year, round_num, session_type, sample_rate):
    return f"replay_v{REPLAY_SCHEMA_VERSION}_{int(year)}_{int(round_num)}_{session_type}_sr{int(sample_rate)}"


def _cache_path(year, round_num, session_type, sample_rate):
    return os.path.join(REPLAY_CACHE_DIR, _replay_key(year, round_num, session_type, sample_rate) + ".json")


def _precomputed_path(year, round_num, session_type, sample_rate):
    return os.path.join(PRECOMPUTED_DIR, _replay_key(year, round_num, session_type, sample_rate) + ".json")


def _remember(key, data):
    with _replay_memory_lock:
        for variant in list(_encoded):
            if variant[0] == key:
                del _encoded[variant]
        _replay_memory[key] = data
        _replay_memory.move_to_end(key)
        while len(_replay_memory) > _REPLAY_MEMORY_MAX:
            _replay_memory.popitem(last=False)


def _load_replay_cache(year, round_num, session_type, sample_rate, refresh=False):
    """Memory → replay cache dir → committed precomputed dir. JSON only."""
    if refresh:
        return None
    key = _replay_key(year, round_num, session_type, sample_rate)
    with _replay_memory_lock:
        if key in _replay_memory:
            _replay_memory.move_to_end(key)
            return _replay_memory[key]
    with _disk_lock:
        with _replay_memory_lock:
            if key in _replay_memory:
                return _replay_memory[key]
        return _read_disk(key, year, round_num, session_type, sample_rate)


def _invalid_number(_):
    raise ValueError("Nonfinite replay sample")


def _valid_replay(data):
    if not isinstance(data, dict) or data.get("schemaVersion") != REPLAY_SCHEMA_VERSION:
        return False
    if not isinstance(data.get("dt"), (float, int)) or not 0 < data["dt"] < 60:
        return False
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        return False
    previous, lap = -1, 1
    for frame in frames:
        if not isinstance(frame, dict) or not isinstance(frame.get("drivers"), dict):
            return False
        if not isinstance(frame.get("t"), (float, int)) or frame["t"] <= previous:
            return False
        previous = frame["t"]
        for code, car in list(frame["drivers"].items()):
            if not isinstance(car, dict) or not all(isinstance(car.get(k), (int, float)) for k in ("dist", "lap", "x", "y")):
                return False
            # Older v4 caches padded late starters back to t=0 with lap 2 at zero distance.
            if car["dist"] == 0 and car["lap"] > 1 and lap == 1:
                del frame["drivers"][code]
        lap = max(lap, max((c["lap"] for c in frame["drivers"].values()), default=1))
        frame["lap"] = lap
    return True


def _read_disk(key, year, round_num, session_type, sample_rate):
    for path in (_cache_path(year, round_num, session_type, sample_rate),
                 _precomputed_path(year, round_num, session_type, sample_rate)):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f, parse_constant=_invalid_number)
        except (OSError, ValueError):
            log.warning("Ignoring unreadable replay cache %s", path)
            continue
        if _valid_replay(data):
            _remember(key, data)
            return data
    return None


def _save_replay_cache(data, year, round_num, session_type, sample_rate):
    path = _cache_path(year, round_num, session_type, sample_rate)
    tmp = path + "." + uuid.uuid4().hex + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), allow_nan=False)
        os.replace(tmp, path)
    except OSError:
        log.warning("Could not write replay cache %s", path, exc_info=True)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    _remember(_replay_key(year, round_num, session_type, sample_rate), data)


def _get_job(job_key):
    with _telemetry_jobs_lock:
        job = _telemetry_jobs.get(job_key)
        return dict(job) if job else None


def _set_job(job_key, **updates):
    with _telemetry_jobs_lock:
        job = _telemetry_jobs.setdefault(job_key, {})
        job.update(updates)
        return dict(job)


def _compute_safety_car_positions(frames, track_statuses, session):

    if not frames or not track_statuses:
        return [None] * len(frames)

    try:
        fastest_lap = session.laps.pick_fastest()
        if fastest_lap is None:
            return [None] * len(frames)
        tel = fastest_lap.get_telemetry()
        if tel is None or tel.empty:
            return [None] * len(frames)

        ref_xs = tel["X"].to_numpy().astype(float)
        ref_ys = tel["Y"].to_numpy().astype(float)

        t_old = np.linspace(0, 1, len(ref_xs))
        t_new = np.linspace(0, 1, 4000)
        ref_xs_dense = np.interp(t_new, t_old, ref_xs)
        ref_ys_dense = np.interp(t_new, t_old, ref_ys)

        ref_tree = cKDTree(np.column_stack((ref_xs_dense, ref_ys_dense)))
        diffs = np.sqrt(np.diff(ref_xs_dense)**2 + np.diff(ref_ys_dense)**2)
        ref_cumdist = np.concatenate(([0.0], np.cumsum(diffs)))
        ref_total = float(ref_cumdist[-1])

        dx = np.gradient(ref_xs_dense)
        dy = np.gradient(ref_ys_dense)
        norm = np.sqrt(dx**2 + dy**2)
        norm[norm == 0] = 1.0
        ref_nx, ref_ny = -dy / norm, dx / norm
    except Exception:
        return [None] * len(frames)

    sc_periods = []
    for status in track_statuses:
        if str(status.get("status", "")) == "4":
            sc_periods.append({
                "start_time": status["start_time"],
                "end_time": status.get("end_time"),
            })

    if not sc_periods:
        return [None] * len(frames)

    DEPLOY_PIT_EXIT_DURATION = 4.0
    DEPLOY_TOTAL_MAX = 120.0
    SC_OFFSET_METERS = 150
    RETURN_ACCEL_DURATION = 5.0
    RETURN_ACCEL_SPEED = 400.0
    RETURN_PIT_ENTER_DURATION = 3.0
    RETURN_TOTAL = RETURN_ACCEL_DURATION + RETURN_PIT_ENTER_DURATION
    PIT_OFFSET_INWARD = 400

    def _pos_at_dist(dist_m):
        d = dist_m % ref_total
        idx = min(int(np.searchsorted(ref_cumdist, d)), len(ref_xs_dense) - 1)
        return float(ref_xs_dense[idx]), float(ref_ys_dense[idx])

    def _idx_at_dist(dist_m):
        d = dist_m % ref_total
        return min(int(np.searchsorted(ref_cumdist, d)), len(ref_xs_dense) - 1)

    def _dist_of_point(x, y):
        _, idx = ref_tree.query([x, y])
        return float(ref_cumdist[int(idx)])

    pit_exit_track_dist = ref_total * 0.05
    pit_exit_idx = _idx_at_dist(pit_exit_track_dist)
    pit_exit_track_x, pit_exit_track_y = _pos_at_dist(pit_exit_track_dist)
    pit_exit_pit_x = float(ref_xs_dense[pit_exit_idx] + ref_nx[pit_exit_idx] * PIT_OFFSET_INWARD)
    pit_exit_pit_y = float(ref_ys_dense[pit_exit_idx] + ref_ny[pit_exit_idx] * PIT_OFFSET_INWARD)

    pit_entry_track_dist = ref_total * 0.95
    pit_entry_idx = _idx_at_dist(pit_entry_track_dist)
    pit_entry_track_x, pit_entry_track_y = _pos_at_dist(pit_entry_track_dist)
    pit_entry_pit_x = float(ref_xs_dense[pit_entry_idx] + ref_nx[pit_entry_idx] * PIT_OFFSET_INWARD)
    pit_entry_pit_y = float(ref_ys_dense[pit_entry_idx] + ref_ny[pit_entry_idx] * PIT_OFFSET_INWARD)

    def get_leader_info(frame):
        drivers = frame.get("drivers", {})
        if not drivers:
            return None, None
        best_code, best_progress = None, -1
        for code, pos in drivers.items():
            progress = (max(pos.get("lap", 1), 1) - 1) * ref_total + pos.get("dist", 0)
            if progress > best_progress:
                best_progress = progress
                best_code = code
        if best_code:
            px, py = drivers[best_code]["x"], drivers[best_code]["y"]
            return best_code, _dist_of_point(px, py)
        return None, None

    sc_state = {}
    sc_out = []

    for frame in frames:
        t = frame["t"]
        active_sc, active_sc_idx = None, None

        for sci, sc in enumerate(sc_periods):
            start = sc["start_time"]
            eff_end = sc.get("end_time") + RETURN_TOTAL if sc.get("end_time") else None
            if t >= start and (eff_end is None or t < eff_end):
                active_sc, active_sc_idx = sc, sci
                break

        if active_sc is None:
            sc_out.append(None)
            continue

        elapsed = t - active_sc["start_time"]
        sc_end = active_sc.get("end_time")

        if active_sc_idx not in sc_state:
            sc_state[active_sc_idx] = {
                "track_dist": pit_exit_track_dist, "caught_up": False,
                "last_t": t, "return_start_dist": None, "prev_leader_dist": None
            }
        state = sc_state[active_sc_idx]
        dt_frame = max(0.0, t - state["last_t"])
        state["last_t"] = t

        leader_code, leader_dist = get_leader_info(frame)

        if elapsed < DEPLOY_PIT_EXIT_DURATION:
            phase = "deploying"
            progress = elapsed / DEPLOY_PIT_EXIT_DURATION
            alpha = progress
            smooth_t = 0.5 - 0.5 * np.cos(progress * np.pi)
            sc_x = pit_exit_pit_x + smooth_t * (pit_exit_track_x - pit_exit_pit_x)
            sc_y = pit_exit_pit_y + smooth_t * (pit_exit_track_y - pit_exit_pit_y)

        elif elapsed < DEPLOY_PIT_EXIT_DURATION + DEPLOY_TOTAL_MAX and not state["caught_up"]:
            phase = "deploying"
            alpha = 1.0
            if leader_code is not None:
                if state["prev_leader_dist"] is not None and dt_frame > 0:
                    lmoved = leader_dist - state["prev_leader_dist"]
                    if lmoved > ref_total / 2: lmoved -= ref_total
                    elif lmoved < -ref_total / 2: lmoved += ref_total
                    lspeed = abs(lmoved) / dt_frame
                else:
                    lspeed = 55.0
                state["prev_leader_dist"] = leader_dist
                sc_speed = max(20.0, min(lspeed * 0.8, 60.0))
            else:
                sc_speed = 55.0

            state["track_dist"] = (state["track_dist"] + sc_speed * dt_frame) % ref_total
            sc_x, sc_y = _pos_at_dist(state["track_dist"])
            if leader_code is not None:
                gap_ahead = (state["track_dist"] - leader_dist) % ref_total
                if gap_ahead <= SC_OFFSET_METERS + 50:
                    state["caught_up"] = True

        elif sc_end is not None and t >= sc_end:
            return_elapsed = t - sc_end
            if return_elapsed < RETURN_ACCEL_DURATION:
                phase = "returning"
                alpha = 1.0
                state["track_dist"] = (state["track_dist"] + RETURN_ACCEL_SPEED * dt_frame) % ref_total
                sc_x, sc_y = _pos_at_dist(state["track_dist"])
            else:
                phase = "returning"
                pit_enter_elapsed = return_elapsed - RETURN_ACCEL_DURATION
                progress = min(1.0, pit_enter_elapsed / RETURN_PIT_ENTER_DURATION)
                alpha = max(0.0, 1.0 - progress)
                track_x, track_y = _pos_at_dist(state["track_dist"])
                smooth_t = 0.5 - 0.5 * np.cos(progress * np.pi)
                sc_x = track_x + smooth_t * (pit_entry_pit_x - track_x)
                sc_y = track_y + smooth_t * (pit_entry_pit_y - track_y)

        else:
            phase = "on_track"
            alpha = 1.0
            state["caught_up"] = True
            if leader_code is not None:
                state["track_dist"] = (leader_dist + SC_OFFSET_METERS) % ref_total
            else:
                state["track_dist"] = (state["track_dist"] + 100.0 * dt_frame) % ref_total
            sc_x, sc_y = _pos_at_dist(state["track_dist"])

        sc_out.append({
            "x": round(sc_x, 2), "y": round(sc_y, 2),
            "phase": phase, "alpha": round(alpha, 3)
        })

    return sc_out

def _seconds_or_none(value):
    try:
        return None if value is None or pd.isna(value) else float(value.total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def _pit_windows(laps_driver):
    """
    [(pit_in_seconds, pit_out_seconds), ...] in session time.

    FastF1 puts PitInTime on the in-lap and PitOutTime on the following
    out-lap. A pit-in without a matching pit-out (retired in the pits, or
    end of data) is left open-ended (out = None).
    """
    try:
        frame = laps_driver.sort_values("LapNumber")
    except Exception:
        return []
    if "PitInTime" not in frame or "PitOutTime" not in frame:
        return []
    ins = [_seconds_or_none(v) for v in frame["PitInTime"].tolist()]
    outs = [_seconds_or_none(v) for v in frame["PitOutTime"].tolist()]
    windows = []
    for i, pit_in in enumerate(ins):
        if pit_in is None:
            continue
        pit_out = next((o for o in outs[i + 1:] if o is not None and o >= pit_in), None)
        windows.append((pit_in, pit_out))
    return windows


def _in_pit(t, windows):
    return any(a <= t and (b is None or t <= b) for a, b in windows)


RETIREMENT_WINDOW = 20        # frames compared when detecting a stopped car
RETIREMENT_MIN_FRAME = 200    # ignore the first frames (grid, formation)


def build_frames(timeline, resampled, driver_info, laps_info, pit_windows=None):
    """
    Build replay frames from per-driver series already resampled onto
    ``timeline`` (session seconds).

    * ``dist`` is cumulative race distance, so ordering by it gives the
      running order across lap boundaries.
    * A driver whose final classification is a retirement and who stops
      moving is marked ``retired`` and frozen at their last position — they
      stay in the frame (the UI shows "OUT") instead of disappearing.
    * ``inPit`` comes from FastF1 pit-in/pit-out timing, not from position.
    """
    pit_windows = pit_windows or {}
    frames = []
    retired_at = {}
    for i, t in enumerate(timeline):
        frame = {"t": t, "lap": frames[-1]["lap"] if frames else 1, "drivers": {}}
        for code, d in resampled.items():
            if code in retired_at:
                frame["drivers"][code] = dict(retired_at[code])
                continue
            if "available" in d and not d["available"][i]:
                continue
            dist = float(d["dist"][i])
            lap = int(round(d["lap"][i]))
            if lap > frame["lap"]:
                frame["lap"] = lap
            info = laps_info.get(code, {}).get(lap, {"compound": "UNKNOWN", "life": None, "wear": None})
            entry = {
                "x": round(float(d["x"][i]), 1),
                "y": round(float(d["y"][i]), 1),
                "dist": round(dist, 1),
                "lap": lap,
                "speed": int(d["speed"][i]),
                "gear": int(d["gear"][i]),
                "drs": int(d["drs"][i]),
                "throttle": round(float(d["throttle"][i]), 1),
                "brake": round(float(d["brake"][i]), 1),
                "compound": info["compound"],
                "tyreLife": info["life"],
                "tyreWearEstimate": info.get("wear"),
                "inPit": _in_pit(t, pit_windows.get(code, [])),
                "retired": False,
            }
            if i > RETIREMENT_MIN_FRAME and driver_info.get(code, {}).get("isRetired"):
                moved = dist - float(d["dist"][i - RETIREMENT_WINDOW])
                if moved < 1.0:
                    entry.update(retired=True, speed=0, throttle=0.0, inPit=False)
                    retired_at[code] = entry
            frame["drivers"][code] = entry
        frames.append(frame)
    return frames


def _process_single_driver(args):
    """
    Collect one driver's telemetry for every lap.

    ``dist`` is cumulative race distance. FastF1's per-lap ``Distance``
    restarts at 0 every lap, so each lap's values are offset by the total
    length of the laps before it. (Previously the offset was never advanced,
    which made the running order sort by distance-into-the-lap and removed
    retired drivers from the replay at their first lap crossing.)
    """
    driver_no, session, driver_code = args[:3]
    sample_rate = max(1, int(args[3] if len(args) > 3 and args[3] else 1))
    try:
        laps_driver = session.laps.pick_drivers(driver_no)
        if laps_driver.empty:
            return None

        t_all, x_all, y_all = [], [], []
        dist_all, lap_all, speed_all = [], [], []
        gear_all, drs_all, throttle_all, brake_all = [], [], [], []
        lap_lengths = []

        total_d = 0.0
        laps_info = {}
        pit_windows = _pit_windows(laps_driver)

        for _, lap in laps_driver.iterlaps():
            lap_tel = lap.get_telemetry()
            lap_num = int(lap.LapNumber)
            compound = str(lap.Compound) if pd.notna(lap.Compound) else "UNKNOWN"
            life = int(lap.TyreLife) if pd.notna(lap.TyreLife) else None

            laps_info[lap_num] = {
                "compound": compound,
                "life": life,
                "wear": estimate_tyre_wear_pct(compound, life),
            }
            if lap_tel is None or lap_tel.empty or "Distance" not in lap_tel:
                continue

            lap_length = float(np.nanmax(lap_tel["Distance"].to_numpy())) if len(lap_tel) else 0.0
            if sample_rate > 1 and len(lap_tel) > sample_rate:
                lap_tel = lap_tel.iloc[::sample_rate].copy()

            t_lap = lap_tel["SessionTime"].dt.total_seconds().to_numpy()
            d_lap = lap_tel["Distance"].to_numpy()

            t_all.append(t_lap)
            x_all.append(lap_tel["X"].to_numpy())
            y_all.append(lap_tel["Y"].to_numpy())
            dist_all.append(total_d + d_lap)
            lap_all.append(np.full_like(t_lap, lap_num))
            speed_all.append(lap_tel["Speed"].to_numpy())
            gear_all.append(lap_tel["nGear"].to_numpy())
            drs_all.append(lap_tel["DRS"].to_numpy())
            throttle_all.append(lap_tel["Throttle"].to_numpy())
            brake_all.append(lap_tel["Brake"].astype(float).to_numpy() if "Brake" in lap_tel
                             else np.zeros_like(t_lap))

            if np.isfinite(lap_length) and lap_length > 0:
                total_d += lap_length
                lap_lengths.append(lap_length)

        if not t_all:
            return None

        t = np.concatenate(t_all)
        order = np.argsort(t)

        return {
            "code": driver_code, "data": {
                "t": t[order],
                "x": np.concatenate(x_all)[order], "y": np.concatenate(y_all)[order],
                "dist": np.concatenate(dist_all)[order], "lap": np.concatenate(lap_all)[order],
                "speed": np.concatenate(speed_all)[order], "gear": np.concatenate(gear_all)[order],
                "drs": np.concatenate(drs_all)[order], "throttle": np.concatenate(throttle_all)[order],
                "brake": np.concatenate(brake_all)[order],
            },
            "laps_info": laps_info,
            "lap_lengths": lap_lengths,
            "pit_windows": pit_windows,
            "t_min": t.min(), "t_max": t.max(),
        }
    except Exception:
        log.warning("Error processing replay telemetry for driver %s", driver_code, exc_info=True)
        return None


ARCHIVE_START = 2014


def _packed_path(key, chunk):
    return os.path.join(PRECOMPUTED_DIR, "packed", f"{key}-{chunk}.json.gz")


def _packed_response(key, chunk):
    if not os.path.isfile(_packed_path(key, 0)):
        return None
    if chunk > 1:
        return jsonify(error="Chunk does not exist."), 404
    try:
        with open(_packed_path(key, chunk), "rb") as stream:
            body = stream.read()
        encoded = request.accept_encodings["gzip"] > 0
        response = Response(body if encoded else gzip.decompress(body), mimetype="application/json")
        if encoded:
            response.headers["Content-Encoding"] = "gzip"
        response.vary.add("Accept-Encoding")
        return response
    except (OSError, EOFError):
        return jsonify(error="Replay segment unavailable. Choose the timing replay."), 503


def _archive_file(year, round_num=None):
    stem = str(year) if round_num is None else f"{year}-{round_num}"
    return os.path.join(PRECOMPUTED_DIR, "lap_replays", stem + ".json")


def _archive_read(year, round_num=None):
    try:
        with open(_archive_file(year, round_num), encoding="utf-8") as source:
            return json.load(source, parse_constant=_invalid_number)
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        log.warning("Unreadable local lap archive for %s/%s", year, round_num)
        return None


@replay_bp.get("/laps")
def timed_laps():
    year = parse_year(request.args, default=DEFAULT_YEAR, minimum=ARCHIVE_START)
    round_num = parse_round(request.args)
    data = _archive_read(year, round_num)
    if (not isinstance(data, dict) or data.get("version") != 1 or data.get("year") != year
            or data.get("round") != round_num or not data.get("track") or not data.get("drivers")
            or not data.get("timingSource") or not data.get("totalLaps")):
        return jsonify({"error": "Lap timing is unavailable for this race."}), 404
    data["fidelity"] = "historical_timing_estimated_positions"
    data["provenance"] = provenance(
        DataStatus.ESTIMATED, data["timingSource"],
        notes=["Car locations are interpolated from lap times on a reference circuit outline."])
    return jsonify(data)


@replay_bp.route("/sessions")
def available_sessions():
    year = parse_year(request.args, default=DEFAULT_YEAR, minimum=ARCHIVE_START)
    archive = _archive_read(year)
    if isinstance(archive, list) and archive:
        events = []
        for event in archive:
            if not isinstance(event, dict) or not isinstance(event.get("round"), int):
                continue
            rnd = event["round"]
            available = os.path.isfile(_archive_file(year, rnd))
            packed = os.path.isfile(_packed_path(_replay_key(year, rnd, "R", DEFAULT_SAMPLE_RATE), 0))
            measured = packed or any(os.path.isfile(path(year, rnd, "R", DEFAULT_SAMPLE_RATE))
                           for path in (_cache_path, _precomputed_path))
            events.append({**event, "hasLapReplay": available, "hasTelemetry": measured})
        if events:
            return jsonify(year=year, events=events, archive=True)
    if year < 2018:
        return jsonify(year=year, events=[])
    try:
        events = provider.get_session_list(year, completed_only=True)
    except Exception:
        log.exception("Replay session list failed for %s", year)
        return jsonify({"error": "The race list is unavailable right now."}), 503
    return jsonify({"year": year, "events": events})


@replay_bp.route("/basic")
def replay_basic():
    """Step 1 of lazy loading: quick event + entry-list metadata."""
    year = parse_year(request.args, default=DEFAULT_YEAR)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args)

    try:
        schedule = openf1_service.get_event_schedule(year)
        session_key = None
        event_name = f"Round {round_num}"
        country = ""
        for ev in schedule:
            if ev.get("round") == round_num:
                session_key = ev.get("session_key")
                event_name = ev.get("name", event_name)
                country = ev.get("country", "")
                break

        if not session_key:
            schedule_df = fastf1_service.get_event_schedule(year)
            for _, row in schedule_df.iterrows():
                if int(row.get("RoundNumber", 0)) == round_num:
                    event_name = row.get("EventName", event_name)
                    country = row.get("Country", "")
                    break

        raw_drivers = openf1_service.get_drivers(session_key) if session_key else []
        driver_info = {}
        for d in raw_drivers:
            abbr = d.get("name_acronym", "")
            if not abbr:
                continue
            color = d.get("team_colour") or "FFFFFF"
            if not color.startswith("#"):
                color = f"#{color}"
            driver_info[abbr] = {
                "abbreviation": abbr,
                "firstName": d.get("first_name", ""),
                "lastName": d.get("last_name", ""),
                "team": d.get("team_name", ""),
                "teamColor": color,
                "position": None,
                "isRetired": False,
            }

        return jsonify({
            "year": year,
            "round": round_num,
            "session": session_type,
            "sessionKey": session_key,
            "eventName": event_name,
            "sessionInfo": {"eventName": event_name, "country": country, "year": year},
            "drivers": driver_info,
        })
    except Exception:
        log.exception("Replay metadata failed for %s round %s", year, round_num)
        return jsonify({"error": "Race information is unavailable right now."}), 503


def _build_sampled_replay_data(year, round_num, session_type, sample_rate):
    session, sample_rate = fastf1_service.get_sampled_telemetry(
        (year, round_num, session_type), sample_rate=sample_rate
    )

    driver_info = {}
    for _, row in session.results.iterrows():
        abbr = row.get("Abbreviation", "")
        team = row.get("TeamName", "Unknown")
        if abbr:
            status = row.get("Status", "Finished")
            finished = status in ["Finished"] or "Lap" in str(status)
            driver_info[abbr] = {
                "abbreviation": abbr,
                "firstName": row.get("FirstName", ""),
                "lastName": row.get("LastName", ""),
                "team": team,
                "teamColor": _team_colour(row, team),
                "position": int(row["Position"]) if pd.notna(row.get("Position")) else None,
                "isRetired": not finished,
            }

    track_coords = []
    drs_zones = []
    fastest = session.laps.pick_fastest()
    if fastest is not None:
        pos = fastest.get_pos_data()
        if pos is not None and not pos.empty:
            step = max(1, len(pos) // 300)
            for i in range(0, len(pos), step):
                track_coords.append([round(float(pos["X"].iloc[i]), 1), round(float(pos["Y"].iloc[i]), 1)])
            if track_coords:
                track_coords.append(track_coords[0])

        tel = fastest.get_telemetry()
        if tel is not None and not tel.empty and "DRS" in tel.columns:
            in_drs = False
            start_idx = 0
            for i in range(len(tel)):
                drs_val = tel["DRS"].iloc[i]
                if drs_val >= 10 and not in_drs:
                    in_drs = True
                    start_idx = i
                elif drs_val < 10 and in_drs:
                    in_drs = False
                    end_idx = i
                    drs_coords = []
                    for j in range(start_idx, end_idx, max(1, (end_idx - start_idx) // 20)):
                        drs_coords.append([round(float(tel["X"].iloc[j]), 1), round(float(tel["Y"].iloc[j]), 1)])
                    if drs_coords:
                        drs_zones.append(drs_coords)
            if in_drs:
                drs_coords = []
                for j in range(start_idx, len(tel), max(1, (len(tel) - start_idx) // 20)):
                    drs_coords.append([round(float(tel["X"].iloc[j]), 1), round(float(tel["Y"].iloc[j]), 1)])
                if drs_coords:
                    drs_zones.append(drs_coords)

    driver_args = [
        (d_no, session, session.get_driver(d_no)["Abbreviation"], sample_rate)
        for d_no in session.drivers
    ]
    driver_data = {}
    driver_laps_info = {}
    driver_pits = {}
    lap_lengths = []
    t_global_min, t_global_max = None, None

    with ThreadPoolExecutor(max_workers=min(len(driver_args), 8) or 1) as executor:
        for result in executor.map(_process_single_driver, driver_args):
            if result:
                driver_data[result["code"]] = result["data"]
                driver_laps_info[result["code"]] = result["laps_info"]
                lap_lengths.extend(result.get("lap_lengths", []))
                driver_pits[result["code"]] = {"pit_windows": result.get("pit_windows", [])}
                if t_global_min is None or result["t_min"] < t_global_min:
                    t_global_min = result["t_min"]
                if t_global_max is None or result["t_max"] > t_global_max:
                    t_global_max = result["t_max"]

    if not driver_data:
        raise ValueError("No valid telemetry data found for any driver")

    local_dt = DT * sample_rate
    timeline = np.arange(t_global_min, t_global_max, local_dt) - t_global_min
    resampled_data = {code: {} for code in driver_data.keys()}

    for code, dd in driver_data.items():
        t_shifted = dd["t"] - t_global_min
        # Do not synthesize a lap before first contact or draw across long outages.
        left = np.searchsorted(t_shifted, timeline, side="right") - 1
        idx = np.clip(left, 0, len(t_shifted) - 1)
        following = np.minimum(idx + 1, len(t_shifted) - 1)
        available = (left >= 0) & ((timeline - t_shifted[idx] <= local_dt) |
                                  (t_shifted[following] - t_shifted[idx] <= max(10, 3 * local_dt)))
        if not driver_info.get(code, {}).get("isRetired"):
            available &= timeline <= t_shifted[-1] + local_dt
        resampled_data[code] = {
            "available": available,
            "x": np.interp(timeline, t_shifted, dd["x"]),
            "y": np.interp(timeline, t_shifted, dd["y"]),
            "dist": np.interp(timeline, t_shifted, dd["dist"]),
            "lap": np.asarray(dd["lap"])[idx],
            "speed": np.interp(timeline, t_shifted, dd["speed"]),
            "gear": np.interp(timeline, t_shifted, dd["gear"]),
            "drs": np.interp(timeline, t_shifted, dd["drs"]),
            "throttle": np.interp(timeline, t_shifted, dd["throttle"]),
            "brake": np.interp(timeline, t_shifted, dd["brake"]),
        }

    formatted_statuses = []
    if hasattr(session, "track_status") and not session.track_status.empty:
        for _, ts in session.track_status.iterrows():
            sts = timedelta.total_seconds(ts["Time"]) - t_global_min
            if formatted_statuses:
                formatted_statuses[-1]["end_time"] = sts
            formatted_statuses.append({"status": ts["Status"], "start_time": sts, "end_time": None})

    race_control_messages = []
    if hasattr(session, "race_control_messages") and not session.race_control_messages.empty:
        for _, msg in session.race_control_messages.iterrows():
            time_val = msg["Time"]
            if hasattr(time_val, "total_seconds"):
                msg_time = time_val.total_seconds() - t_global_min
            else:
                msg_time = (time_val - session.t0_date).total_seconds() - t_global_min
            if msg_time < 0.0:
                msg_time = 0.0
            race_control_messages.append({
                "time": round(msg_time, 3),
                "category": str(msg.get("Category", "")),
                "message": str(msg.get("Message", "")),
                "flag": str(msg.get("Flag", "")),
                "scope": str(msg.get("Scope", "")),
                "sector": str(msg.get("Sector", "")),
                "racingNumber": str(msg.get("RacingNumber", "")),
            })

    weather_frames = []
    if hasattr(session, "weather_data") and not session.weather_data.empty:
        w_df = session.weather_data
        w_time = w_df["Time"].dt.total_seconds().to_numpy() - t_global_min
        valid_w = w_time > 0
        w_df = w_df.loc[valid_w].reset_index(drop=True)
        w_time = w_time[valid_w]
        if len(w_time) > 0:
            for _, t in enumerate(timeline):
                idx = np.searchsorted(w_time, t)
                idx = min(idx, len(w_time) - 1)
                weather_frames.append({
                    "air_temp": round(float(w_df["AirTemp"].iloc[idx]), 1),
                    "track_temp": round(float(w_df["TrackTemp"].iloc[idx]), 1),
                    "humidity": round(float(w_df["Humidity"].iloc[idx]), 1),
                    "wind_speed": round(float(w_df["WindSpeed"].iloc[idx]), 1),
                    "wind_direction": round(float(w_df["WindDirection"].iloc[idx]), 1),
                    "rainfall": bool(w_df["Rainfall"].iloc[idx]),
                })

    pit_windows = {code: [(start - t_global_min, end - t_global_min if end is not None else None)
                          for start, end in info.get("pit_windows", [])] for code, info in driver_pits.items()}
    frames = build_frames(timeline, resampled_data, driver_info, driver_laps_info, pit_windows)

    sc_frames = _compute_safety_car_positions(frames, formatted_statuses, session)
    for i, frame in enumerate(frames):
        frame["safety_car"] = sc_frames[i] if sc_frames is not None and i < len(sc_frames) else None
        frame["weather"] = weather_frames[i] if weather_frames and i < len(weather_frames) else None

    try:
        circuit_info = session.get_circuit_info()
        rotation_deg = float(circuit_info.rotation) if circuit_info is not None else 0.0
    except Exception:
        rotation_deg = 0.0
    circuit_length = None
    if lap_lengths:
        circuit_length = round(float(np.median(lap_lengths)), 1)
    total_laps = int(frames[-1]["lap"]) if frames else 1

    return {
        "year": year,
        "round": round_num,
        "eventName": session.event["EventName"],
        "track": track_coords,
        "totalLaps": total_laps,
        "drivers": driver_info,
        "frames": frames,
        "dt": local_dt,
        "sampleRate": sample_rate,
        "drsZones": drs_zones,
        "raceControlMessages": race_control_messages,
        "sessionInfo": {
            "eventName": session.event["EventName"],
            "circuitName": session.event.get("EventName", ""),
            "country": session.event.get("Country", ""),
            "year": year,
            "date": str(session.event.get("EventDate", "")),
            "totalLaps": total_laps,
            "circuitLength": circuit_length,
            "rotation": rotation_deg,
        },
        "dataSource": getattr(session, "data_source", "FastF1"),
        "dataNotes": [note.replace("FastF1", getattr(session, "data_source", "FastF1")) for note in DATA_NOTES],
        "schemaVersion": REPLAY_SCHEMA_VERSION,
    }

def _prepare_telemetry_job(job_key, year, round_num, session_type, sample_rate):
    _set_job(job_key, status="running", error=None)
    try:
        data = _build_sampled_replay_data(year, round_num, session_type, sample_rate)
        _save_replay_cache(data, year, round_num, session_type, sample_rate)
        _set_job(job_key, status="complete")
    except Exception:
        log.exception("Replay build failed for %s", job_key)
        _set_job(job_key, status="failed",
                 error="We could not prepare telemetry for this race. The data provider may not have it.")


def _start_telemetry_job(job_key, year, round_num, session_type, sample_rate):
    with _telemetry_jobs_lock:
        existing = _telemetry_jobs.get(job_key)
        if existing and existing.get("status") in {"queued", "running"}:
            return dict(existing), True
        running = sum(1 for j in _telemetry_jobs.values() if j.get("status") in {"queued", "running"})
        if running >= MAX_CONCURRENT_REPLAY_JOBS:
            return None, False
        _telemetry_jobs[job_key] = {"status": "queued", "error": None}
        job = dict(_telemetry_jobs[job_key])
    threading.Thread(
        target=_prepare_telemetry_job,
        args=(job_key, year, round_num, session_type, sample_rate),
        name=f"replay-{job_key}",
        daemon=True,
    ).start()
    return job, True


@replay_bp.route("/telemetry")
# Polling while a replay is prepared and fetching chunks are cheap; the
# expensive part (building a replay) is capped by MAX_CONCURRENT_REPLAY_JOBS.
@limiter.limit("60 per minute")
def replay_telemetry():
    """
    Step 2 of lazy loading: chunked replay frames.

    202 → still preparing (retry after ``retryAfterMs``)
    200 → a chunk of frames; chunk 0 also carries track, drivers and notes
    503 → too many replays are being prepared right now
    """
    year = parse_year(request.args, default=DEFAULT_YEAR)
    round_num = parse_round(request.args)
    session_type = parse_session_type(request.args)
    sample_rate = parse_choice(request.args, "sample_rate", DEFAULT_SAMPLE_RATE, REPLAY_SAMPLE_RATES, cast=int)
    chunk_size = parse_int(request.args, "chunk_size", DEFAULT_REPLAY_CHUNK_SIZE,
                           MIN_REPLAY_CHUNK_SIZE, MAX_REPLAY_CHUNK_SIZE)
    chunk_index = parse_int(request.args, "chunk", 0, 0, 10_000)

    job_key = _replay_key(year, round_num, session_type, sample_rate)
    if chunk_size == DEFAULT_REPLAY_CHUNK_SIZE:
        packed = _packed_response(job_key, chunk_index)
        if packed is not None:
            return packed
    data = _load_replay_cache(year, round_num, session_type, sample_rate)

    if data is None:
        job = _get_job(job_key)
        if job and job.get("status") == "failed" and request.args.get("retry", "false").lower() != "true":
            return jsonify({"status": "failed", "error": job.get("error")}), 502
        job, accepted = _start_telemetry_job(job_key, year, round_num, session_type, sample_rate)
        if not accepted:
            resp = jsonify({"status": "busy",
                            "error": "Another race replay is being prepared. Please try again in a minute."})
            resp.headers["Retry-After"] = "30"
            return resp, 503
        return jsonify({
            "status": job.get("status", "queued"),
            "message": "Preparing telemetry. The first load of a race can take a few minutes.",
            "retryAfterMs": 3000,
        }), 202

    frames = data["frames"]
    total_frames = len(frames)
    total_chunks = max(1, (total_frames + chunk_size - 1) // chunk_size)
    if chunk_index >= total_chunks:
        return jsonify({"error": f"Chunk {chunk_index} does not exist (total {total_chunks})."}), 404

    start_idx = chunk_index * chunk_size
    end_idx = min(start_idx + chunk_size, total_frames)
    payload = {
        "status": "ready",
        "fidelity": "full_telemetry",
        "chunkIndex": chunk_index,
        "totalChunks": total_chunks,
        "chunkSize": chunk_size,
        "totalFrames": total_frames,
        "startFrame": start_idx,
        "endFrame": end_idx,
        "frames": frames[start_idx:end_idx],
        "dt": data["dt"],
        "sampleRate": data.get("sampleRate", sample_rate),
        "hasMore": chunk_index + 1 < total_chunks,
    }
    if chunk_index == 0:
        for key in ("track", "drsZones", "drivers", "raceControlMessages", "sessionInfo",
                    "totalLaps", "eventName", "dataNotes"):
            payload[key] = data.get(key)
        payload["provenance"] = provenance(
            DataStatus.ESTIMATED, data.get("dataSource", "FastF1") + " telemetry",
            notes=["Positions between telemetry samples are interpolated; running order is calculated."])
    return _chunk_response(job_key, data, payload)
