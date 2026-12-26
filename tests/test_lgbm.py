import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.forecasting.benchmark import evaluate_models
from backend.forecasting.features import (
    compute_origin_features,
    build_supervised_horizon_dataset,
)
from backend.forecasting.lgbm_model import LightGBMQuantileAdapter

PREDICTION_COLUMNS = ["ds", "yhat", "yhat_lower", "yhat_upper"]


def _synthetic_df(periods=160):
    rng = np.random.default_rng(7)
    steps = np.arange(periods, dtype=float)
    y = (
        1200.0
        + 0.8 * steps
        + 18.0 * np.sin(2.0 * np.pi * steps / 60.0)
        + rng.normal(0.0, 4.0, periods)
    )
    return pd.DataFrame(
        {
            "ds": pd.bdate_range("2021-01-01", periods=periods),
            "y": y,
        }
    )


@pytest.mark.parametrize("t", [10, 44, 45, 70, 120])
def test_origin_features_are_strictly_causal(t):
    df = _synthetic_df()
    base = compute_origin_features(df)
    mutated = df.copy(deep=True)
    mutated.loc[mutated.index > t, "y"] = (
        mutated.loc[mutated.index > t, "y"] * 1.7 + 300.0
    )
    changed = compute_origin_features(mutated)

    pd.testing.assert_series_equal(base.iloc[t], changed.iloc[t], check_exact=True)


def test_supervised_dataset_is_causal_and_uses_log_return():
    df = _synthetic_df()
    dataset = build_supervised_horizon_dataset(df, max_horizon=45)

    assert not dataset.empty
    assert dataset["origin_index"].min() >= 44
    assert dataset["target_index"].max() == len(df) - 1
    assert (dataset["target_index"] < len(df)).all()
    assert (
        dataset["target_index"]
        == dataset["origin_index"] + dataset["step_h"].astype(int)
    ).all()

    sample = dataset.iloc[:: max(1, len(dataset) // 25)]
    y = df["y"].to_numpy(dtype=float)
    expected = np.log(
        y[sample["target_index"].to_numpy(dtype=int)]
        / y[sample["origin_index"].to_numpy(dtype=int)]
    )
    np.testing.assert_allclose(
        sample["log_return"].to_numpy(dtype=float), expected, rtol=0.0, atol=0.0
    )

    future = pd.DataFrame(
        {
            "ds": pd.bdate_range(df["ds"].iloc[-1] + pd.offsets.BDay(1), periods=10),
            "y": np.linspace(5000.0, 6000.0, 10),
        }
    )
    longer = pd.concat([df, future], ignore_index=True)
    longer_dataset = build_supervised_horizon_dataset(longer, max_horizon=45)
    bounded_longer = longer_dataset.loc[
        longer_dataset["target_index"] < len(df)
    ].reset_index(drop=True)
    pd.testing.assert_frame_equal(bounded_longer, dataset)


def test_lightgbm_adapter_fit_predict_contract():
    train_df = _synthetic_df()
    original = train_df.copy(deep=True)
    model = LightGBMQuantileAdapter(n_estimators=20)

    fitted = model.fit(train_df)
    assert fitted is model
    pd.testing.assert_frame_equal(train_df, original)

    prediction = model.predict(12)

    assert prediction.columns.tolist() == PREDICTION_COLUMNS
    assert len(prediction) == 12
    dates = pd.to_datetime(prediction["ds"])
    assert dates.is_monotonic_increasing
    assert dates.is_unique
    assert (dates.dt.dayofweek < 5).all()
    assert dates.iloc[0] > original["ds"].iloc[-1]

    yhat = prediction["yhat"].to_numpy(dtype=float)
    lower = prediction["yhat_lower"].to_numpy(dtype=float)
    upper = prediction["yhat_upper"].to_numpy(dtype=float)
    assert np.all(np.isfinite(yhat))
    assert np.all(np.isfinite(lower))
    assert np.all(np.isfinite(upper))
    assert np.all(yhat >= 0.0)
    assert np.all(lower <= yhat)
    assert np.all(yhat <= upper)


def test_lightgbm_adapter_rejects_horizon_above_max_horizon():
    model = LightGBMQuantileAdapter(n_estimators=20)
    model.fit(_synthetic_df())

    with pytest.raises(ValueError, match="max_horizon"):
        model.predict(46)


def test_lightgbm_adapter_integrates_with_evaluate_models():
    df = _synthetic_df(periods=200)

    result = evaluate_models(
        df,
        lambda: LightGBMQuantileAdapter(n_estimators=20),
        horizons=(5, 10),
        n_splits=1,
        step=60,
        min_train_rows=100,
    )

    assert len(result["per_split"]) == 2
    assert result["aggregated"]["horizon"].tolist() == [5, 10]
    assert result["aggregated"]["n_splits"].tolist() == [1, 1]
    for metric in ("mae", "rmse", "mase", "interval_mean_width"):
        values = result["aggregated"][metric].to_numpy(dtype=float)
        assert np.all(np.isfinite(values))


def test_lightgbm_predictions_are_bitwise_identical_after_cutoff_mutation():
    df = _synthetic_df(periods=200)
    recorded = []

    class RecordingLightGBM(LightGBMQuantileAdapter):
        def __init__(self):
            super().__init__(n_estimators=20)

        def predict(self, horizon):
            prediction = super().predict(horizon)
            recorded.append(prediction.copy(deep=True))
            return prediction

    baseline = evaluate_models(
        df,
        RecordingLightGBM,
        horizons=(5,),
        n_splits=1,
        step=60,
        min_train_rows=100,
    )
    cutoff = baseline["per_split"]["train_end"].iloc[0]

    mutated = df.copy(deep=True)
    mutated.loc[mutated["ds"] > cutoff, "y"] = -999999.0
    changed = evaluate_models(
        mutated,
        RecordingLightGBM,
        horizons=(5,),
        n_splits=1,
        step=60,
        min_train_rows=100,
    )

    assert len(recorded) == 2
    baseline_prediction, mutated_prediction = recorded
    pd.testing.assert_frame_equal(
        baseline_prediction, mutated_prediction, check_exact=True
    )
    for column in ("yhat", "yhat_lower", "yhat_upper"):
        assert (
            mutated_prediction[column].to_numpy(dtype=float).tobytes()
            == baseline_prediction[column].to_numpy(dtype=float).tobytes()
        )
    assert (
        changed["aggregated"]["mae"].iloc[0]
        > baseline["aggregated"]["mae"].iloc[0]
    )
