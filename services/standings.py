"""
Championship ranking with the official tie-break.

Points ties are broken by countback on Grand Prix finishing positions: most
wins, then most second places, and so on. Sprint results add points but do
not count for countback. Checked against the official final standings in
F1DB for every season from 2010 to 2026 (see docs/LIVE_DATA_VALIDATION.md).
"""

import math

import pandas as pd

MAX_COUNTBACK_POSITION = 40


def classified_position(row):
    """
    Return the classified finishing position of a result row as an int, or
    None if the car was not classified (retired, disqualified, excluded...).

    FastF1's ``ClassifiedPosition`` is "1".."20" for classified cars and a
    letter (R, D, E, W, F, N) otherwise. Older data without that column falls
    back to ``Position``.
    """
    value = row.get("ClassifiedPosition") if hasattr(row, "get") else None
    if value is None or (isinstance(value, float) and math.isnan(value)):
        value = row.get("Position") if hasattr(row, "get") else None
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number) or number < 1:
        return None
    return int(number)


def countback_key(finishes):
    """Sort key fragment: negative count of P1, P2, ... (lower sorts first)."""
    counts = [0] * MAX_COUNTBACK_POSITION
    for pos in finishes or ():
        if pos is not None and 1 <= pos <= MAX_COUNTBACK_POSITION:
            counts[pos - 1] += 1
    return tuple(-c for c in counts)


def rank(totals, finishes):
    """
    Order championship entries.

    ``totals``   {entry: points}
    ``finishes`` {entry: [classified Grand Prix positions]}
    Returns [(entry, points)] best first: points, then countback, then name
    (name only separates entries that are identical on both).
    """
    return sorted(
        totals.items(),
        key=lambda item: (-round(float(item[1]), 6),) + countback_key(finishes.get(item[0])) + (str(item[0]),),
    )
