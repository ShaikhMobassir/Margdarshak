"""Leak-free LightGBM quantile forecaster for the shared benchmark harness."""

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from backend.forecasting.benchmark import (
    Forecaster,
    _normalize_df,
    _positive_int,
)
from backend.forecasting.features import (
    MODEL_FEATURE_COLUMNS,
    TARGET_COLUMN,
    build_prediction_feature_frame,
    build_supervised_horizon_dataset,
    compute_origin_features,
)
from backend.forecasting.models import _future_weekdays, _prediction_frame


class LightGBMQuantileAdapter(Forecaster):
    """Direct multi-step LightGBM quantile forecaster on causal BDI features."""

    QUANTILE_ALPHAS = (0.10, 0.50, 0.90)

    def __init__(self, max_horizon=45, n_estimators=200):
        self.max_horizon = _positive_int("max_horizon", max_horizon)
        self.n_estimators = _positive_int("n_estimators", n_estimators)
        self._models = None
        self._last_origin_features = None
        self._last_y = None
        self._last_ds = None

    def fit(self, train_df: pd.DataFrame):
        train = _normalize_df(train_df.copy())
        dataset = build_supervised_horizon_dataset(
            train, max_horizon=self.max_horizon
        )
        feature_frame = dataset.loc[:, MODEL_FEATURE_COLUMNS]
        target = dataset[TARGET_COLUMN].to_numpy(dtype=float)

        origin_features = compute_origin_features(train)
        last_origin_features = origin_features.iloc[[-1]].reset_index(drop=True)
        if not np.all(
            np.isfinite(last_origin_features.to_numpy(dtype=float))
        ):
            raise ValueError(
                "Not enough training rows to compute features at the forecast origin."
            )

        models = []
        for alpha in self.QUANTILE_ALPHAS:
            model = LGBMRegressor(
                objective="quantile",
                alpha=alpha,
                n_estimators=self.n_estimators,
                learning_rate=0.05,
                num_leaves=31,
                max_depth=6,
                min_child_samples=30,
                subsample=0.8,
                subsample_freq=1,
                colsample_bytree=0.8,
                reg_alpha=0.1,
                reg_lambda=1.0,
                random_state=42,
                n_jobs=1,
                force_col_wise=True,
                deterministic=True,
                verbosity=-1,
            )
            model.fit(feature_frame, target)
            models.append(model)

        self._models = models
        self._last_origin_features = last_origin_features
        self._last_y = float(train["y"].iloc[-1])
        self._last_ds = pd.Timestamp(train["ds"].iloc[-1])
        return self

    def predict(self, horizon: int) -> pd.DataFrame:
        horizon = _positive_int("horizon", horizon)
        if self._models is None:
            raise RuntimeError("Fit the model before calling predict().")
        if horizon > self.max_horizon:
            raise ValueError(
                f"horizon must not exceed max_horizon ({self.max_horizon})."
            )

        dates = _future_weekdays(self._last_ds, horizon)
        feature_frame = build_prediction_feature_frame(
            self._last_origin_features, dates
        )
        raw_quantiles = np.column_stack(
            [model.predict(feature_frame) for model in self._models]
        )
        # Independent quantile regressors can cross; enforce non-crossing
        # ordering across the three predicted quantiles at each forecast step.
        sorted_quantiles = np.sort(raw_quantiles, axis=1)
        levels = self._last_y * np.exp(sorted_quantiles)
        return _prediction_frame(
            dates,
            levels[:, 1],
            levels[:, 0],
            levels[:, 2],
        )
