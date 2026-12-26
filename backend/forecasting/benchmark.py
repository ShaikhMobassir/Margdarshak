"""Walk-forward evaluation harness and naive persistence baseline."""

import argparse
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from statistics import NormalDist

import numpy as np
import pandas as pd

from backend.forecasting.metrics import (
    interval_coverage,
    interval_mean_width,
    mae,
    mape,
    mase,
    rmse,
)

PREDICTION_COLUMNS = ["ds", "yhat", "yhat_lower", "yhat_upper"]
METRIC_COLUMNS = [
    "mae",
    "rmse",
    "mape",
    "mase",
    "interval_coverage",
    "interval_mean_width",
]
_Z_0_90 = NormalDist().inv_cdf(0.90)


class Forecaster(ABC):
    """Uniform interface for walk-forward forecasting models."""

    @abstractmethod
    def fit(self, train_df: pd.DataFrame):
        """Fit the model using only training observations and return self."""

    @abstractmethod
    def predict(self, horizon: int) -> pd.DataFrame:
        """Return ds, yhat, yhat_lower, and yhat_upper for future weekdays."""


class NaivePersistenceModel(Forecaster):
    """Forecast the last observation with a random-walk 80% interval."""

    def __init__(self):
        self._last_ds = None
        self._last_y = None
        self._sigma_1step = None

    def fit(self, train_df: pd.DataFrame):
        train = _normalize_df(train_df)
        if len(train) < 3:
            raise ValueError(
                "NaivePersistenceModel requires at least three training rows."
            )
        values = train["y"].to_numpy(dtype=float, copy=True)
        self._last_ds = pd.Timestamp(train["ds"].iloc[-1])
        self._last_y = float(values[-1])
        self._sigma_1step = float(np.std(np.diff(values), ddof=1))
        return self

    def predict(self, horizon: int) -> pd.DataFrame:
        horizon = _positive_int("horizon", horizon)
        if self._last_ds is None:
            raise RuntimeError("Fit the model before calling predict().")

        future_ds = pd.bdate_range(
            start=self._last_ds + pd.offsets.BDay(1),
            periods=horizon,
            freq="B",
        )
        steps = np.arange(1, horizon + 1, dtype=float)
        half_width = _Z_0_90 * self._sigma_1step * np.sqrt(steps)
        return pd.DataFrame(
            {
                "ds": future_ds,
                "yhat": np.full(horizon, self._last_y, dtype=float),
                "yhat_lower": self._last_y - half_width,
                "yhat_upper": self._last_y + half_width,
            }
        )


def _positive_int(name, value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(
        value, (int, np.integer)
    ):
        raise ValueError(f"{name} must be a positive integer.")
    value = int(value)
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _normalize_df(df):
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame.")
    if {"ds", "y"}.issubset(df.columns):
        source_columns = ["ds", "y"]
    elif {"date", "bdi"}.issubset(df.columns):
        source_columns = ["date", "bdi"]
    else:
        raise ValueError("df must contain either ds/y or date/bdi columns.")

    normalized = df.loc[:, source_columns].copy()
    normalized.columns = ["ds", "y"]
    normalized["ds"] = pd.to_datetime(normalized["ds"], errors="raise")
    normalized["y"] = pd.to_numeric(normalized["y"], errors="raise").astype(float)
    if normalized["ds"].isna().any() or normalized["y"].isna().any():
        raise ValueError("Dates and targets must be non-null.")
    if not np.all(np.isfinite(normalized["y"].to_numpy(dtype=float))):
        raise ValueError("Targets must be finite.")

    normalized = normalized.sort_values("ds").reset_index(drop=True)
    if normalized.empty:
        raise ValueError("df must contain at least one observation.")
    if normalized["ds"].duplicated().any():
        raise ValueError("Dates must be unique.")
    return normalized


def load_bdi_series(path="data/processed/bdi_clean.csv"):
    """Load canonical, positive, weekday BDI observations as ds/y."""
    normalized = _normalize_df(pd.read_csv(path))
    normalized = normalized.loc[
        (normalized["y"] > 0) & (normalized["ds"].dt.dayofweek < 5)
    ].reset_index(drop=True)
    if normalized.empty:
        raise ValueError("BDI data must contain positive weekday observations.")
    return normalized


def _validate_horizons(horizons):
    horizons = tuple(horizons)
    if not horizons:
        raise ValueError("horizons must contain at least one horizon.")
    horizons = tuple(_positive_int("horizon", value) for value in horizons)
    if len(set(horizons)) != len(horizons):
        raise ValueError("horizons must be unique.")
    return tuple(sorted(horizons))


def _resolve_step(step, step_days):
    if step_days is not None:
        step = step_days
    return _positive_int("step", step)


def generate_splits(
    df,
    horizons=(5, 20, 45),
    n_splits=8,
    step=60,
    min_train_rows=750,
    step_days=None,
):
    """Return one shared set of latest origins expanded across horizons."""
    normalized = _normalize_df(df)
    horizons = _validate_horizons(horizons)
    n_splits = _positive_int("n_splits", n_splits)
    step = _resolve_step(step, step_days)
    min_train_rows = _positive_int("min_train_rows", min_train_rows)

    max_horizon = max(horizons)
    latest_origin = len(normalized) - max_horizon - 1
    first_origin = latest_origin - (n_splits - 1) * step
    if first_origin < 0 or first_origin + 1 < min_train_rows:
        raise ValueError("Not enough observations for the requested splits.")

    splits = []
    split_id = 0
    origins = range(first_origin, latest_origin + 1, step)
    for origin in origins:
        train_df = normalized.iloc[: origin + 1].copy().reset_index(drop=True)
        cutoff = train_df["ds"].iloc[-1]
        for horizon in horizons:
            test_df = (
                normalized.iloc[origin + 1 : origin + 1 + horizon]
                .copy()
                .reset_index(drop=True)
            )
            splits.append(
                {
                    "split_id": split_id,
                    "origin": origin,
                    "horizon": horizon,
                    "cutoff": cutoff,
                    "train": train_df.copy(),
                    "test": test_df,
                }
            )
            split_id += 1
    return splits


def _validate_predictions(predictions, horizon, cutoff):
    if not isinstance(predictions, pd.DataFrame):
        raise TypeError("predict() must return a pandas DataFrame.")
    if predictions.columns.tolist() != PREDICTION_COLUMNS:
        raise ValueError(f"Prediction columns must be exactly {PREDICTION_COLUMNS}.")
    if len(predictions) != horizon:
        raise ValueError(
            "Prediction row count must equal the requested horizon length."
        )

    dates = pd.to_datetime(predictions["ds"], errors="raise").reset_index(drop=True)
    cutoff = pd.Timestamp(cutoff)
    if dates.isna().any():
        raise ValueError("Prediction dates must be non-null.")
    if (dates.dt.dayofweek >= 5).any():
        raise ValueError("Prediction dates cannot include weekends.")
    if not dates.is_monotonic_increasing or not dates.is_unique:
        raise ValueError("Prediction dates must be strictly increasing.")
    if (dates <= cutoff).any():
        raise ValueError("Prediction dates must be strictly after the training cutoff.")

    for column in PREDICTION_COLUMNS[1:]:
        values = predictions[column].to_numpy(dtype=float)
        if not np.all(np.isfinite(values)):
            raise ValueError(f"Prediction column {column} must contain finite values.")
    if (predictions["yhat"] < 0).any():
        raise ValueError("Point predictions must be non-negative.")
    if (predictions["yhat_lower"] > predictions["yhat_upper"]).any():
        raise ValueError("Prediction lower bounds cannot exceed upper bounds.")
    if (
        (predictions["yhat_lower"] > predictions["yhat"]).any()
        or (predictions["yhat"] > predictions["yhat_upper"]).any()
    ):
        raise ValueError(
            "Prediction intervals must satisfy yhat_lower <= yhat <= yhat_upper."
        )


def evaluate_models(
    df,
    model_factory,
    horizons=(5, 20, 45),
    n_splits=8,
    step=60,
    min_train_rows=750,
    step_days=None,
):
    """Fit once per shared origin, predict max horizon, and score slices."""
    if not callable(model_factory):
        raise TypeError("model_factory must be callable.")
    normalized = _normalize_df(df)
    horizons = _validate_horizons(horizons)
    splits = generate_splits(
        normalized,
        horizons=horizons,
        n_splits=n_splits,
        step=step,
        min_train_rows=min_train_rows,
        step_days=step_days,
    )
    max_horizon = max(horizons)

    splits_by_origin = {}
    for split in splits:
        splits_by_origin.setdefault(split["origin"], []).append(split)

    records = []
    for split_number, origin in enumerate(splits_by_origin, start=1):
        origin_splits = sorted(
            splits_by_origin[origin], key=lambda split: split["horizon"]
        )
        max_split = next(
            split for split in origin_splits if split["horizon"] == max_horizon
        )
        train_df = max_split["train"]

        model = model_factory()
        fitted_model = model.fit(train_df.copy())
        predictions = fitted_model.predict(max_horizon)
        _validate_predictions(predictions, max_horizon, max_split["cutoff"])

        for split in origin_splits:
            horizon = split["horizon"]
            test_df = split["test"]
            sliced = predictions.iloc[:horizon].copy().reset_index(drop=True)
            _validate_predictions(sliced, horizon, split["cutoff"])

            actual = test_df["y"].to_numpy(dtype=float)
            predicted = sliced["yhat"].to_numpy(dtype=float)
            lower = sliced["yhat_lower"].to_numpy(dtype=float)
            upper = sliced["yhat_upper"].to_numpy(dtype=float)
            train_values = split["train"]["y"].to_numpy(dtype=float)
            records.append(
                {
                    "horizon": horizon,
                    "split": split_number,
                    "train_start": split["train"]["ds"].iloc[0],
                    "train_end": split["train"]["ds"].iloc[-1],
                    "test_start": test_df["ds"].iloc[0],
                    "test_end": test_df["ds"].iloc[-1],
                    "train_rows": len(split["train"]),
                    "test_rows": len(test_df),
                    "mae": mae(actual, predicted),
                    "rmse": rmse(actual, predicted),
                    "mape": mape(actual, predicted),
                    "mase": mase(actual, predicted, train_values),
                    "interval_coverage": interval_coverage(actual, lower, upper),
                    "interval_mean_width": interval_mean_width(lower, upper),
                }
            )

    per_split = pd.DataFrame.from_records(records)
    grouped = per_split.groupby("horizon", sort=False)
    aggregated = grouped[METRIC_COLUMNS].mean().reset_index()
    aggregated.insert(1, "n_splits", grouped.size().to_numpy(dtype=int))
    return {"per_split": per_split, "aggregated": aggregated}


def _default_model_factories():
    from backend.forecasting.lgbm_model import LightGBMQuantileAdapter
    from backend.forecasting.models import (
        ARIMAModelAdapter,
        ETSModelAdapter,
        ProphetModelAdapter,
    )

    return {
        "naive": NaivePersistenceModel,
        "ets": ETSModelAdapter,
        "arima": ARIMAModelAdapter,
        "prophet": ProphetModelAdapter,
        "lightgbm": LightGBMQuantileAdapter,
    }


def run_benchmark(
    df,
    model_factories=None,
    horizons=(5, 20, 45),
    n_splits=8,
    step=60,
    min_train_rows=750,
    step_days=None,
):
    """Evaluate every named model factory on the same shared walk-forward splits."""
    if model_factories is None:
        model_factories = _default_model_factories()
    if not isinstance(model_factories, Mapping) or not model_factories:
        raise ValueError("model_factories must be a non-empty mapping.")

    results = {}
    for model_name, model_factory in model_factories.items():
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("model_factories keys must be non-empty strings.")
        if not callable(model_factory):
            raise TypeError(f"model_factory for {model_name} must be callable.")
        started_at = time.perf_counter()
        evaluation = evaluate_models(
            df,
            model_factory,
            horizons=horizons,
            n_splits=n_splits,
            step=step,
            min_train_rows=min_train_rows,
            step_days=step_days,
        )
        runtime_seconds = time.perf_counter() - started_at
        model_result = dict(evaluation)
        model_result["runtime_seconds"] = float(runtime_seconds)
        results[model_name] = model_result
    return results


def _comparison_table(results):
    frames = []
    for model_name, result in results.items():
        aggregated = result["aggregated"].copy()
        aggregated.insert(0, "model", model_name)
        aggregated["runtime_seconds"] = float(result["runtime_seconds"])
        frames.append(aggregated)
    return pd.concat(frames, ignore_index=True)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run shared walk-forward forecasting benchmark."
    )
    parser.add_argument(
        "--data",
        default="data/processed/bdi_clean.csv",
        help="Path to the cleaned BDI CSV file.",
    )
    parser.add_argument(
        "--horizons",
        default="5,20,45",
        help="Comma-separated forecast horizons in trading days.",
    )
    parser.add_argument("--n-splits", type=int, default=8)
    parser.add_argument("--step", type=int, default=60)
    parser.add_argument("--min-train-rows", type=int, default=750)
    parser.add_argument("--step-days", type=int, default=None)
    args = parser.parse_args(argv)

    horizons = tuple(
        int(part.strip()) for part in args.horizons.split(",") if part.strip()
    )
    df = load_bdi_series(args.data)
    results = run_benchmark(
        df,
        None,
        horizons=horizons,
        n_splits=args.n_splits,
        step=args.step,
        min_train_rows=args.min_train_rows,
        step_days=args.step_days,
    )

    comparison = _comparison_table(results)
    print(comparison.to_string(index=False))
    print("\nModel runtimes (seconds):")
    for model_name, result in results.items():
        print(f"  {model_name}: {result['runtime_seconds']:.3f}")
    return results


if __name__ == "__main__":
    main()
