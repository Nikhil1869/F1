"""
Distance-based alignment of telemetry traces.

Why this exists
---------------
Two drivers' laps are sampled independently: FastF1 merges car data (~4 Hz)
with position data (~4 Hz) at slightly different instants, so sample *n* of
one driver is not at the same place on track as sample *n* of the other. The
old telemetry page paired samples by array index, which drifted by tens of
metres over a lap and made braking points look earlier or later than they
were.

Here every trace is resampled onto one shared distance grid (metres from the
start of the lap). This is *spatial* alignment: values are compared at the
same point on the circuit, not at the same moment in time. The time gap
between drivers at each point is reported separately as ``delta``.

Rules (each one has a regression test in tests/test_telemetry_alignment.py):

* Samples with a missing or non-finite distance are dropped.
* Non-monotonic distances are sorted; duplicate distances keep the first
  sample. Both are counted in ``diagnostics``.
* Continuous channels (speed, throttle, RPM, time) are linearly
  interpolated; step channels (gear, brake, DRS) hold the previous value —
  interpolating a gear between 3 and 4 would invent "gear 3.5".
* No extrapolation: grid points before a trace's first or after its last
  valid sample are ``None`` (partial laps stay partial).
* Gaps are not bridged: where the two samples around a grid point are
  further apart than ``max_gap`` metres, the value is ``None``. Missing data
  stays visibly missing instead of becoming a straight line or a zero.
"""

from dataclasses import dataclass, field

import numpy as np

CONTINUOUS = "linear"
STEP = "previous"

CHANNEL_KINDS = {
    "speed": CONTINUOUS,
    "throttle": CONTINUOUS,
    "rpm": CONTINUOUS,
    "time": CONTINUOUS,
    "gear": STEP,
    "brake": STEP,
    "drs": STEP,
}

UNITS = {
    "distance": "m",
    "speed": "km/h",
    "throttle": "%",
    "rpm": "rpm",
    "time": "s",
    "gear": "gear",
    "brake": "on/off (1/0)",
    "drs": "raw DRS code",
    "delta": "s",
}

DECIMALS = {"speed": 1, "throttle": 1, "rpm": 0, "time": 3, "gear": 0, "brake": 0, "drs": 0}


@dataclass
class CleanTrace:
    distance: np.ndarray
    channels: dict
    diagnostics: dict = field(default_factory=dict)


def _as_float_array(values):
    out = np.empty(len(values), dtype=float)
    for i, v in enumerate(values):
        try:
            out[i] = float(v)
        except (TypeError, ValueError):
            out[i] = np.nan
    return out


def clean_trace(distance, channels):
    """Drop invalid distances, sort, and de-duplicate one driver's samples."""
    d = _as_float_array(distance)
    chans = {name: _as_float_array(vals) for name, vals in channels.items()}
    n_in = len(d)
    for name, arr in chans.items():
        if len(arr) != n_in:
            raise ValueError(f"channel '{name}' has {len(arr)} samples, distance has {n_in}")

    keep = np.isfinite(d)
    d = d[keep]
    chans = {k: v[keep] for k, v in chans.items()}
    dropped = int(n_in - len(d))

    reordered = bool(len(d) > 1 and np.any(np.diff(d) < 0))
    order = np.argsort(d, kind="stable")
    d = d[order]
    chans = {k: v[order] for k, v in chans.items()}

    unique_d, first_idx = np.unique(d, return_index=True)
    duplicates = int(len(d) - len(unique_d))
    chans = {k: v[first_idx] for k, v in chans.items()}

    spacing = np.diff(unique_d)
    return CleanTrace(
        distance=unique_d,
        channels=chans,
        diagnostics={
            "samplesIn": n_in,
            "samplesUsed": int(len(unique_d)),
            "droppedInvalidDistance": dropped,
            "duplicateDistances": duplicates,
            "reordered": reordered,
            "startDistance": float(unique_d[0]) if len(unique_d) else None,
            "endDistance": float(unique_d[-1]) if len(unique_d) else None,
            "medianSpacing": float(np.median(spacing)) if len(spacing) else None,
        },
    )


def resample(d_src, v_src, grid, kind=CONTINUOUS, max_gap=None):
    """
    Resample one channel onto ``grid``. Returns a float array with NaN where
    the value is unknown (outside the measured range, or inside a gap).
    """
    grid = np.asarray(grid, dtype=float)
    out = np.full(grid.shape, np.nan)
    valid = np.isfinite(v_src) & np.isfinite(d_src)
    d, v = d_src[valid], v_src[valid]
    if len(d) == 0:
        return out
    if len(d) == 1:
        out[np.isclose(grid, d[0])] = v[0]
        return out

    inside = (grid >= d[0]) & (grid <= d[-1])
    # Index of the sample at or before each grid point, and the one after.
    right = np.searchsorted(d, grid, side="right")
    left = np.clip(right - 1, 0, len(d) - 1)
    right = np.clip(right, 0, len(d) - 1)

    if kind == STEP:
        values = v[left]
    else:
        values = np.interp(grid, d, v)

    ok = inside.copy()
    if max_gap is not None:
        gap = d[right] - d[left]
        exact = np.isclose(d[left], grid)
        ok &= (gap <= max_gap) | exact
    out[ok] = values[ok]
    return out


def default_max_gap(trace, step):
    """Largest distance we are willing to bridge: 4x typical spacing, at least 2 grid steps."""
    spacing = trace.diagnostics.get("medianSpacing") or step
    return float(max(4.0 * spacing, 2.0 * step))


def _to_list(arr, decimals):
    out = []
    for v in arr.tolist():
        if v is None or not np.isfinite(v):
            out.append(None)
        elif decimals == 0:
            out.append(int(round(v)))
        else:
            out.append(round(float(v), decimals))
    return out


def align_traces(traces, step=10.0, max_gap=None):
    """
    Align several drivers' traces on one distance grid.

    ``traces``: {code: {"distance": [...], "<channel>": [...], ...}}
    Returns {"distance": [...], "drivers": {code: {channel: [...]}},
             "diagnostics": {code: {...}}, "step": step}
    """
    if step <= 0:
        raise ValueError("step must be positive")
    cleaned = {}
    for code, raw in traces.items():
        channels = {k: v for k, v in raw.items() if k != "distance" and k in CHANNEL_KINDS}
        cleaned[code] = clean_trace(raw["distance"], channels)

    ends = [t.distance[-1] for t in cleaned.values() if len(t.distance)]
    if not ends:
        return {"distance": [], "drivers": {c: {} for c in traces}, "diagnostics": {}, "step": step}
    grid = np.arange(0.0, max(ends) + step / 2.0, step)

    drivers, diagnostics = {}, {}
    for code, trace in cleaned.items():
        gap = default_max_gap(trace, step) if max_gap is None else max_gap
        drivers[code] = {
            name: _to_list(resample(trace.distance, values, grid, CHANNEL_KINDS[name], gap),
                           DECIMALS.get(name, 3))
            for name, values in trace.channels.items()
        }
        diagnostics[code] = {**trace.diagnostics, "maxGapBridged": gap}

    return {
        "distance": _to_list(grid, 1),
        "drivers": drivers,
        "diagnostics": diagnostics,
        "step": step,
    }


def time_delta(aligned, reference, other):
    """
    Seconds ``other`` is behind ``reference`` at each grid distance
    (positive = slower). None where either driver's time is unknown.
    """
    ref = aligned["drivers"].get(reference, {}).get("time")
    oth = aligned["drivers"].get(other, {}).get("time")
    if ref is None or oth is None:
        return []
    return [None if a is None or b is None else round(b - a, 3) for a, b in zip(ref, oth)]
