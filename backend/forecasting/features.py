"""Strictly causal BDI feature engineering for direct multi-step forecasting."""

from collections.abc import Mapping

import numpy as np
import pandas as pd

from backend.forecasting.benchmark import _normalize_df, _positive_int

ORIGIN_FEATURE_COLUMNS = [
    "y_lag_0",
    "y_lag_1",
    "y_lag_5",
    "y_lag_10",
    "y_lag_20",
    "ret_1",
    "ret_5",
    "ret_20",
    "diff_1",
    "diff_5",
    "roll_mean_5",
    "roll_mean_20",
    "roll_std_5",
    "roll_std_20",
    "roll_std_45",
    "y_to_roll_mean_20",
    "doy_sin",
    "doy_cos",
]
TARGET_COLUMN = "log_return"
MODEL_FEATURE_COLUMNS = ORIGIN_FEATURE_COLUMNS + [
    "step_h",
    "target_doy_sin",
    "target_doy_cos",
]
_DAYS_PER_YEAR = 365.25


def _doy_encodings(dates):
    day_of_year = pd.DatetimeIndex(dates).dayofyear.to_numpy(dtype=float)
    angles = 2.0 * np.pi * day_of_year / _DAYS_PER_YEAR
    return np.sin(angles), np.cos(angles)


def compute_origin_features(df):
    """Return past-only features aligned row-for-row with normalized df."""
    normalized = _normalize_df(df)
    y = normalized["y"].astype(float)
    ds = normalized["ds"]

    features = pd.DataFrame(index=normalized.index)
    features["y_lag_0"] = y
    for lag in (1, 5, 10, 20):
        features[f"y_lag_{lag}"] = y.shift(lag)

    for window in (1, 5, 20):
        previous = y.shift(window)
        features[f"ret_{window}"] = (y / previous - 1.0).where(previous != 0.0)
    features["diff_1"] = y.diff(1)
    features["diff_5"] = y.diff(5)

    for window in (5, 20):
        rolling_mean = y.rolling(window=window, min_periods=window).mean()
        features[f"roll_mean_{window}"] = rolling_mean
    for window in (5, 20, 45):
        features[f"roll_std_{window}"] = y.rolling(
            window=window, min_periods=window
        ).std()
    features["y_to_roll_mean_20"] = (
        y / features["roll_mean_20"]
    ).where(features["roll_mean_20"] != 0.0)

    doy_sin, doy_cos = _doy_encodings(ds)
    features["doy_sin"] = doy_sin
    features["doy_cos"] = doy_cos
    return features.loc[:, ORIGIN_FEATURE_COLUMNS]


def build_supervised_horizon_dataset(train_df, max_horizon=45):
    """Build direct multi-step training rows using only train_df observations."""
    max_horizon = _positive_int("max_horizon", max_horizon)
    normalized = _normalize_df(train_df.copy())
    count = len(normalized)
    if count < 2:
        raise ValueError(
            "At least two observations are required to build supervised rows."
        )

    origin_features = compute_origin_features(normalized)
    origin_matrix = origin_features.to_numpy(dtype=float)
    valid_mask = np.isfinite(origin_matrix).all(axis=1)
    valid_origins = np.flatnonzero(valid_mask)
    valid_origins = valid_origins[(count - 1 - valid_origins) >= 1]
    if valid_origins.size == 0:
        raise ValueError(
            "Not enough observations to build causal supervised rows."
        )

    max_steps = np.minimum(max_horizon, count - 1 - valid_origins)
    origin_indices = np.repeat(valid_origins, max_steps)
    step_values = np.concatenate(
        [np.arange(1, steps + 1, dtype=int) for steps in max_steps]
    )
    target_indices = origin_indices + step_values

    origin_rows = origin_matrix[origin_indices]
    data = {
        column: origin_rows[:, position]
        for position, column in enumerate(ORIGIN_FEATURE_COLUMNS)
    }
    data["step_h"] = step_values
    target_doy_sin, target_doy_cos = _doy_encodings(
        normalized["ds"].iloc[target_indices]
    )
    data["target_doy_sin"] = target_doy_sin
    data["target_doy_cos"] = target_doy_cos
    data["origin_index"] = origin_indices
    data["target_index"] = target_indices

    y = normalized["y"].to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        log_return = np.log(y[target_indices] / y[origin_indices])
    data[TARGET_COLUMN] = log_return

    dataset = pd.DataFrame(data)
    dataset = dataset.loc[
        np.isfinite(dataset[TARGET_COLUMN].to_numpy(dtype=float))
    ].reset_index(drop=True)
    if dataset.empty:
        raise ValueError("No finite supervised training rows were generated.")
    return dataset.loc[
        :, MODEL_FEATURE_COLUMNS + ["origin_index", "target_index", TARGET_COLUMN]
    ]


def build_prediction_feature_frame(last_origin_features, future_dates):
    """Combine the final origin features with future target calendar encodings."""
    dates = pd.DatetimeIndex(future_dates)
    if len(dates) == 0:
        raise ValueError("future_dates must contain at least one date.")

    if isinstance(last_origin_features, pd.DataFrame):
        if len(last_origin_features) != 1:
            raise ValueError("last_origin_features must contain exactly one row.")
        row = last_origin_features.iloc[0]
    elif isinstance(last_origin_features, pd.Series):
        row = last_origin_features
    elif isinstance(last_origin_features, Mapping):
        row = pd.Series(last_origin_features)
    else:
        raise TypeError(
            "last_origin_features must be a Series, one-row DataFrame, or mapping."
        )

    missing = [col for col in ORIGIN_FEATURE_COLUMNS if col not in row.index]
    if missing:
        raise ValueError(f"Missing required origin features: {missing}")
    origin_values = np.asarray(
        [row[col] for col in ORIGIN_FEATURE_COLUMNS], dtype=float
    )
    if not np.all(np.isfinite(origin_values)):
        raise ValueError("Origin features must be finite before prediction.")

    horizon = len(dates)
    data = {
        column: np.full(horizon, origin_values[position], dtype=float)
        for position, column in enumerate(ORIGIN_FEATURE_COLUMNS)
    }
    data["step_h"] = np.arange(1, horizon + 1, dtype=int)
    target_doy_sin, target_doy_cos = _doy_encodings(dates)
    data["target_doy_sin"] = target_doy_sin
    data["target_doy_cos"] = target_doy_cos
    return pd.DataFrame(data).loc[:, MODEL_FEATURE_COLUMNS]
