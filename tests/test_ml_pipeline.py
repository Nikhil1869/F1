"""ML pipeline: no leakage, chronological evaluation, artifacts, inference-only API."""

import json
import os

import numpy as np
import pandas as pd
import pytest

from ml import predict as ml_predict
from ml import registry
from ml.features import FEATURES, build_features, chronological_split
from ml.metrics import calibration_table, evaluate, top3_hit_rate
from ml.train import save_artifact, train
from tests.ml_fixtures import synthetic_results


def test_features_ignore_future_results():
    data = synthetic_results(seasons=(2020, 2021), races=6)
    base = build_features(data)
    changed = data.copy()
    future = changed["year"] == 2021
    changed.loc[future, "position"] = 20 - changed.loc[future, "position"]  # scramble the future
    after = build_features(changed)
    past_base = base[base["year"] == 2020][FEATURES].reset_index(drop=True)
    past_after = after[after["year"] == 2020][FEATURES].reset_index(drop=True)
    pd.testing.assert_frame_equal(past_base, past_after)
    # A race's own result never affects its own features
    first_2021 = (after["year"] == 2021) & (after["round"] == 1)
    pd.testing.assert_frame_equal(base.loc[first_2021, FEATURES], after.loc[first_2021, FEATURES])


def test_team_form_excludes_teammate_in_same_race():
    rows = []
    for rnd, (a, b) in enumerate([(1, 2), (19, 20)], start=1):
        for drv, pos in (("AAA", a), ("BBB", b)):
            rows.append({"year": 2020, "round": rnd, "date": f"2020-0{rnd}-01", "event": "X", "driver": drv,
                         "team": "T", "grid": pos, "position": pos, "points": 0})
    f = build_features(pd.DataFrame(rows))
    assert f.loc[f["round"] == 1, "team_form_5"].tolist() == [12.0, 12.0]   # no history yet
    assert f.loc[f["round"] == 2, "team_form_5"].tolist() == [1.5, 1.5]     # only round 1


def test_pit_lane_start_is_flagged_not_pole():
    rows = [{"year": 2020, "round": 1, "date": "2020-03-01", "event": "X", "driver": "AAA", "team": "T",
             "grid": 0, "position": 5, "points": 10}]
    f = build_features(pd.DataFrame(rows))
    assert f["grid"].iloc[0] == 21 and f["pit_lane_start"].iloc[0] == 1


def test_chronological_split_is_strict():
    f = build_features(synthetic_results())
    train_df, val_df, test_df = chronological_split(f, [2023])
    assert set(train_df["year"]) == {2020, 2021} and set(val_df["year"]) == {2022}
    assert train_df["date"].max() < val_df["date"].min() < test_df["date"].min()
    with pytest.raises(ValueError):
        chronological_split(f, [2020])


def test_metrics_on_known_inputs():
    y = np.array([1, 1, 1, 0, 0, 0])
    p = np.array([0.9, 0.8, 0.1, 0.7, 0.2, 0.1])
    races = np.array(["r1"] * 6)
    assert top3_hit_rate(y, p, races) == pytest.approx(2 / 3, abs=1e-4)
    table, ece = calibration_table(np.array([0, 1]), np.array([0.05, 0.95]))
    assert len(table) == 2 and ece == pytest.approx(0.05)
    m = evaluate(y, p, races)
    for key in ("accuracy", "precision", "recall", "f1", "macroF1", "logLoss", "brier", "rocAuc",
                "top3HitRate", "expectedCalibrationError", "calibration"):
        assert key in m


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    data = synthetic_results()
    model, meta = train(data, [2023])
    directory = tmp_path_factory.mktemp("artifacts")
    version = save_artifact(model, meta, str(directory))
    data_dir = tmp_path_factory.mktemp("history")
    for year, part in data.groupby("year"):
        part.to_csv(data_dir / f"results_{year}.csv", index=False)
    return {"model": model, "meta": meta, "dir": str(directory), "version": version, "data_dir": str(data_dir)}


def test_training_reports_baselines_and_beats_constant(trained):
    meta = trained["meta"]
    assert set(meta["metrics"]) == {"grid_baseline", "logistic_regression", "gradient_boosting", "constant_rate"}
    chosen = meta["metrics"][meta["chosenModel"]]["test"]
    assert chosen["logLoss"] < meta["metrics"]["constant_rate"]["test"]["logLoss"]
    assert meta["data"]["trainSeasons"] == [2020, 2021] and meta["data"]["validationSeason"] == 2022
    assert meta["data"]["testSeasons"] == [2023]
    assert [f["name"] for f in meta["features"]] == FEATURES
    assert meta["calibration"]["evaluated"] is True
    assert "scikit-learn" in meta["dependencies"]


def test_artifact_round_trip_and_schema_guard(trained, monkeypatch, tmp_path):
    monkeypatch.setenv("F1LAB_MODEL_DIR", trained["dir"])
    registry.clear_cache()
    model, meta = registry.load_model()
    assert meta["modelVersion"] == trained["version"]

    import joblib
    bad = tmp_path / "bad"
    bad.mkdir()
    joblib.dump({"model": model, "features": ["grid"], "schemaVersion": 1}, bad / "v.joblib")
    (bad / "v.json").write_text(json.dumps(meta))
    (bad / "LATEST").write_text("v")
    monkeypatch.setenv("F1LAB_MODEL_DIR", str(bad))
    registry.clear_cache()
    with pytest.raises(registry.ModelUnavailable):
        registry.load_model()


def test_model_endpoints_unavailable_without_artifact(client, monkeypatch, tmp_path):
    monkeypatch.setenv("F1LAB_MODEL_DIR", str(tmp_path))
    registry.clear_cache()
    resp = client.get("/api/ml/model")
    assert resp.status_code == 503
    assert resp.get_json()["modelAvailable"] is False
    assert client.get("/api/fantasy/drivers").status_code == 503


@pytest.fixture
def with_model(trained, monkeypatch):
    monkeypatch.setenv("F1LAB_MODEL_DIR", trained["dir"])
    monkeypatch.setattr(ml_predict, "DATA_DIR", trained["data_dir"])
    ml_predict._history_cache.update(key=None, frame=None)
    registry.clear_cache()
    return trained


def test_model_card(client, with_model):
    body = client.get("/api/ml/model").get_json()
    assert body["summary"]["modelVersion"] == with_model["version"]
    assert body["summary"]["calibrationEvaluated"] is True


def test_predict_uses_artifact_and_never_trains(client, with_model, fake_f1, monkeypatch):
    import ml.train as ml_train
    monkeypatch.setattr(ml_train, "train", lambda *a, **k: pytest.fail("API must not train"))
    resp = client.get("/api/ml/predict?year=2024&round=1")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    probs = [p["probability"] for p in body["predictions"]]
    assert probs == sorted(probs, reverse=True) and all(0 < p < 1 for p in probs)
    assert body["raceStatus"] == "completed" and body["gridSource"] == "race grid"
    assert body["predictions"][0]["actualPosition"] is not None
    assert body["provenance"]["status"] == "ESTIMATED"
    assert body["modelVersion"] == with_model["version"]
    assert set(body["predictions"][0]["features"]) == set(FEATURES)


def test_predict_unknown_round_is_404(client, with_model, fake_f1):
    assert client.get("/api/ml/predict?year=2024&round=9").status_code == 404


def test_fantasy_uses_model_and_validates_picks(client, with_model):
    drivers = client.get("/api/fantasy/drivers").get_json()["drivers"]
    codes = [d["driver"] for d in drivers]
    assert len(codes) == 20 and all("assumedGrid" in d for d in drivers)
    assert client.post("/api/fantasy/simulate", json={"drivers": codes[:2]}).status_code == 400
    assert client.post("/api/fantasy/simulate", json={"drivers": [codes[0]] * 5}).status_code == 400
    assert client.post("/api/fantasy/simulate", json={"drivers": codes[:4] + ["ZZZ"]}).status_code == 400
    first = client.post("/api/fantasy/simulate", json={"drivers": codes[:5]}).get_json()
    second = client.post("/api/fantasy/simulate", json={"drivers": codes[:5]}).get_json()
    assert first["userScore"] == second["userScore"]          # deterministic
    assert first["isSimulation"] is True and first["provenance"]["status"] == "SIMULATED"
    assert first["bestScore"] == 25 + 18 + 15 + 12 + 10


def test_mixed_iso_dates_are_parsed_not_dropped():
    import pandas as pd

    from ml.features import build_features

    rows = []
    for i, date in enumerate(["2023-03-05T15:00:00Z", "2024-03-02T15:00Z", "2024-03-09 17:00:00+00:00"]):
        for pos, drv in enumerate(["AAA", "BBB", "CCC", "DDD"], start=1):
            rows.append({"year": int(date[:4]), "round": i + 1, "date": date, "event": "Test Grand Prix",
                         "driver": drv, "team": "Team", "grid": pos, "position": pos, "points": 0.0})
    assert len(build_features(pd.DataFrame(rows))) == 12


def test_unreadable_date_stops_training():
    import pandas as pd
    import pytest

    from ml.features import build_features

    df = pd.DataFrame([{"year": 2024, "round": 1, "date": "not a date", "event": "X", "driver": "AAA",
                        "team": "T", "grid": 1, "position": 1, "points": 25.0}])
    with pytest.raises(ValueError, match="unreadable date"):
        build_features(df)


def test_team_and_event_names_from_different_sources_share_keys():
    from ml.features import canonical_event, canonical_team

    assert canonical_team("Red Bull Racing") == canonical_team("Red Bull") == "red bull"
    assert canonical_team("AlphaTauri") == canonical_team("RB") == canonical_team("Racing Bulls")
    assert canonical_team("Haas F1 Team") == "haas"
    assert canonical_event("Mexico City Grand Prix") == canonical_event("Mexican Grand Prix")
    assert canonical_event("São Paulo Grand Prix") == canonical_event("Brazilian Grand Prix")


def test_cli_trained_artifact_loads_in_the_api(tmp_path, monkeypatch):
    """Regression: artifacts pickled by `python -m ml.train` referenced __main__ and could not be loaded."""
    import os
    import subprocess
    import sys

    from ml import registry
    from tests.ml_fixtures import synthetic_results

    data = tmp_path / "data"
    data.mkdir()
    df = synthetic_results()
    for year, part in df.groupby("year"):
        part.to_csv(data / f"results_{year}.csv", index=False)
    out = tmp_path / "artifacts"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    test_season = str(int(df["year"].max()))
    subprocess.run([sys.executable, "-m", "ml.train", "--data", str(data), "--test-seasons", test_season,
                    "--out", str(out)], cwd=root, check=True, capture_output=True)
    monkeypatch.setenv("F1LAB_MODEL_DIR", str(out))
    monkeypatch.delenv("F1LAB_MODEL_VERSION", raising=False)
    registry.clear_cache()
    model, meta = registry.load_model()
    assert type(model).__module__ == "ml.models"
    assert meta["artifactSha256"]
    registry.clear_cache()
