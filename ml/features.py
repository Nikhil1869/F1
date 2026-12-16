"""
Pre-race features for podium prediction.

Every feature for a race uses only information available *before that race
starts* (after qualifying):

* ``grid``            — starting slot (known after qualifying; pit-lane = 21)
* ``pit_lane_start``  — 1 if starting from the pit lane / unknown slot
* ``driver_form_5``   — driver's mean finishing position over their previous 5 races
* ``driver_points_5`` — driver's mean points over their previous 5 races
* ``driver_podium_10``— share of the driver's previous 10 races finished on the podium
* ``team_form_5``     — team's mean finishing position over its previous 5 races
* ``track_history``   — driver's mean finish at this Grand Prix in earlier seasons
* ``experience``      — number of earlier races for the driver in the dataset
* ``has_history``     — 0 for a driver's first race in the dataset

All rolling statistics are shifted by one race, so a race's own result (and
anything after it) never contributes to its features. Teammates' results in
the same race are excluded too. ``tests/test_ml_pipeline.py`` checks this by
changing future results and asserting earlier features do not move.
"""

import pandas as pd

FEATURES = [
    "grid", "pit_lane_start", "driver_form_5", "driver_points_5", "driver_podium_10",
    "team_form_5", "track_history", "experience", "has_history",
]

FEATURE_DESCRIPTIONS = {
    "grid": "Starting grid slot (pit-lane start or unknown = 21)",
    "pit_lane_start": "1 if starting from the pit lane or slot unknown",
    "driver_form_5": "Mean finish over the driver's previous 5 races (DNF counted as 21)",
    "driver_points_5": "Mean points over the driver's previous 5 races",
    "driver_podium_10": "Podium share over the driver's previous 10 races",
    "team_form_5": "Team's mean finish over its previous 5 races",
    "track_history": "Driver's mean finish at this Grand Prix in earlier seasons",
    "experience": "Number of earlier races for the driver in the dataset",
    "has_history": "0 for the driver's first race in the dataset",
}

REQUIRED_COLUMNS = ["year", "round", "date", "event", "driver", "team", "grid", "position", "points"]
NEUTRAL_FINISH = 12.0
DNF_FINISH = 21.0

# Teams and Grands Prix are named differently by different sources (F1DB:
# "Red Bull", FastF1: "Red Bull Racing") and teams are renamed over time.
# Features group on these canonical keys; display names are left untouched.
_TEAM_LINEAGE = {
    "red bull racing": "red bull", "red bull": "red bull",
    "scuderia ferrari": "ferrari", "ferrari": "ferrari",
    "mercedes": "mercedes", "mercedes amg": "mercedes",
    "mclaren": "mclaren",
    "aston martin": "aston martin", "racing point": "aston martin", "force india": "aston martin",
    "racing point force india": "aston martin",
    "alpine": "alpine", "renault": "alpine", "lotus": "alpine",
    "williams": "williams",
    "haas f1 team": "haas", "haas": "haas",
    "rb": "racing bulls", "racing bulls": "racing bulls", "visa cash app rb": "racing bulls",
    "alphatauri": "racing bulls", "toro rosso": "racing bulls",
    "kick sauber": "sauber", "sauber": "sauber", "alfa romeo": "sauber", "alfa romeo racing": "sauber",
    "audi": "sauber",
    "cadillac": "cadillac",
}
_EVENT_ALIASES = {
    "mexico city": "mexico", "mexican": "mexico",
    "sao paulo": "brazil", "são paulo": "brazil", "brazilian": "brazil",
    "united states": "usa", "american": "usa",
    "british": "great britain", "spanish": "spain", "italian": "italy", "japanese": "japan",
    "chinese": "china", "australian": "australia", "canadian": "canada", "austrian": "austria",
    "belgian": "belgium", "hungarian": "hungary", "dutch": "netherlands", "german": "germany",
    "french": "france", "russian": "russia", "portuguese": "portugal", "turkish": "turkey",
    "bahrain": "bahrain", "saudi arabian": "saudi arabia", "monaco": "monaco", "singapore": "singapore",
    "qatar": "qatar", "las vegas": "las vegas", "miami": "miami", "azerbaijan": "azerbaijan",
    "abu dhabi": "abu dhabi", "emilia romagna": "emilia romagna",
}


def canonical_team(name):
    key = " ".join(str(name).lower().replace("f1 team", "").split())
    return _TEAM_LINEAGE.get(key, key)


def canonical_event(name):
    key = " ".join(str(name).lower().replace("grand prix", "").split())
    return _EVENT_ALIASES.get(key, key)


def _clean(df):
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"dataset is missing columns: {missing}")
    out = df.copy()
    # Parse strictly: a row with an unreadable date must stop training, not
    # disappear (mixed ISO formats once silently dropped whole seasons).
    out["date"] = pd.to_datetime(out["date"], utc=True, errors="coerce", format="ISO8601")
    bad_dates = int(out["date"].isna().sum())
    if bad_dates:
        raise ValueError(f"{bad_dates} row(s) have an unreadable date; fix the dataset before training")
    out["grid"] = pd.to_numeric(out["grid"], errors="coerce")
    out["position"] = pd.to_numeric(out["position"], errors="coerce")
    out["points"] = pd.to_numeric(out["points"], errors="coerce").fillna(0.0)
    out = out.dropna(subset=["date", "driver", "team"])
    out["team_key"] = out["team"].map(canonical_team)
    out["event_key"] = out["event"].map(canonical_event)
    out["race_id"] = out["year"].astype(int).astype(str) + "-" + out["round"].astype(int).astype(str).str.zfill(2)
    out = out.sort_values(["date", "race_id", "driver"]).reset_index(drop=True)
    out["finish"] = out["position"].where(out["position"].between(1, 30), DNF_FINISH)
    out["podium"] = out["position"].between(1, 3).astype(int)
    return out


def _driver_rolling(df, column, window):
    return (df.groupby("driver")[column]
            .transform(lambda s: s.shift(1).rolling(window, min_periods=1).mean()))


def build_features(results):
    """Return the input rows plus FEATURES and the ``podium`` target."""
    df = _clean(results)

    valid_grid = df["grid"].between(1, 30)
    df["pit_lane_start"] = (~valid_grid).astype(int)
    df["grid"] = df["grid"].where(valid_grid, DNF_FINISH)

    df["driver_form_5"] = _driver_rolling(df, "finish", 5)
    df["driver_points_5"] = _driver_rolling(df, "points", 5)
    df["driver_podium_10"] = _driver_rolling(df, "podium", 10)
    df["experience"] = df.groupby("driver").cumcount()
    df["has_history"] = (df["experience"] > 0).astype(int)

    # Team form: aggregate per team-race first (both cars), then shift by
    # race so the current race — including the teammate — is excluded.
    team_race = (df.groupby(["team_key", "race_id"], sort=False)
                 .agg(team_finish=("finish", "mean"), date=("date", "first"))
                 .reset_index().sort_values(["date", "race_id"]))
    team_race["team_form_5"] = (team_race.groupby("team_key")["team_finish"]
                                .transform(lambda s: s.shift(1).rolling(5, min_periods=1).mean()))
    df = df.merge(team_race[["team_key", "race_id", "team_form_5"]], on=["team_key", "race_id"], how="left")

    # Track history: same Grand Prix name, earlier seasons only.
    df = df.sort_values(["date", "race_id", "driver"]).reset_index(drop=True)
    df["track_history"] = (df.groupby(["driver", "event_key"])["finish"]
                           .transform(lambda s: s.shift(1).expanding().mean()))

    for col in ("driver_form_5", "team_form_5", "track_history"):
        df[col] = df[col].fillna(NEUTRAL_FINISH)
    for col in ("driver_points_5", "driver_podium_10"):
        df[col] = df[col].fillna(0.0)
    df[FEATURES] = df[FEATURES].astype(float)
    return df


def feature_matrix(df):
    return df[FEATURES].to_numpy(dtype=float)


def chronological_split(df, test_seasons, validation_season=None):
    """
    Train on seasons before the validation season, validate on it, test on
    ``test_seasons``. Raises if any training row is not strictly earlier
    than every validation/test row.
    """
    test_seasons = sorted(int(s) for s in test_seasons)
    validation_season = validation_season or test_seasons[0] - 1
    train = df[df["year"] < validation_season]
    val = df[df["year"] == validation_season]
    test = df[df["year"].isin(test_seasons)]
    if train.empty or val.empty or test.empty:
        raise ValueError("not enough seasons for a train/validation/test split")
    if train["date"].max() >= val["date"].min() or val["date"].max() >= test["date"].min():
        raise ValueError("chronological split violated: earlier set overlaps a later one")
    return train, val, test
