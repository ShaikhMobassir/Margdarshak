"""
Train forecasting model on cleaned BDI data.

Uses ARIMAModelAdapter by default; see docs/STAGE2_BENCHMARK.md for ARIMA vs Naive trade-offs.
Prophet remains available as an explicit opt-in engine. Saves the trained
model as a pickle file for serving.
"""

import os
import sys
import time
import pickle
import argparse
import json
import warnings
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

# Determine project root
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(SCRIPT_DIR)
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from backend.forecasting.models import ARIMAModelAdapter

DATA_PATH = os.path.join(PROJECT_ROOT, "data", "processed", "bdi_clean.csv")
MODEL_DIR = os.path.join(PROJECT_ROOT, "artifacts")
TRAINING_WINDOW_YEARS = 3
HOLDOUT_TRADING_DAYS = 45
BENCHMARK_REFERENCE = "docs/STAGE2_BENCHMARK.md"
SUPPORTED_ENGINES = ("arima", "prophet")
ARIMA_INTERVAL_WIDTH = 0.80
PROPHET_INTERVAL_WIDTH = 0.85  # unit-whitelist: Prophet 85% prediction-interval width


def _atomic_pickle_dump(payload, path):
    """Write a pickle via a temporary sibling and atomic replace."""
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "wb") as f:
            pickle.dump(payload, f)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _atomic_json_dump(payload, path):
    """Write JSON metadata via a temporary sibling and atomic replace."""
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w") as f:
            json.dump(payload, f, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _import_prophet():
    try:
        from prophet import Prophet
    except ImportError as exc:
        raise ImportError(
            "Prophet is required for engine='prophet'. Install prophet or use "
            "the default engine='arima'."
        ) from exc
    return Prophet


def train_prophet(df, col_name, model_path, mcmc=False, cps=0.1):
    """Train a Prophet model on the given column."""
    Prophet = _import_prophet()
    # Prophet requires columns named 'ds' and 'y'
    prophet_df = df[["date", col_name]].rename(columns={"date": "ds", col_name: "y"})
    prophet_df["ds"] = pd.to_datetime(prophet_df["ds"])

    kwargs = {
        "yearly_seasonality": True,
        "weekly_seasonality": True,
        "daily_seasonality": False,
        "changepoint_prior_scale": cps,
        "interval_width": PROPHET_INTERVAL_WIDTH
    }

    if mcmc:
        kwargs["mcmc_samples"] = 300
        print("   [INFO] Using full Bayesian (MCMC) posterior sampling (mcmc_samples=300). This will take longer.")

    model = Prophet(**kwargs)

    start_time = time.time()
    model.fit(prophet_df)
    elapsed = time.time() - start_time

    if mcmc:
        print(f"   [INFO] MCMC training completed in {elapsed:.2f} seconds.")

    _atomic_pickle_dump({"type": "prophet", "model": model}, model_path)

    print(f"   [OK] Prophet model saved to {model_path}")
    return model


def tune_prophet(df, col_name):
    """Run automated hyperparameter search for changepoint_prior_scale."""
    Prophet = _import_prophet()
    from prophet.diagnostics import cross_validation, performance_metrics
    import logging
    logging.getLogger('cmdstanpy').setLevel(logging.WARNING)

    prophet_df = df[["date", col_name]].rename(columns={"date": "ds", col_name: "y"})
    prophet_df["ds"] = pd.to_datetime(prophet_df["ds"])

    candidates = [0.01, 0.05, 0.1, 0.5, 1.0]
    best_mape = float('inf')
    best_cps = 0.1

    print("\n   Starting hyperparameter search for changepoint_prior_scale...")
    print(f"   {'-'*25}")
    print(f"   {'CPS':<10} | {'MAPE (%)':<10}")
    print(f"   {'-'*25}")

    for cps in candidates:
        model = Prophet(
            yearly_seasonality=True,
            weekly_seasonality=True,
            daily_seasonality=False,
            changepoint_prior_scale=cps,
            interval_width=PROPHET_INTERVAL_WIDTH
        )
        model.fit(prophet_df)

        # We suppress the internal Prophet output to keep the table clean
        import contextlib
        with open(os.devnull, "w") as f, contextlib.redirect_stdout(f):
            df_cv = cross_validation(model, initial="365 days", period="30 days", horizon="14 days")

        df_p = performance_metrics(df_cv)
        mape = df_p["mape"].mean() * 100

        print(f"   {cps:<10} | {mape:.2f}")

        if mape < best_mape:
            best_mape = mape
            best_cps = cps

    print(f"   {'-'*25}")
    print(f"   Selected best changepoint_prior_scale = {best_cps} (MAPE = {best_mape:.2f}%)")
    return best_cps


def regression_metrics(actual, predicted):
    """Return forecast errors in BDI index points and MAPE in percent."""
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    if actual.ndim != 1 or predicted.shape != actual.shape or actual.size == 0:
        raise ValueError("Evaluation actual and predicted values must be non-empty, aligned vectors.")
    if not np.all(np.isfinite(actual)) or not np.all(np.isfinite(predicted)):
        raise ValueError("Evaluation actual and predicted values must be finite.")

    errors = predicted - actual
    nonzero_actual = actual != 0
    mape_pct = None
    if np.any(nonzero_actual):
        mape_pct = float(np.mean(np.abs(errors[nonzero_actual] / actual[nonzero_actual])) * 100)

    return {
        "mae_index_points": float(np.mean(np.abs(errors))),
        "rmse_index_points": float(np.sqrt(np.mean(np.square(errors)))),
        "mape_pct": mape_pct,
    }


def evaluate_holdout(model, engine, train_df, test_df, col_name):
    """Evaluate a fixed-origin holdout against a naive last-value baseline."""
    if engine == "prophet":
        future = test_df[["date"]].rename(columns={"date": "ds"})
        predicted = model.predict(future)["yhat"].to_numpy(dtype=float)
    elif engine == "arima":
        predicted = model.predict(len(test_df))["yhat"].to_numpy(dtype=float)
    else:
        raise ValueError(f"Unsupported evaluation engine: {engine}")

    # Match the non-negative point forecasts returned by the serving module.
    predicted = np.maximum(predicted, 0)
    actual = test_df[col_name].to_numpy(dtype=float)
    last_value = float(train_df[col_name].iloc[-1])
    baseline = np.full(len(test_df), last_value, dtype=float)

    return {
        "method": "fixed_origin_holdout",
        "holdout_trading_days": len(test_df),
        "train_start": train_df["date"].min().strftime("%Y-%m-%d"),
        "train_end": train_df["date"].max().strftime("%Y-%m-%d"),
        "train_row_count": len(train_df),
        "test_start": test_df["date"].min().strftime("%Y-%m-%d"),
        "test_end": test_df["date"].max().strftime("%Y-%m-%d"),
        "test_row_count": len(test_df),
        "model": regression_metrics(actual, predicted),
        "naive_last_value_baseline": {
            "last_value_index_points": last_value,
            **regression_metrics(actual, baseline),
        },
    }


def _adapter_frame(df, col_name):
    """Convert a training slice to the ds/y schema expected by model adapters."""
    return pd.DataFrame({
        "ds": pd.to_datetime(df["date"]),
        "y": df[col_name].astype(float),
    })


def train(
    col_name="bdi",
    mcmc=False,
    tune=False,
    engine="arima",
    model_dir=None,
    data_path=None,
):
    """Train a model on the specified column."""
    if engine not in SUPPORTED_ENGINES:
        raise ValueError(
            f"Unsupported engine '{engine}'. Choose one of: {', '.join(SUPPORTED_ENGINES)}."
        )

    resolved_model_dir = MODEL_DIR if model_dir is None else model_dir
    resolved_data_path = DATA_PATH if data_path is None else data_path

    os.makedirs(resolved_model_dir, exist_ok=True)
    df = pd.read_csv(resolved_data_path)
    df["date"] = pd.to_datetime(df["date"])

    if col_name not in df.columns:
        print(f"   [SKIP] Column '{col_name}' not found in data.")
        return None

    df = df.sort_values("date").reset_index(drop=True)
    data_end = df["date"].max()
    if pd.isna(data_end):
        raise ValueError("Training data must contain at least one valid date.")

    if engine == "arima":
        # ARIMA follows the Stage 2 expanding-history protocol: evaluate on the
        # full clean series through the holdout cutoff, then refit on all rows.
        evaluation_df = df
        training_window_start = df["date"].min()
    else:
        # Prophet keeps its explicit 3-year calendar training window.
        training_window_start = data_end - pd.DateOffset(years=TRAINING_WINDOW_YEARS)
        evaluation_df = df.loc[
            (df["date"] >= training_window_start) & (df["date"] <= data_end)
        ].reset_index(drop=True)

    if len(evaluation_df) <= HOLDOUT_TRADING_DAYS:
        raise ValueError(
            f"Need more than {HOLDOUT_TRADING_DAYS} rows in the training window "
            "for holdout evaluation."
        )

    # The final observed trading rows remain completely unseen during fitting/tuning.
    train_df = evaluation_df.iloc[:-HOLDOUT_TRADING_DAYS].reset_index(drop=True)
    test_df = evaluation_df.iloc[-HOLDOUT_TRADING_DAYS:].reset_index(drop=True)

    model_path = os.path.join(resolved_model_dir, f"model_{col_name}.pkl")

    if engine == "arima":
        evaluation_model = ARIMAModelAdapter().fit(_adapter_frame(train_df, col_name))
        cps = None
    else:
        cps = 0.1
        if tune:
            cps = tune_prophet(train_df, col_name)
        evaluation_model = train_prophet(train_df, col_name, model_path, mcmc=mcmc, cps=cps)

    evaluation = evaluate_holdout(evaluation_model, engine, train_df, test_df, col_name)

    # Preserve the fixed-origin evaluation above, then fit the production model
    # on every row in the engine's final-fit window so serving starts after data_end.
    print("   [INFO] Refitting production model on the full training window...")
    if engine == "arima":
        final_model = ARIMAModelAdapter().fit(_adapter_frame(df, col_name))
        selected_order = [int(value) for value in final_model._selected_order]
        _atomic_pickle_dump(
            {
                "type": "arima",
                "model": final_model,
                "last_date": df["date"].iloc[-1],
                "selected_order": selected_order,
            },
            model_path,
        )
        print(f"   [OK] ARIMA model saved to {model_path}")
    else:
        final_model = train_prophet(evaluation_df, col_name, model_path, mcmc=mcmc, cps=cps)
        selected_order = None

    final_fit_df = df if engine == "arima" else evaluation_df
    metadata = {
        "train_start": train_df["date"].min().strftime("%Y-%m-%d"),
        "train_end": train_df["date"].max().strftime("%Y-%m-%d"),
        "row_count": len(evaluation_df),
        "engine": engine,
        "selected_order": selected_order,
        "interval_width": ARIMA_INTERVAL_WIDTH if engine == "arima" else PROPHET_INTERVAL_WIDTH,
        "benchmark_reference": BENCHMARK_REFERENCE,
        "training_window_start": training_window_start.strftime("%Y-%m-%d"),
        "data_end": data_end.strftime("%Y-%m-%d"),
        "final_fit_start": final_fit_df["date"].min().strftime("%Y-%m-%d"),
        "final_fit_end": final_fit_df["date"].max().strftime("%Y-%m-%d"),
        "evaluation": evaluation,
    }
    meta_path = os.path.join(
        resolved_model_dir, f"model_{col_name}.meta.json"
    )
    _atomic_json_dump(metadata, meta_path)

    print(f"   [OK] Training metadata saved to {meta_path}")
    return final_model


def main(argv=None):
    parser = argparse.ArgumentParser(description="Train forecasting model")
    parser.add_argument(
        "--engine",
        choices=SUPPORTED_ENGINES,
        default="arima",
        help="Forecast engine: ARIMA (default) or explicit Prophet opt-in",
    )
    parser.add_argument("--mcmc", action="store_true", help="Enable full Bayesian (MCMC) posterior sampling (slower)")
    parser.add_argument("--tune", action="store_true", help="Run automated hyperparameter search for changepoint_prior_scale")
    args = parser.parse_args(argv)

    print(f"Loading data from {DATA_PATH}")
    df = pd.read_csv(DATA_PATH)
    df["date"] = pd.to_datetime(df["date"])
    print(f"   {len(df)} rows, columns: {list(df.columns)}")
    print(f"   Date range: {df['date'].min()} to {df['date'].max()}")

    # Always train on BDI
    print(f"\nTraining BDI model with engine={args.engine}...")
    train("bdi", mcmc=args.mcmc, tune=args.tune, engine=args.engine)

    # Clean up stale sub-index models if columns are absent in the real composite dataset
    sub_indices = ["bci", "bpi", "bsi", "bhsi"]
    for idx in sub_indices:
        if idx in df.columns:
            print(f"\nTraining {idx.upper()} model...")
            train(idx, mcmc=args.mcmc, tune=args.tune, engine=args.engine)
        else:
            stale_pkl = os.path.join(MODEL_DIR, f"model_{idx}.pkl")
            if os.path.exists(stale_pkl):
                try:
                    os.remove(stale_pkl)
                    print(f"   [CLEANUP] Removed stale model: model_{idx}.pkl")
                except Exception:
                    pass
            print(f"   [INFO] Sub-index '{idx}' column not present in dataset; skipping (composite BDI only).")

    print("\n[DONE] Model training complete.")
    print(f"   Engine used: {args.engine}")


if __name__ == "__main__":
    main()
