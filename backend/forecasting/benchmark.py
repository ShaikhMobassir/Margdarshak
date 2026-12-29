"""Walk-forward evaluation harness and naive persistence baseline."""

import argparse
import json
import math
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path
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

DEFAULT_HORIZONS = (5, 10, 20, 45, 60, 90)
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
    horizons=DEFAULT_HORIZONS,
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
    horizons=DEFAULT_HORIZONS,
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
        "lightgbm": lambda: LightGBMQuantileAdapter(
            max_horizon=DEFAULT_HORIZONS[-1]
        ),
    }


def run_benchmark(
    df,
    model_factories=None,
    horizons=DEFAULT_HORIZONS,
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

    naive_mae_by_horizon = _naive_mae_by_horizon(results)
    if naive_mae_by_horizon is not None:
        for model_result in results.values():
            model_result["aggregated"] = _with_relative_mae(
                model_result["aggregated"], naive_mae_by_horizon
            )
    return results


def _naive_mae_by_horizon(results):
    if "naive" not in results:
        return None
    naive_aggregated = results["naive"]["aggregated"]
    return {
        int(horizon): float(model_mae)
        for horizon, model_mae in zip(
            naive_aggregated["horizon"], naive_aggregated["mae"]
        )
    }


def _with_relative_mae(aggregated, naive_mae_by_horizon):
    frame = aggregated.copy()
    frame = frame.drop(columns=["rel_mae_vs_naive"], errors="ignore")
    relative = []
    for horizon, model_mae in zip(frame["horizon"], frame["mae"]):
        naive_mae = naive_mae_by_horizon.get(int(horizon))
        model_mae = float(model_mae)
        if (
            naive_mae is None
            or not math.isfinite(naive_mae)
            or naive_mae == 0
            or not math.isfinite(model_mae)
        ):
            relative.append(float("nan"))
        else:
            relative.append(model_mae / naive_mae)
    insert_at = (
        frame.columns.get_loc("mase") + 1
        if "mase" in frame.columns
        else len(frame.columns)
    )
    frame.insert(insert_at, "rel_mae_vs_naive", relative)
    return frame


def _comparison_table(results):
    naive_mae_by_horizon = _naive_mae_by_horizon(results)
    frames = []
    for model_name, result in results.items():
        aggregated = result["aggregated"].copy()
        if naive_mae_by_horizon is not None:
            aggregated = _with_relative_mae(aggregated, naive_mae_by_horizon)
        else:
            aggregated = aggregated.drop(
                columns=["rel_mae_vs_naive"], errors="ignore"
            )
        aggregated.insert(0, "model", model_name)
        aggregated["runtime_seconds"] = float(result["runtime_seconds"])
        frames.append(aggregated)
    return pd.concat(frames, ignore_index=True)


def _iso_date(value):
    if value is None or value is pd.NaT or value is pd.NA:
        return None
    if isinstance(value, str):
        return value
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        return None
    if timestamp.tzinfo is not None:
        return timestamp.isoformat()
    if timestamp == timestamp.normalize():
        return timestamp.date().isoformat()
    return timestamp.isoformat()


def _json_ready(value):
    if value is None or value is pd.NaT or value is pd.NA:
        return None
    if isinstance(
        value, (pd.Timestamp, np.datetime64, datetime, date)
    ):
        return _iso_date(value)
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    if isinstance(value, str):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _records(frame):
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return []
    return _json_ready(frame.to_dict(orient="records"))


def _report_context(benchmark_results, metadata):
    if not isinstance(benchmark_results, Mapping) or not benchmark_results:
        raise ValueError("benchmark_results must be a non-empty mapping.")
    metadata = dict(metadata) if isinstance(metadata, Mapping) else {}

    first_per_split = None
    max_rows = 0
    min_train_start = None
    max_test_end = None
    for result in benchmark_results.values():
        if not isinstance(result, Mapping):
            raise TypeError("Each benchmark result must be a mapping.")
        per_split = result.get("per_split")
        if not isinstance(per_split, pd.DataFrame) or per_split.empty:
            continue
        if first_per_split is None:
            first_per_split = per_split
        if "train_rows" in per_split.columns and "test_rows" in per_split.columns:
            row_total = int(
                (per_split["train_rows"] + per_split["test_rows"]).max()
            )
            max_rows = max(max_rows, row_total)
        if "train_start" in per_split.columns:
            for value in per_split["train_start"]:
                timestamp = pd.Timestamp(value)
                if pd.isna(timestamp):
                    continue
                if min_train_start is None or timestamp < min_train_start:
                    min_train_start = timestamp
        if "test_end" in per_split.columns:
            for value in per_split["test_end"]:
                timestamp = pd.Timestamp(value)
                if pd.isna(timestamp):
                    continue
                if max_test_end is None or timestamp > max_test_end:
                    max_test_end = timestamp

    protocol_metadata = metadata.get("protocol")
    if not isinstance(protocol_metadata, Mapping):
        protocol_metadata = {}

    horizons = []
    origins = []
    cutoffs = {
        "train_start": None,
        "train_end": None,
        "h45_test_start": None,
        "h45_test_end": None,
        "max_horizon_test_start": None,
        "max_horizon_test_end": None,
    }
    if first_per_split is not None and "horizon" in first_per_split.columns:
        horizons = sorted({int(value) for value in first_per_split["horizon"]})
    elif protocol_metadata.get("horizons"):
        horizons = sorted(int(value) for value in protocol_metadata["horizons"])

    if first_per_split is not None and horizons:
        max_horizon = max(horizons)
        origin_rows = first_per_split.loc[
            first_per_split["horizon"] == max_horizon
        ].copy()
        if "split" in origin_rows.columns:
            origin_rows = origin_rows.sort_values("split").drop_duplicates(
                subset=["split"]
            )
        else:
            origin_rows = origin_rows.sort_values("test_start")
        for fallback_split, (_, row) in enumerate(origin_rows.iterrows(), start=1):
            split_number = (
                int(row["split"])
                if "split" in origin_rows.columns
                else fallback_split
            )
            origins.append(
                {
                    "split": split_number,
                    "train_start": _iso_date(row["train_start"]),
                    "train_end": _iso_date(row["train_end"]),
                    "max_horizon_test_start": _iso_date(row["test_start"]),
                    "max_horizon_test_end": _iso_date(row["test_end"]),
                }
            )
        if origins:
            cutoffs.update(
                {
                    "train_start": min(
                        origin["train_start"] for origin in origins
                    ),
                    "train_end": max(
                        origin["train_end"] for origin in origins
                    ),
                    "max_horizon_test_start": min(
                        origin["max_horizon_test_start"] for origin in origins
                    ),
                    "max_horizon_test_end": max(
                        origin["max_horizon_test_end"] for origin in origins
                    ),
                }
            )
            if 45 in horizons:
                h45_rows = first_per_split.loc[
                    first_per_split["horizon"] == 45
                ]
                if not h45_rows.empty:
                    cutoffs["h45_test_start"] = _iso_date(
                        h45_rows["test_start"].min()
                    )
                    cutoffs["h45_test_end"] = _iso_date(
                        h45_rows["test_end"].max()
                    )

    dataset_metadata = metadata.get("dataset")
    if not isinstance(dataset_metadata, Mapping):
        dataset_metadata = {}
    dataset = {
        "row_count": (
            int(max_rows)
            if max_rows
            else (
                int(dataset_metadata["row_count"])
                if dataset_metadata.get("row_count") is not None
                else None
            )
        ),
        "start": (
            _iso_date(min_train_start)
            if min_train_start is not None
            else _iso_date(dataset_metadata.get("start"))
        ),
        "end": (
            _iso_date(max_test_end)
            if max_test_end is not None
            else _iso_date(dataset_metadata.get("end"))
        ),
    }
    return {
        "metadata": metadata,
        "dataset": dataset,
        "cutoffs": cutoffs,
        "origins": origins,
        "horizons": horizons,
    }


def save_benchmark_json(benchmark_results, output_path, metadata):
    context = _report_context(benchmark_results, metadata)
    comparison = _comparison_table(benchmark_results)
    runtimes = {}
    per_split_payload = {}
    for model_name, result in benchmark_results.items():
        runtime_seconds = result.get("runtime_seconds")
        if runtime_seconds is None:
            raise ValueError(
                f"Benchmark result for {model_name} is missing runtime_seconds."
            )
        runtimes[str(model_name)] = float(runtime_seconds)
        per_split_payload[str(model_name)] = _records(result.get("per_split"))
    payload = {
        "metadata": context["metadata"],
        "dataset": context["dataset"],
        "cutoffs": context["cutoffs"],
        "origins": context["origins"],
        "runtimes": runtimes,
        "aggregated": _records(comparison),
        "per_split": per_split_payload,
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(_json_ready(payload), indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return output_path


_MODEL_DISPLAY_NAMES = {
    "naive": "Naive persistence",
    "ets": "ETS",
    "arima": "ARIMA",
    "prophet": "Prophet",
    "lightgbm": "LightGBM",
}


def _display_model_name(model_name):
    return _MODEL_DISPLAY_NAMES.get(model_name, model_name)


def _format_number(value, digits=3):
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(numeric):
        return "n/a"
    return f"{numeric:.{digits}f}"


def _format_percent(value, digits=1):
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if not math.isfinite(numeric):
        return "n/a"
    return f"{numeric * 100:.{digits}f}%"


def _calibration_category(coverage):
    if coverage is None or not math.isfinite(coverage):
        return "unknown"
    deviation = coverage - 0.80
    if abs(deviation) <= 0.05:
        return "near"
    if deviation < 0:
        return "under"
    return "over"


def _calibration_label(category):
    return {
        "near": "near-80% calibration",
        "under": "under-coverage",
        "over": "over-coverage",
        "unknown": "coverage unavailable",
    }[category]


def render_benchmark_markdown(benchmark_results, metadata):
    context = _report_context(benchmark_results, metadata)
    comparison = _comparison_table(benchmark_results)
    metadata = context["metadata"]
    dataset = context["dataset"]
    cutoffs = context["cutoffs"]
    origins = context["origins"]
    horizons = context["horizons"]
    protocol_metadata = metadata.get("protocol")
    if not isinstance(protocol_metadata, Mapping):
        protocol_metadata = {}

    lines = ["# Stage 2 Walk-Forward Benchmark Report", ""]
    data_path = metadata.get("data_path", "n/a")
    lines.append(f"- **Data:** `{data_path}`")
    lines.append(f"- **Dataset rows:** {dataset['row_count']}")
    lines.append(
        f"- **Dataset bounds:** {dataset['start']} to {dataset['end']}"
    )
    if metadata.get("generated_at") is not None:
        lines.append(
            f"- **Generated at:** {_json_ready(metadata.get('generated_at'))}"
        )
    lines.append("")

    horizon_text = ", ".join(str(horizon) for horizon in horizons) or "n/a"
    lines.append("## Benchmark Protocol")
    lines.append("")
    lines.append(
        f"- **Shared origins:** {len(origins)} shared origins; every model is "
        "fit once per origin on the identical training window, predicts the "
        "maximum horizon once, and is scored on identical slices."
    )
    lines.append(f"- **Horizons:** h={horizon_text} trading days.")
    config_bits = []
    step = protocol_metadata.get(
        "step", protocol_metadata.get("step_days")
    )
    if step is not None:
        config_bits.append(f"step={step}")
    if protocol_metadata.get("min_train_rows") is not None:
        config_bits.append(
            f"min_train_rows={protocol_metadata['min_train_rows']}"
        )
    if protocol_metadata.get("n_splits") is not None:
        config_bits.append(f"n_splits={protocol_metadata['n_splits']}")
    if config_bits:
        lines.append(f"- **Configuration:** {', '.join(config_bits)}.")
    display_horizon = horizons[-1] if horizons else 45
    if display_horizon == 45:
        display_test_start = cutoffs["h45_test_start"]
        display_test_end = cutoffs["h45_test_end"]
    else:
        display_test_start = cutoffs["max_horizon_test_start"]
        display_test_end = cutoffs["max_horizon_test_end"]
    lines.append(
        f"- **Cutoff span:** first training start {cutoffs['train_start']}; "
        f"latest training cutoff {cutoffs['train_end']}; h={display_horizon} "
        f"test windows span {display_test_start} to {display_test_end}."
    )
    lines.append(
        "- **Zero-leakage guarantees:** models fit only on rows up to each "
        "origin's cutoff and on copies of the training frame; every "
        "prediction date is strictly after the cutoff; post-cutoff targets "
        "never enter training or fitting; all models share identical origin "
        "cutoffs and test windows."
    )
    lines.append("")

    lines.append("## Model Comparison")
    lines.append("")
    lines.append(
        "| Model | Horizon | MAE | RMSE | MAPE % | MASE | "
        "Rel MAE vs Naive | 80% PI Coverage | Mean PI Width | Runtime (s) |"
    )
    lines.append(
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    for _, row in comparison.iterrows():
        lines.append(
            "| {model} | {horizon} | {mae} | {rmse} | {mape} | {mase} | "
            "{rel} | {coverage} | {width} | {runtime} |".format(
                model=row["model"],
                horizon=int(row["horizon"]),
                mae=_format_number(row["mae"]),
                rmse=_format_number(row["rmse"]),
                mape=_format_number(row["mape"], 2),
                mase=_format_number(row["mase"]),
                rel=_format_number(row.get("rel_mae_vs_naive")),
                coverage=_format_percent(row["interval_coverage"]),
                width=_format_number(row["interval_mean_width"]),
                runtime=_format_number(row["runtime_seconds"]),
            )
        )
    lines.append("")

    model_names = set(comparison["model"].astype(str))
    if {"arima", "naive"}.issubset(model_names):
        naive_by_horizon = {
            int(row["horizon"]): row
            for _, row in comparison.loc[
                comparison["model"] == "naive"
            ].iterrows()
        }
        arima_wins = []
        arima_losses = []
        arima_ties = []
        arima_rows = comparison.loc[
            comparison["model"] == "arima"
        ].sort_values("horizon")
        for _, arima_row in arima_rows.iterrows():
            horizon = int(arima_row["horizon"])
            if horizon not in naive_by_horizon:
                continue
            naive_row = naive_by_horizon[horizon]
            rel_mae = arima_row.get("rel_mae_vs_naive")
            if rel_mae is None or pd.isna(rel_mae):
                naive_mae = float(naive_row["mae"])
                rel_mae = (
                    float(arima_row["mae"]) / naive_mae
                    if naive_mae != 0
                    else float("nan")
                )
            detail = (
                f"h={horizon} (Rel MAE {_format_number(float(rel_mae))}; "
                f"ARIMA MAE {_format_number(arima_row['mae'])} vs Naive MAE "
                f"{_format_number(naive_row['mae'])})"
            )
            if not math.isfinite(float(rel_mae)):
                arima_ties.append(detail)
            elif float(rel_mae) < 1.0:
                arima_wins.append(detail)
            elif float(rel_mae) > 1.0:
                arima_losses.append(detail)
            else:
                arima_ties.append(detail)
        lines.append("## ARIMA vs Naive Transparency")
        lines.append("")
        lines.append(
            "- **ARIMA beats Naive:** "
            + (", ".join(arima_wins) if arima_wins else "None")
        )
        lines.append(
            "- **ARIMA loses to Naive:** "
            + (", ".join(arima_losses) if arima_losses else "None")
        )
        lines.append(
            "- **ARIMA ties Naive:** "
            + (", ".join(arima_ties) if arima_ties else "None")
        )
        lines.append("")

    lines.append("## Point-Accuracy Winners by Horizon")
    lines.append("")
    winners_by_horizon = {}
    for horizon in horizons:
        horizon_rows = comparison.loc[
            comparison["horizon"] == horizon
        ].copy()
        if horizon_rows.empty:
            continue
        min_mae = float(horizon_rows["mae"].min())
        winning_rows = horizon_rows.loc[
            np.isclose(horizon_rows["mae"], min_mae, rtol=0.0, atol=1e-12)
        ]
        winner_names = winning_rows["model"].tolist()
        winners_by_horizon[horizon] = winner_names
        winner_row = winning_rows.iloc[0]
        details = [f"MAE {_format_number(winner_row['mae'])}"]
        if "rel_mae_vs_naive" in winner_row.index:
            details.append(
                "Rel MAE vs Naive "
                + _format_number(winner_row["rel_mae_vs_naive"])
            )
        details.append(f"MAPE {_format_number(winner_row['mape'], 2)}%")
        details.append(f"MASE {_format_number(winner_row['mase'])}")
        names = ", ".join(f"**{name}**" for name in winner_names)
        lines.append(f"- **h={horizon}:** {names} ({'; '.join(details)}).")
    lines.append("")

    stats = {}
    for model_name in benchmark_results:
        model_rows = comparison.loc[comparison["model"] == model_name]
        coverages = [
            float(value)
            for value in model_rows["interval_coverage"]
            if math.isfinite(float(value))
        ]
        widths = [
            float(value)
            for value in model_rows["interval_mean_width"]
            if math.isfinite(float(value))
        ]
        rel_values = []
        if "rel_mae_vs_naive" in model_rows.columns:
            rel_values = [
                float(value)
                for value in model_rows["rel_mae_vs_naive"]
                if value is not None
                and not pd.isna(value)
                and math.isfinite(float(value))
            ]
        mase_values = [
            float(value)
            for value in model_rows["mase"]
            if math.isfinite(float(value))
        ]
        mean_coverage = (
            float(np.mean(coverages)) if coverages else float("nan")
        )
        stats[model_name] = {
            "mean_coverage": mean_coverage,
            "mean_width": float(np.mean(widths)) if widths else float("nan"),
            "mean_rel_mae": (
                float(np.mean(rel_values))
                if rel_values
                else float("nan")
            ),
            "mean_mase": (
                float(np.mean(mase_values)) if mase_values else float("nan")
            ),
            "runtime": float(benchmark_results[model_name]["runtime_seconds"]),
            "category": _calibration_category(mean_coverage),
        }

    lines.append("## 80% Interval Calibration")
    lines.append("")
    lines.append(
        "| Model | Mean 80% PI Coverage | Deviation vs 80% | Calibration | "
        "Mean PI Width |"
    )
    lines.append("| --- | ---: | ---: | --- | ---: |")
    for model_name, stat in stats.items():
        coverage = stat["mean_coverage"]
        deviation = (
            f"{(coverage - 0.80) * 100:+.1f} pp"
            if math.isfinite(coverage)
            else "n/a"
        )
        lines.append(
            f"| {model_name} | {_format_percent(coverage)} | {deviation} | "
            f"{_calibration_label(stat['category'])} | "
            f"{_format_number(stat['mean_width'])} |"
        )
    lines.append("")
    for model_name, stat in stats.items():
        lines.append(
            f"- **{_display_model_name(model_name)} (`{model_name}`):** mean "
            f"80% PI coverage {_format_percent(stat['mean_coverage'])} "
            f"({_calibration_label(stat['category'])}), mean PI width "
            f"{_format_number(stat['mean_width'])}."
        )
    lines.append("")

    def coverage_detail(model_name):
        stat = stats[model_name]
        label = _calibration_label(stat["category"])
        coverage = stat["mean_coverage"]
        if math.isfinite(coverage):
            deviation = (coverage - 0.80) * 100
            return (
                f"{label} (mean coverage {_format_percent(coverage)}, "
                f"{deviation:+.1f} pp vs 80%)"
            )
        return label

    if "arima" in stats:
        contrast_targets = [
            model_name
            for model_name in ("lightgbm", "ets")
            if model_name in stats
        ]
        if contrast_targets:
            others = " and ".join(
                f"{_display_model_name(model_name)}'s "
                + coverage_detail(model_name)
                for model_name in contrast_targets
            )
            lines.append(
                f"{_display_model_name('arima')} shows "
                f"{coverage_detail('arima')}, contrasting with {others}."
            )
            lines.append("")
    if stats:
        widest = max(stats, key=lambda name: stats[name]["mean_width"])
        narrowest = min(stats, key=lambda name: stats[name]["mean_width"])
        lines.append(
            f"Mean interval width ranges from "
            f"{_format_number(stats[narrowest]['mean_width'])} "
            f"({_display_model_name(narrowest)}) to "
            f"{_format_number(stats[widest]['mean_width'])} "
            f"({_display_model_name(widest)}); width alone does not "
            "establish calibration."
        )
        lines.append("")

    lines.append("## Recommendation for S2.5")
    lines.append("")
    lines.append(
        "Selection rule: prioritize 80% interval calibration (mean coverage "
        "within ±5 percentage points of 80%), then choose the lowest average "
        "relative MAE vs naive across horizons. If no model is calibrated, "
        "choose the lowest-error model and flag interval recalibration."
    )
    lines.append("")
    calibrated = [
        model_name
        for model_name, stat in stats.items()
        if stat["category"] == "near"
    ]
    candidates = calibrated if calibrated else list(stats)

    def selection_score(model_name):
        stat = stats[model_name]
        if math.isfinite(stat["mean_rel_mae"]):
            score = stat["mean_rel_mae"]
        elif math.isfinite(stat["mean_mase"]):
            score = stat["mean_mase"]
        else:
            score = float("inf")
        runtime = stat["runtime"] if math.isfinite(stat["runtime"]) else float("inf")
        return (score, runtime, model_name)

    selected = min(candidates, key=selection_score)
    selected_stat = stats[selected]
    reason_bits = [
        "Mean 80% PI coverage "
        + _format_percent(selected_stat["mean_coverage"])
        + f" ({_calibration_label(selected_stat['category'])})"
    ]
    if math.isfinite(selected_stat["mean_rel_mae"]):
        reason_bits.append(
            "average relative MAE vs naive "
            + _format_number(selected_stat["mean_rel_mae"])
        )
    elif math.isfinite(selected_stat["mean_mase"]):
        reason_bits.append(
            f"average MASE {_format_number(selected_stat['mean_mase'])}"
        )
    reason_bits.append(
        f"runtime {_format_number(selected_stat['runtime'])} s"
    )
    lines.append(
        f"**Recommended model: {_display_model_name(selected)} "
        f"(`{selected}`).** " + "; ".join(reason_bits) + "."
    )
    if not calibrated:
        lines.append("")
        lines.append(
            "No candidate falls within the ±5 pp 80% coverage band, so "
            "interval recalibration is required before S2.5 adoption."
        )
    accuracy_leaders = sorted(
        {
            name
            for names in winners_by_horizon.values()
            for name in names
            if name != selected and stats[name]["category"] != "near"
        }
    )
    if accuracy_leaders:
        lines.append("")
        leaders_text = ", ".join(
            _display_model_name(name) for name in accuracy_leaders
        )
        lines.append(
            f"Point-accuracy leaders at individual horizons ({leaders_text}) "
            "fall outside the ±5 pp calibration band and are not recommended "
            "as-is for S2.5; revisit only after interval recalibration."
        )
    fastest = min(
        stats,
        key=lambda name: (
            stats[name]["runtime"]
            if math.isfinite(stats[name]["runtime"])
            else float("inf")
        ),
    )
    if fastest != selected:
        lines.append("")
        lines.append(
            f"Runtime note: {_display_model_name(fastest)} is fastest at "
            f"{_format_number(stats[fastest]['runtime'])} s, while "
            f"{_display_model_name(selected)} runs in "
            f"{_format_number(selected_stat['runtime'])} s."
        )
    lines.append("")
    return "\n".join(lines)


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
        default="5,10,20,45,60,90",
        help="Comma-separated forecast horizons in trading days.",
    )
    parser.add_argument("--n-splits", type=int, default=8)
    parser.add_argument("--step", type=int, default=60)
    parser.add_argument("--min-train-rows", type=int, default=750)
    parser.add_argument("--step-days", type=int, default=None)
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path for the machine-readable benchmark JSON artifact.",
    )
    parser.add_argument(
        "--md-out",
        default=None,
        help="Optional path for the Markdown benchmark report.",
    )
    args = parser.parse_args(argv)

    horizons = tuple(
        int(part.strip()) for part in args.horizons.split(",") if part.strip()
    )
    df = load_bdi_series(args.data)
    metadata = {
        "data_path": str(args.data),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "row_count": int(len(df)),
            "start": df["ds"].iloc[0],
            "end": df["ds"].iloc[-1],
        },
        "protocol": {
            "horizons": list(horizons),
            "n_splits": int(args.n_splits),
            "step": int(args.step),
            "min_train_rows": int(args.min_train_rows),
            "step_days": args.step_days,
        },
    }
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

    if args.json_out:
        save_benchmark_json(results, args.json_out, metadata)
    if args.md_out:
        report = render_benchmark_markdown(results, metadata)
        md_path = Path(args.md_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(report, encoding="utf-8")
    return results


if __name__ == "__main__":
    main()
