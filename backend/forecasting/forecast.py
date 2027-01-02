"""
Forecast module: loads trained model and generates future predictions.

Works with either Prophet or SARIMAX models.
"""

import json
import os
import pickle
import threading
from datetime import date, datetime

import pandas as pd
import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(SCRIPT_DIR)
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
MODEL_DIR = os.path.join(PROJECT_ROOT, "artifacts")
DATA_PATH = os.path.join(PROJECT_ROOT, "data", "processed", "bdi_clean.csv")
_CANONICAL_MODEL_DIR = MODEL_DIR
_CANONICAL_PROJECT_ROOT = PROJECT_ROOT
MAX_DATA_AGE_DAYS = 7
_MODEL_LOCK = threading.Lock()


def _coerce_as_of_date(as_of_date):
    if as_of_date is None:
        return date.today()
    if isinstance(as_of_date, datetime):
        return as_of_date.date()
    if isinstance(as_of_date, date):
        return as_of_date
    timestamp = pd.to_datetime(as_of_date, errors="raise")
    if pd.isna(timestamp):
        raise ValueError(f"Invalid as_of_date: {as_of_date!r}")
    return timestamp.date()


def _parse_meta_date(value):
    if value is None:
        return None
    try:
        timestamp = pd.to_datetime(value, errors="raise")
    except Exception:
        return None
    if pd.isna(timestamp):
        return None
    return timestamp.date()


def _read_model_metadata(model_dir=None, vessel_key="bdi"):
    resolved_dir = MODEL_DIR if model_dir is None else model_dir
    meta_path = os.path.join(
        resolved_dir, f"model_{vessel_key}.meta.json"
    )
    try:
        with open(meta_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _read_model_fit_end(model_dir=None, vessel_key="bdi"):
    payload = _read_model_metadata(model_dir, vessel_key)
    if payload is None:
        return None
    candidates = []
    for key in ("train_end", "last_date", "final_fit_end", "data_end"):
        if key in payload:
            parsed = _parse_meta_date(payload.get(key))
            if parsed is not None:
                candidates.append(parsed)
    if not candidates:
        return None
    return max(candidates)


def _model_metadata_applies(data_path):
    if os.path.abspath(MODEL_DIR) != os.path.abspath(_CANONICAL_MODEL_DIR):
        return True
    try:
        root = os.path.abspath(_CANONICAL_PROJECT_ROOT)
        return (
            os.path.commonpath([os.path.abspath(data_path), root]) == root
        )
    except ValueError:
        return False


def _read_csv_latest_date(data_path):
    try:
        frame = pd.read_csv(data_path)
    except Exception:
        return None
    if frame.empty or "date" not in frame.columns:
        return None
    dates = pd.to_datetime(frame["date"], errors="coerce").dropna()
    if dates.empty:
        return None
    return dates.max().date()


def get_data_freshness(as_of_date=None, data_path=None):
    """Return freshness metadata for the canonical processed BDI CSV."""
    as_of = _coerce_as_of_date(as_of_date)
    resolved_path = DATA_PATH if data_path is None else data_path
    metadata_applies = _model_metadata_applies(resolved_path)
    model_train_end = (
        _read_model_fit_end() if metadata_applies else None
    )
    model_train_end_iso = (
        model_train_end.isoformat() if model_train_end is not None else None
    )
    metadata_fields = (
        {"model_train_end": model_train_end_iso} if metadata_applies else {}
    )

    missing_warning = (
        f"BDI processed dataset not found at {resolved_path}. "
        "Refresh it via `python -m data.refresh_bdi --from-csv <path>` "
        "or `python -m data.refresh_bdi --fetch` before making live "
        "timing decisions."
    )
    if not os.path.exists(resolved_path):
        return {
            "last_observation_date": None,
            **metadata_fields,
            "data_age_days": None,
            "is_stale": True,
            "staleness_warning": missing_warning,
        }

    try:
        frame = pd.read_csv(resolved_path)
    except Exception as exc:
        return {
            "last_observation_date": None,
            **metadata_fields,
            "data_age_days": None,
            "is_stale": True,
            "staleness_warning": (
                f"Could not read BDI processed dataset at {resolved_path}: "
                f"{exc}. Refresh it before making live timing decisions."
            ),
        }

    if frame.empty or "date" not in frame.columns:
        return {
            "last_observation_date": None,
            **metadata_fields,
            "data_age_days": None,
            "is_stale": True,
            "staleness_warning": missing_warning,
        }

    dates = pd.to_datetime(frame["date"], errors="coerce").dropna()
    if dates.empty:
        return {
            "last_observation_date": None,
            **metadata_fields,
            "data_age_days": None,
            "is_stale": True,
            "staleness_warning": missing_warning,
        }

    last_date = dates.max().date()
    effective_date = last_date
    if model_train_end is not None and model_train_end < effective_date:
        effective_date = model_train_end
    data_age_days = max((as_of - effective_date).days, 0)
    is_stale = data_age_days > MAX_DATA_AGE_DAYS
    staleness_warning = None
    if is_stale:
        if effective_date < last_date:
            staleness_warning = (
                f"BDI dataset ends on {last_date.isoformat()} but the model "
                f"was last trained through {model_train_end.isoformat()} "
                f"({data_age_days} days stale as of {as_of.isoformat()}). "
                "Retrain via `python -m data.refresh_bdi --from-csv <path>` "
                "or `python -m data.refresh_bdi --fetch` before making live "
                "timing decisions."
            )
        else:
            staleness_warning = (
                f"BDI dataset ends on {last_date.isoformat()} "
                f"({data_age_days} days old as of {as_of.isoformat()}). "
                "Refresh it via `python -m data.refresh_bdi --from-csv <path>` "
                "or `python -m data.refresh_bdi --fetch` before making live "
                "timing decisions."
            )
    return {
        "last_observation_date": last_date.isoformat(),
        **metadata_fields,
        "data_age_days": data_age_days,
        "is_stale": is_stale,
        "staleness_warning": staleness_warning,
    }


def _model_needs_retrain(model_path, data_path):
    meta_path = os.path.join(
        os.path.dirname(model_path), "model_bdi.meta.json"
    )
    if not os.path.exists(meta_path):
        return True
    model_fit_end = _read_model_fit_end(
        os.path.dirname(model_path), "bdi"
    )
    if model_fit_end is None:
        return True
    csv_latest = _read_csv_latest_date(data_path)
    if csv_latest is not None and csv_latest > model_fit_end:
        return True
    return False


def ensure_model_artifact(vessel_class="bdi"):
    """Return the model artifact path, auto-training missing default BDI."""
    vessel_key = vessel_class.lower()
    model_dir = MODEL_DIR
    model_path = os.path.join(model_dir, f"model_{vessel_key}.pkl")

    if os.path.exists(model_path):
        if vessel_key != "bdi":
            return model_path
        if not _model_needs_retrain(model_path, DATA_PATH):
            return model_path

    if vessel_key != "bdi":
        raise FileNotFoundError(
            f"Model not found at {model_path}. Run train_model.py first."
        )

    data_path = DATA_PATH
    if not os.path.exists(data_path):
        raise FileNotFoundError(
            f"Processed BDI data not found at {data_path}. "
            "Run data/clean.py first."
        )

    with _MODEL_LOCK:
        if os.path.exists(model_path):
            if not _model_needs_retrain(model_path, data_path):
                return model_path
        from backend.forecasting import train_model

        train_model.train(
            "bdi",
            engine="arima",
            model_dir=model_dir,
            data_path=data_path,
        )
        if not os.path.exists(model_path):
            raise RuntimeError(
                f"Model training did not create {model_path}"
            )
    return model_path


def _load_model_data(model_path):
    with open(model_path, "rb") as f:
        return pickle.load(f)


def get_model_engine(vessel_class="bdi"):
    """Return the uppercase model engine stored in the artifact."""
    model_path = ensure_model_artifact(vessel_class.lower())
    return str(_load_model_data(model_path)["type"]).upper()


def get_forecast(vessel_class="bdi", horizon_days=90):
    """
    Load the trained model and generate forecast for the specified horizon.

    Args:
        vessel_class: Which index to forecast ("bdi", "bci", "bpi", "bsi", "bhsi",
                      or vessel class name). Maps to model_<vessel_class>.pkl.
                      Forecast values remain in index points.
        horizon_days: Number of future business-day observations to forecast.

    Returns:
        List of dicts: [{ds, yhat, yhat_lower, yhat_upper}, ...]
    """
    model_path = ensure_model_artifact(vessel_class.lower())
    model_data = _load_model_data(model_path)

    model_type = model_data["type"]

    if model_type == "prophet":
        return _forecast_prophet(model_data["model"], horizon_days)
    elif model_type == "arima":
        return _forecast_arima(model_data, horizon_days)
    elif model_type == "sarimax":
        return _forecast_sarimax(model_data, horizon_days)
    else:
        raise ValueError(f"Unknown model type: {model_type}")


def _forecast_prophet(model, horizon_days):
    """Generate forecast using Prophet model."""
    future = model.make_future_dataframe(periods=horizon_days, freq="B")
    forecast = model.predict(future)

    # Return only future dates (beyond training data)
    future_forecast = forecast.tail(horizon_days)

    results = []
    for _, row in future_forecast.iterrows():
        yhat = max(round(float(row["yhat"]), 2), 0)
        yhat_lower = max(round(float(row["yhat_lower"]), 2), 0)
        yhat_upper = max(round(float(row["yhat_upper"]), 2), 0)
        results.append({
            "ds": row["ds"].strftime("%Y-%m-%d"),
            "yhat": yhat,
            "yhat_lower": yhat_lower,
            "yhat_upper": yhat_upper,
        })

    return results


def _forecast_arima(model_data, horizon_days):
    """Generate forecast using ARIMAModelAdapter (80% intervals, BDI index points)."""
    model = model_data["model"]
    forecast = model.predict(horizon_days)

    results = []
    for _, row in forecast.iterrows():
        yhat = max(round(float(row["yhat"]), 2), 0)
        yhat_lower = max(round(float(row["yhat_lower"]), 2), 0)
        yhat_upper = max(round(float(row["yhat_upper"]), 2), 0)
        results.append({
            "ds": pd.Timestamp(row["ds"]).strftime("%Y-%m-%d"),
            "yhat": yhat,
            "yhat_lower": yhat_lower,
            "yhat_upper": yhat_upper,
        })

    return results


def _forecast_sarimax(model_data, horizon_days):
    """Generate forecast using SARIMAX model."""
    model = model_data["model"]
    last_date = model_data["last_date"]

    # Generate forecast
    forecast = model.get_forecast(steps=horizon_days)
    predicted = forecast.predicted_mean
    conf_int = forecast.conf_int(alpha=0.15)  # 85% interval to match Prophet's interval_width=0.85

    # Build future trading-day labels without synthetic weekend forecasts.
    future_dates = pd.bdate_range(
        start=pd.Timestamp(last_date) + pd.offsets.BDay(1),
        periods=horizon_days,
        freq="B"
    )

    results = []
    for i in range(horizon_days):
        yhat = float(predicted.iloc[i])
        # Ensure non-negative values (BDI can't be negative)
        yhat = max(yhat, 0)
        yhat_lower = max(float(conf_int.iloc[i, 0]), 0)
        yhat_upper = max(float(conf_int.iloc[i, 1]), 0)

        results.append({
            "ds": future_dates[i].strftime("%Y-%m-%d"),
            "yhat": round(yhat, 2),
            "yhat_lower": round(yhat_lower, 2),
            "yhat_upper": round(yhat_upper, 2),
        })

    return results


if __name__ == "__main__":
    # Quick test: get forecast and print first 5 results
    print("Testing get_forecast()...")
    try:
        results = get_forecast("bdi", 90)
        print(f"\nForecast generated: {len(results)} days")
        print("\nFirst 5 forecast points:")
        for r in results[:5]:
            print(f"   {r['ds']}: yhat={r['yhat']}, lower={r['yhat_lower']}, upper={r['yhat_upper']}")

        # Sanity checks
        all_numeric = all(
            isinstance(r["yhat"], (int, float)) and
            not np.isnan(r["yhat"])
            for r in results
        )
        all_positive = all(r["yhat"] > 0 for r in results)
        all_different = len(set(r["yhat"] for r in results)) > 1

        print(f"\nSanity checks:")
        print(f"   All numeric (no NaN): {all_numeric}")
        print(f"   All positive: {all_positive}")
        print(f"   Values vary (not all identical): {all_different}")

        if all_numeric and all_positive and all_different:
            print("\n[OK] Forecast module working correctly.")
        else:
            print("\n[WARNING] Some sanity checks failed -- review output.")
    except Exception as e:
        print(f"[ERROR] {e}")
