"""
Tyre wear *estimate* — a transparent heuristic, not a model fitted to data.

The previous file described a "Bayesian state-space model / Unscented
Kalman Filter", but in use it only ever received the compound and the number
of laps, so its output was a fixed function of those two inputs. It is
replaced by that function, stated plainly:

    wear % ≈ laps on the tyre × per-lap rate for the compound × track factor

The per-lap rates are illustrative values chosen so softer compounds wear
faster. They are NOT measured or calibrated against real tyre data, and the
replay labels the value as an estimate. Real wear depends on track, fuel
load, temperature, driving style and set-up, none of which are modelled.
"""

ILLUSTRATIVE_WEAR_PCT_PER_LAP = {
    "SOFT": 3.0,
    "MEDIUM": 2.0,
    "HARD": 1.3,
    "INTERMEDIATE": 2.5,
    "WET": 2.0,
    "UNKNOWN": 2.0,
}

METHOD = "heuristic"  # one of: measured | heuristic | statistical-model


def estimate_tyre_wear_pct(compound, laps_on_tyre, track_factor=1.0):
    """Estimated wear in percent (0-100) for a tyre of this compound and age."""
    if laps_on_tyre is None or laps_on_tyre < 0:
        return None
    rate = ILLUSTRATIVE_WEAR_PCT_PER_LAP.get(str(compound).upper(), ILLUSTRATIVE_WEAR_PCT_PER_LAP["UNKNOWN"])
    return round(min(100.0, max(0.0, laps_on_tyre * rate * track_factor)), 1)
