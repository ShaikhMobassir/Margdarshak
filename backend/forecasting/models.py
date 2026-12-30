"""Classical and Prophet forecasting adapters for the shared benchmark harness."""

from collections.abc import Mapping

import numpy as np
import pandas as pd
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.exponential_smoothing.ets import ETSModel

from backend.forecasting.benchmark import (
    PREDICTION_COLUMNS,
    Forecaster,
    _normalize_df,
    _positive_int,
)

_INTERVAL_ALPHA = 0.20


def _future_weekdays(last_ds, horizon):
    return pd.bdate_range(
        start=pd.Timestamp(last_ds) + pd.offsets.BDay(1),
        periods=horizon,
        freq="B",
    )


def _prediction_frame(dates, mean, lower, upper):
    dates = pd.DatetimeIndex(dates)
    yhat = np.asarray(mean, dtype=float)
    yhat_lower = np.asarray(lower, dtype=float)
    yhat_upper = np.asarray(upper, dtype=float)
    if not (
        len(dates) == yhat.size == yhat_lower.size == yhat_upper.size
    ):
        raise ValueError("Prediction arrays must match the horizon length.")

    for values, name in (
        (yhat, "yhat"),
        (yhat_lower, "yhat_lower"),
        (yhat_upper, "yhat_upper"),
    ):
        if not np.all(np.isfinite(values)):
            raise ValueError(f"Prediction column {name} must contain finite values.")
    if np.any(yhat < 0.0):
        raise ValueError("Point predictions must be non-negative.")
    if np.any(yhat_lower > yhat_upper):
        raise ValueError("Prediction lower bounds cannot exceed upper bounds.")
    if np.any(yhat_lower > yhat) or np.any(yhat > yhat_upper):
        raise ValueError(
            "Prediction intervals must satisfy yhat_lower <= yhat <= yhat_upper."
        )

    return pd.DataFrame(
        {
            "ds": dates,
            "yhat": yhat,
            "yhat_lower": yhat_lower,
            "yhat_upper": yhat_upper,
        },
        columns=PREDICTION_COLUMNS,
    )


class ETSModelAdapter(Forecaster):
    """Additive damped-trend ETS model with 80% prediction intervals."""

    def __init__(self):
        self._results = None
        self._last_ds = None
        self._n_train = None

    def fit(self, train_df: pd.DataFrame):
        train = _normalize_df(train_df)
        if len(train) < 3:
            raise ValueError("ETSModelAdapter requires at least three training rows.")
        y = pd.Series(
            train["y"].to_numpy(dtype=float, copy=True),
            index=pd.RangeIndex(len(train)),
        )
        model = ETSModel(
            y,
            error="add",
            trend="add",
            damped_trend=True,
        )
        self._results = model.fit(disp=False)
        self._last_ds = pd.Timestamp(train["ds"].iloc[-1])
        self._n_train = len(train)
        return self

    def predict(self, horizon: int) -> pd.DataFrame:
        horizon = _positive_int("horizon", horizon)
        if self._results is None:
            raise RuntimeError("Fit the model before calling predict().")
        n = self._n_train
        frame = self._results.get_prediction(
            start=n, end=n + horizon - 1
        ).summary_frame(alpha=_INTERVAL_ALPHA)
        dates = _future_weekdays(self._last_ds, horizon)
        return _prediction_frame(
            dates,
            frame["mean"].to_numpy(dtype=float),
            frame["pi_lower"].to_numpy(dtype=float),
            frame["pi_upper"].to_numpy(dtype=float),
        )


class ARIMAModelAdapter(Forecaster):
    """ARIMA model selected by bounded AIC grid search inside fit()."""

    ORDER_GRID = tuple(
        (p, 1, q) for p in (0, 1, 2) for q in (0, 1, 2)
    )

    def __init__(self):
        self._results = None
        self._last_ds = None
        self._selected_order = None

    def fit(self, train_df: pd.DataFrame):
        train = _normalize_df(train_df)
        if len(train) < 3:
            raise ValueError("ARIMAModelAdapter requires at least three training rows.")
        y = train["y"].to_numpy(dtype=float, copy=True)

        best_results = None
        best_order = None
        best_aic = np.inf
        for order in self.ORDER_GRID:
            try:
                results = ARIMA(y, order=order).fit()
            except Exception:
                continue
            if not self._converged(results):
                continue
            aic = float(results.aic)
            if not np.isfinite(aic):
                continue
            if aic < best_aic:
                best_aic = aic
                best_results = results
                best_order = order

        if best_results is None:
            raise RuntimeError(
                "ARIMA grid search failed: no candidate order converged."
            )

        self._results = best_results
        self._selected_order = best_order
        self._last_ds = pd.Timestamp(train["ds"].iloc[-1])
        return self

    @staticmethod
    def _converged(results):
        retvals = getattr(results, "mle_retvals", None)
        if not isinstance(retvals, Mapping):
            return False
        return bool(retvals.get("converged", False))

    def predict(self, horizon: int) -> pd.DataFrame:
        horizon = _positive_int("horizon", horizon)
        if self._results is None:
            raise RuntimeError("Fit the model before calling predict().")
        # statsmodels SARIMAX get_forecast().summary_frame() returns
        # out-of-sample prediction intervals (including innovation variance)
        # under the column names mean_ci_lower / mean_ci_upper.
        frame = self._results.get_forecast(steps=horizon).summary_frame(
            alpha=_INTERVAL_ALPHA
        )
        dates = _future_weekdays(self._last_ds, horizon)
        return _prediction_frame(
            dates,
            frame["mean"].to_numpy(dtype=float),
            frame["mean_ci_lower"].to_numpy(dtype=float),
            frame["mean_ci_upper"].to_numpy(dtype=float),
        )


class ProphetModelAdapter(Forecaster):
    """Prophet model configured to match production training settings."""

    def __init__(self):
        self._model = None
        self._last_ds = None

    def fit(self, train_df: pd.DataFrame):
        train = _normalize_df(train_df)
        if len(train) < 2:
            raise ValueError("ProphetModelAdapter requires at least two training rows.")

        try:
            from prophet import Prophet
        except ImportError as exc:
            raise ImportError(
                "Prophet is required for ProphetModelAdapter."
            ) from exc

        prophet_df = train.loc[:, ["ds", "y"]].copy()
        model = Prophet(
            daily_seasonality=False,
            weekly_seasonality=False,
            yearly_seasonality=True,
            interval_width=0.80,
            mcmc_samples=0,
            changepoint_prior_scale=0.1,
        )
        model.fit(prophet_df)
        self._model = model
        self._last_ds = pd.Timestamp(train["ds"].iloc[-1])
        return self

    def predict(self, horizon: int) -> pd.DataFrame:
        horizon = _positive_int("horizon", horizon)
        if self._model is None:
            raise RuntimeError("Fit the model before calling predict().")
        dates = _future_weekdays(self._last_ds, horizon)
        future = pd.DataFrame({"ds": dates})
        forecast = self._model.predict(future)
        return _prediction_frame(
            dates,
            forecast["yhat"].to_numpy(dtype=float),
            forecast["yhat_lower"].to_numpy(dtype=float),
            forecast["yhat_upper"].to_numpy(dtype=float),
        )
