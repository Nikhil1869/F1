"""Distance alignment of independently sampled telemetry traces."""

import math

import numpy as np
import pytest

from services.telemetry_alignment import (
    STEP,
    align_traces,
    clean_trace,
    resample,
    time_delta,
)


def _lap(n, length=1000.0, speed=lambda d: 200 + d / 100):
    d = np.linspace(0, length, n)
    return {
        "distance": d.tolist(),
        "speed": [speed(x) for x in d],
        "time": (d / 50.0).tolist(),       # 50 m/s constant
        "gear": [3 if x < 500 else 4 for x in d],
        "brake": [1 if 300 <= x < 400 else 0 for x in d],
    }


def test_different_sample_counts_share_one_grid():
    aligned = align_traces({"AAA": _lap(51), "BBB": _lap(137)}, step=10)
    grid = aligned["distance"]
    assert grid[0] == 0 and grid[-1] == 1000
    assert len(aligned["drivers"]["AAA"]["speed"]) == len(grid)
    assert len(aligned["drivers"]["BBB"]["speed"]) == len(grid)
    # Same underlying signal → same value at the same distance, regardless of sampling.
    for a, b in zip(aligned["drivers"]["AAA"]["speed"], aligned["drivers"]["BBB"]["speed"]):
        assert a == pytest.approx(b, abs=0.11)


def test_index_pairing_would_have_been_wrong():
    """At index 25 the two raw traces are ~180 m apart on track."""
    a, b = _lap(51), _lap(137)
    assert abs(a["distance"][25] - b["distance"][25]) > 150


def test_uneven_spacing_interpolates_by_distance():
    d = [0, 5, 6, 7, 200, 400, 401, 1000]
    lap = {"distance": d, "speed": [float(x) for x in d]}  # speed == distance
    aligned = align_traces({"X": lap}, step=100, max_gap=1e9)
    assert aligned["drivers"]["X"]["speed"] == [float(v) for v in range(0, 1001, 100)]


def test_missing_samples_stay_missing_not_zero():
    lap = _lap(101)
    for i in range(40, 60):           # ~200 m of missing speed values
        lap["speed"][i] = float("nan")
    aligned = align_traces({"X": lap}, step=10)
    speed = dict(zip(aligned["distance"], aligned["drivers"]["X"]["speed"]))
    assert speed[500.0] is None      # inside the gap
    assert speed[300.0] is not None  # outside it
    assert 0 not in [v for v in aligned["drivers"]["X"]["speed"] if v is not None and v < 1]


def test_small_gaps_are_bridged_large_ones_are_not():
    d = np.array([0, 10, 20, 30, 40, 200, 210, 220], dtype=float)
    v = d.copy()
    out = resample(d, v, np.array([15, 100, 205]), max_gap=50)
    assert out[0] == 15
    assert math.isnan(out[1])        # 160 m gap not bridged
    assert out[2] == 205


def test_duplicate_distances_keep_first_sample():
    trace = clean_trace([0, 10, 10, 20], {"speed": [100, 110, 999, 120]})
    assert trace.distance.tolist() == [0, 10, 20]
    assert trace.channels["speed"].tolist() == [100, 110, 120]
    assert trace.diagnostics["duplicateDistances"] == 1


def test_non_monotonic_distance_is_sorted_and_reported():
    trace = clean_trace([0, 30, 10, 20], {"speed": [0, 30, 10, 20]})
    assert trace.distance.tolist() == [0, 10, 20, 30]
    assert trace.channels["speed"].tolist() == [0, 10, 20, 30]
    assert trace.diagnostics["reordered"] is True


def test_invalid_distances_are_dropped():
    trace = clean_trace([0, None, float("nan"), "x", 30], {"speed": [1, 2, 3, 4, 5]})
    assert trace.distance.tolist() == [0, 30]
    assert trace.diagnostics["droppedInvalidDistance"] == 3


def test_partial_lap_is_not_extrapolated():
    full, partial = _lap(101), _lap(41, length=400)
    aligned = align_traces({"FULL": full, "PART": partial}, step=50)
    speeds = dict(zip(aligned["distance"], aligned["drivers"]["PART"]["speed"]))
    assert speeds[400.0] is not None
    assert speeds[450.0] is None and speeds[1000.0] is None


def test_step_channels_are_held_not_interpolated():
    lap = {"distance": [0, 100, 200], "gear": [3, 4, 5], "brake": [0, 1, 0]}
    aligned = align_traces({"X": lap}, step=50, max_gap=1e9)
    assert aligned["drivers"]["X"]["gear"] == [3, 3, 4, 4, 5]
    assert aligned["drivers"]["X"]["brake"] == [0, 0, 1, 1, 0]


def test_step_resample_matches_kind_constant():
    out = resample(np.array([0.0, 10.0]), np.array([1.0, 2.0]), np.array([5.0]), kind=STEP)
    assert out.tolist() == [1.0]


def test_time_delta_positive_when_other_is_slower():
    fast = _lap(101)
    slow = dict(_lap(101))
    slow["time"] = [t * 1.01 for t in fast["time"]]
    aligned = align_traces({"FAST": fast, "SLOW": slow}, step=100)
    delta = time_delta(aligned, "FAST", "SLOW")
    assert delta[0] == 0
    assert delta[-1] == pytest.approx(0.2, abs=1e-3)   # 1 % of a 20 s lap
    assert all(x is None or x >= 0 for x in delta)


def test_channel_length_mismatch_is_rejected():
    with pytest.raises(ValueError):
        clean_trace([0, 1, 2], {"speed": [1, 2]})


def test_empty_traces():
    aligned = align_traces({"X": {"distance": [], "speed": []}})
    assert aligned["distance"] == []
