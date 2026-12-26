import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.forecasting.benchmark import (
    NaivePersistenceModel,
    evaluate_models,
    generate_splits,
    load_bdi_series,
)
from backend.forecasting.metrics import (
    interval_coverage,
    interval_mean_width,
    mae,
    mape,
    mase,
    rmse,
)


def _synthetic_df(periods=1700):
    return pd.DataFrame(
        {
            "ds": pd.bdate_range("2020-01-01", periods=periods),
            "y": np.linspace(1000.0, 2500.0, periods),
        }
    )


def test_metrics_exact_math():
    y_true = np.array([1.0, 2.0, 4.0])
    y_pred = np.array([2.0, 0.0, 8.0])
    y_train = np.array([1.0, 2.0, 4.0, 7.0])

    assert mae(y_true, y_pred) == pytest.approx(7.0 / 3.0)
    assert rmse(y_true, y_pred) == pytest.approx(np.sqrt(7.0))
    assert mape(y_true, y_pred) == pytest.approx(100.0)
    assert mase(y_true, y_pred, y_train) == pytest.approx(7.0 / 6.0)

    y_lower = np.array([0.0, 3.0, 0.0])
    y_upper = np.array([2.0, 3.0, 5.0])
    assert interval_coverage(y_true, y_lower, y_upper) == pytest.approx(2.0 / 3.0)
    assert interval_mean_width(y_lower, y_upper) == pytest.approx(7.0 / 3.0)


def test_mape_excludes_zero_actuals_and_handles_all_zero_actuals():
    assert mape([0.0, 2.0, 0.0, 4.0], [1.0, 1.0, 3.0, 8.0]) == pytest.approx(75.0)
    assert np.isnan(mape([0.0, 0.0], [1.0, 2.0]))


def test_mase_rejects_an_undefined_training_scale():
    with pytest.raises(ValueError, match="non-zero"):
        mase([1.0], [1.0], [2.0, 2.0, 2.0])


def test_interval_mean_width_rejects_inverted_bounds():
    with pytest.raises(ValueError, match="cannot exceed"):
        interval_mean_width([2.0], [1.0])


def test_interval_coverage_rejects_inverted_bounds():
    with pytest.raises(ValueError, match="cannot exceed"):
        interval_coverage([1.0], [2.0], [1.0])


def test_bdi_loader_keeps_only_positive_weekday_observations(tmp_path):
    path = tmp_path / "bdi.csv"
    pd.DataFrame(
        {
            "date": [
                "2024-01-06",
                "2024-01-02",
                "2024-01-03",
                "2024-01-04",
                "2024-01-05",
            ],
            "bdi": [130.0, 100.0, 0.0, -5.0, 120.0],
        }
    ).to_csv(path, index=False)

    loaded = load_bdi_series(path)

    assert loaded.columns.tolist() == ["ds", "y"]
    assert loaded["ds"].tolist() == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-05")]
    assert loaded["y"].tolist() == [100.0, 120.0]
    assert loaded["ds"].is_monotonic_increasing
    assert (loaded["ds"].dt.dayofweek < 5).all()


def test_load_bdi_series_default_is_sorted_weekday_only():
    series = load_bdi_series()

    assert series.columns.tolist() == ["ds", "y"]
    assert not series.empty
    assert series["ds"].is_monotonic_increasing
    assert series["ds"].is_unique
    assert (series["ds"].dt.dayofweek < 5).all()
    assert (series["y"] > 0).all()


def test_shared_splits_use_latest_eight_origins_and_max_horizon_anchor():
    df = _synthetic_df(periods=1500)
    horizons = (5, 20, 60)

    splits = generate_splits(df, horizons=horizons, n_splits=8, step_days=60)

    assert len(splits) == 24
    cutoffs = list(dict.fromkeys(split["cutoff"] for split in splits))
    expected_origins = [1019 + 60 * index for index in range(8)]
    assert df["ds"].iloc[expected_origins].tolist() == cutoffs
    assert splits[-1]["test"]["ds"].iloc[-1] == df["ds"].iloc[-1]
    for horizon in horizons:
        horizon_splits = [split for split in splits if split["horizon"] == horizon]
        assert [split["origin"] for split in horizon_splits] == expected_origins
        assert [split["cutoff"] for split in horizon_splits] == cutoffs
        for split in horizon_splits:
            assert len(split["test"]) == horizon
            assert len(split["train"]) == split["origin"] + 1
            assert len(split["train"]) >= 750
            assert split["train"]["ds"].max() < split["test"]["ds"].min()
            expected_test = df["ds"].iloc[
                split["origin"] + 1 : split["origin"] + 1 + horizon
            ].reset_index(drop=True)
            assert split["test"]["ds"].equals(expected_test)


def test_shared_h45_origin_windows_do_not_overlap():
    df = _synthetic_df(periods=1500)
    splits = generate_splits(
        df, horizons=(5, 20, 45), n_splits=8, step_days=60
    )
    h45_splits = [split for split in splits if split["horizon"] == 45]

    assert len(h45_splits) == 8
    assert all(len(split["test"]) == 45 for split in h45_splits)
    for earlier, later in zip(h45_splits, h45_splits[1:]):
        assert earlier["train"]["ds"].max() < earlier["test"]["ds"].min()
        assert earlier["test"]["ds"].max() < later["test"]["ds"].min()


def test_shared_splits_default_horizons_and_min_train_rows():
    df = _synthetic_df(periods=1500)
    splits = generate_splits(df)

    assert sorted({split["horizon"] for split in splits}) == [5, 20, 45]
    assert len(splits) == 24
    assert all(len(split["train"]) >= 750 for split in splits)

    with pytest.raises(ValueError, match="Not enough observations"):
        generate_splits(
            _synthetic_df(periods=1200),
            horizons=(45,),
            n_splits=8,
            step=60,
            min_train_rows=750,
        )


def test_naive_persistence_point_and_interval_math():
    train_df = pd.DataFrame(
        {
            "ds": pd.bdate_range("2024-01-01", periods=4),
            "y": [10.0, 12.0, 11.0, 14.0],
        }
    )
    prediction = NaivePersistenceModel().fit(train_df).predict(3)

    assert prediction["yhat"].tolist() == [14.0, 14.0, 14.0]
    sigma_1step = np.std(np.diff(train_df["y"]), ddof=1)

    for step, row in prediction.iterrows():
        expected_width = NormalDist().inv_cdf(0.90) * sigma_1step * np.sqrt(step + 1)
        assert row["yhat_lower"] == pytest.approx(14.0 - expected_width)
        assert row["yhat_upper"] == pytest.approx(14.0 + expected_width)
        assert row["yhat_lower"] <= row["yhat"] <= row["yhat_upper"]


def test_post_cutoff_target_mutation_cannot_change_predictions():
    df = _synthetic_df(periods=871)
    horizon = 20
    splits = generate_splits(df, horizons=(horizon,), n_splits=1, step=60)
    assert len(splits) == 1
    assert splits[0]["origin"] == 850
    cutoff = splits[0]["cutoff"]
    recorded = []

    class SpyModel(NaivePersistenceModel):
        def predict(self, requested_horizon):
            prediction = super().predict(requested_horizon)
            recorded.append(prediction.copy(deep=True))
            return prediction

    baseline = evaluate_models(df, SpyModel, horizons=(horizon,), n_splits=1)
    mutated = df.copy(deep=True)
    mutated.loc[mutated["ds"] > cutoff, "y"] = -999999.0
    changed = evaluate_models(mutated, SpyModel, horizons=(horizon,), n_splits=1)

    assert len(recorded) == 2
    baseline_prediction, mutated_prediction = recorded
    for column in ("yhat", "yhat_lower", "yhat_upper"):
        assert (
            mutated_prediction[column].to_numpy(dtype=float).tobytes()
            == baseline_prediction[column].to_numpy(dtype=float).tobytes()
        )
    assert (
        changed["aggregated"]["mae"].iloc[0]
        > baseline["aggregated"]["mae"].iloc[0]
    )


def test_predict_uses_only_strictly_increasing_weekdays():
    train_df = _synthetic_df(periods=800).iloc[:790]
    prediction = NaivePersistenceModel().fit(train_df).predict(45)

    assert prediction.columns.tolist() == ["ds", "yhat", "yhat_lower", "yhat_upper"]
    assert len(prediction) == 45
    assert prediction["ds"].is_monotonic_increasing
    assert prediction["ds"].is_unique
    assert (prediction["ds"].dt.dayofweek < 5).all()
    assert prediction["ds"].min() > train_df["ds"].max()


def test_evaluation_handles_weekday_gaps_in_test_dates():
    df = _synthetic_df(periods=1300)
    df = df.drop(index=[1250]).reset_index(drop=True)

    result = evaluate_models(
        df,
        NaivePersistenceModel,
        horizons=(5, 20, 45),
        n_splits=8,
    )

    assert len(result["per_split"]) == 24
    assert result["aggregated"]["n_splits"].tolist() == [8, 8, 8]


def test_evaluation_fits_and_predicts_once_per_origin_and_aggregates():
    created_models = []

    class TrackingNaivePersistenceModel(NaivePersistenceModel):
        def __init__(self):
            super().__init__()
            self.fit_calls = 0
            self.predict_horizons = []

        def fit(self, train_df):
            self.fit_calls += 1
            return super().fit(train_df)

        def predict(self, horizon):
            self.predict_horizons.append(horizon)
            return super().predict(horizon)

    def model_factory():
        model = TrackingNaivePersistenceModel()
        created_models.append(model)
        return model

    result = evaluate_models(
        _synthetic_df(),
        model_factory,
        horizons=(5, 20),
        n_splits=2,
    )
    per_split = result["per_split"]
    aggregated = result["aggregated"]

    assert len(created_models) == 2
    assert len(per_split) == 4
    assert [model.fit_calls for model in created_models] == [1, 1]
    assert [model.predict_horizons for model in created_models] == [[20], [20]]
    assert aggregated["horizon"].tolist() == [5, 20]
    assert aggregated["n_splits"].tolist() == [2, 2]
    for horizon in (5, 20):
        split_rows = per_split.loc[per_split["horizon"] == horizon]
        aggregate_row = aggregated.loc[aggregated["horizon"] == horizon].iloc[0]
        for metric in (
            "mae",
            "rmse",
            "mape",
            "mase",
            "interval_coverage",
            "interval_mean_width",
        ):
            assert aggregate_row[metric] == pytest.approx(split_rows[metric].mean())


def test_evaluation_fits_on_copies_and_does_not_mutate_inputs():
    df = _synthetic_df()
    original = df.copy(deep=True)
    baseline = evaluate_models(
        df,
        NaivePersistenceModel,
        horizons=(5, 20),
        n_splits=2,
    )

    class MutatingModel(NaivePersistenceModel):
        def fit(self, train_df):
            super().fit(train_df)
            train_df.loc[:, "y"] = -999999.0
            train_df.loc[:, "ds"] = pd.Timestamp("1999-01-01")
            return self

    mutated = evaluate_models(
        df,
        MutatingModel,
        horizons=(5, 20),
        n_splits=2,
    )

    pd.testing.assert_frame_equal(df, original)
    pd.testing.assert_frame_equal(mutated["per_split"], baseline["per_split"])
    pd.testing.assert_frame_equal(mutated["aggregated"], baseline["aggregated"])


def test_evaluation_has_zero_leakage_between_train_and_test_windows():
    df = _synthetic_df()
    instances = []

    class SpyModel(NaivePersistenceModel):
        def __init__(self):
            super().__init__()
            self.seen = []

        def fit(self, train_df):
            self.seen.append(
                (
                    len(train_df),
                    train_df["ds"].min(),
                    train_df["ds"].max(),
                    train_df["y"].iloc[-1],
                )
            )
            return super().fit(train_df)

    def model_factory():
        model = SpyModel()
        instances.append(model)
        return model

    result = evaluate_models(
        df,
        model_factory,
        horizons=(5, 20, 45),
        n_splits=3,
        step=60,
    )
    expected_splits = generate_splits(
        df,
        horizons=(5, 20, 45),
        n_splits=3,
        step=60,
    )
    expected_by_origin = {}
    for split in expected_splits:
        expected_by_origin.setdefault(split["origin"], []).append(split)

    assert len(instances) == 3
    assert [len(instance.seen) for instance in instances] == [1, 1, 1]
    assert len(result["per_split"]) == 9
    for model, (origin, origin_splits) in zip(
        instances, expected_by_origin.items()
    ):
        train_rows, train_start, train_end, last_y = model.seen[0]
        assert train_rows == origin + 1
        assert train_start == df["ds"].iloc[0]
        assert train_end == df["ds"].iloc[origin]
        assert last_y == df["y"].iloc[origin]
        for split in origin_splits:
            assert split["train"]["ds"].max() == train_end
            assert split["test"]["ds"].iloc[0] == df["ds"].iloc[origin + 1]
            assert split["train"]["ds"].max() < split["test"]["ds"].min()


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("short", "row count"),
        ("long", "row count"),
        ("non_finite", "finite"),
        ("negative", "non-negative"),
        ("backdated", "cutoff"),
        ("weekend", "weekend"),
        ("inverted_interval", "lower bounds"),
        ("lower_above_yhat", "yhat_lower <= yhat <= yhat_upper"),
        ("yhat_above_upper", "yhat_lower <= yhat <= yhat_upper"),
    ],
)
def test_evaluation_rejects_invalid_point_predictions(mutation, message):
    class InvalidPredictionModel(NaivePersistenceModel):
        def predict(self, horizon):
            prediction = super().predict(horizon)
            if mutation == "short":
                prediction = prediction.iloc[:-1].reset_index(drop=True)
            elif mutation == "long":
                prediction = pd.concat(
                    [prediction, prediction.iloc[[-1]]], ignore_index=True
                )
            elif mutation == "non_finite":
                prediction.loc[0, "yhat"] = np.nan
            elif mutation == "negative":
                prediction.loc[0, "yhat"] = -1.0
            elif mutation == "backdated":
                prediction["ds"] = prediction["ds"] - pd.Timedelta(days=35)
            elif mutation == "weekend":
                prediction.loc[0, "ds"] = pd.Timestamp("2024-01-06")
            elif mutation == "inverted_interval":
                prediction.loc[0, "yhat_lower"] = (
                    prediction.loc[0, "yhat_upper"] + 1.0
                )
            elif mutation == "lower_above_yhat":
                prediction.loc[0, "yhat_lower"] = prediction.loc[0, "yhat"] + 1.0
                prediction.loc[0, "yhat_upper"] = (
                    prediction.loc[0, "yhat_upper"] + 2.0
                )
            elif mutation == "yhat_above_upper":
                prediction.loc[0, "yhat"] = prediction.loc[0, "yhat_upper"] + 1.0
            return prediction

    with pytest.raises(ValueError, match=message):
        evaluate_models(
            _synthetic_df(periods=800),
            InvalidPredictionModel,
            horizons=(5, 20),
            n_splits=1,
        )
