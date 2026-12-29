"""S4.2 tests: freshness, honest market timing, and offline BDI refresh."""

import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.forecasting.forecast as forecast
from backend.rules.market_timing import find_optimal_entry_window


def _write_bdi_csv(path, rows):
    pd.DataFrame(rows, columns=["date", "bdi"]).to_csv(path, index=False)
    return path


def test_get_data_freshness_fresh_at_seven_days(tmp_path, monkeypatch):
    data_path = _write_bdi_csv(
        tmp_path / "bdi_clean.csv",
        [
            ("2026-12-21", 3100.0),
            ("2026-12-22", 3150.0),
        ],
    )
    monkeypatch.setattr(forecast, "DATA_PATH", str(data_path))

    freshness = forecast.get_data_freshness(as_of_date="2026-12-29")

    assert freshness == {
        "last_observation_date": "2026-12-22",
        "data_age_days": 7,
        "is_stale": False,
        "staleness_warning": None,
    }


def test_get_data_freshness_stale_after_seven_days(tmp_path, monkeypatch):
    data_path = _write_bdi_csv(
        tmp_path / "bdi_clean.csv",
        [("2026-12-21", 3100.0)],
    )
    monkeypatch.setattr(forecast, "DATA_PATH", str(data_path))

    freshness = forecast.get_data_freshness(as_of_date="2026-12-29")

    assert freshness["last_observation_date"] == "2026-12-21"
    assert freshness["data_age_days"] == 8
    assert freshness["is_stale"] is True
    assert isinstance(freshness["staleness_warning"], str)
    assert "2026-12-21" in freshness["staleness_warning"]


def _curve(values, start="2027-01-04", half_width=100.0):
    dates = pd.bdate_range(start, periods=len(values))
    return [
        {
            "ds": date.strftime("%Y-%m-%d"),
            "yhat": float(value),
            "yhat_lower": float(value - half_width),
            "yhat_upper": float(value + half_width),
        }
        for date, value in zip(dates, values)
    ]


def test_market_timing_stale_flag_returns_stale_data():
    forecast_data = _curve([1000.0 + 50.0 * i for i in range(30)])

    result = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        is_stale=True,
        last_observation_date="2026-09-01",
        as_of_date="2027-01-01",
    )

    assert result["verdict"] == "STALE_DATA"
    assert result["label"] == "HISTORICAL / STALE DATA"
    assert result["verdict_label"] == "HISTORICAL / STALE DATA"
    assert "2026-09-01" in result["reasoning"]
    assert "refresh" in result["reasoning"].lower()
    for key in (
        "recommended_window_start",
        "recommended_window_end",
        "window_start",
        "window_end",
        "expected_avg_rate",
        "expected_confidence",
        "pct_below_horizon_avg",
        "reasoning",
    ):
        assert key in result


def test_market_timing_past_forecast_window_returns_stale_data():
    forecast_data = [
        {
            "ds": date.strftime("%Y-%m-%d"),
            "yhat": 3000.0,
            "yhat_lower": 2900.0,
            "yhat_upper": 3100.0,
        }
        for date in pd.bdate_range("2026-09-02", periods=30)
    ]

    result = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        is_stale=False,
        last_observation_date="2026-09-01",
        as_of_date="2026-12-29",
    )

    assert result["verdict"] == "STALE_DATA"
    assert result["label"] == "HISTORICAL / STALE DATA"
    assert "refresh" in result["reasoning"].lower()


def test_market_timing_flat_curve_has_no_timing_edge():
    forecast_data = _curve([2000.0 + 0.5 * i for i in range(30)])

    result = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        as_of_date="2027-01-01",
    )

    assert result["verdict"] == "MONITOR"
    assert result["reason_code"] == "NO_TIMING_EDGE"
    assert result["label"] == "NO TIMING EDGE"
    assert "no statistically meaningful rate edge" in result["reasoning"].lower()
    assert "CHARTER NOW" not in result["verdict"]


def test_market_timing_rising_curve_charters_now():
    forecast_data = _curve([1000.0 + 50.0 * i for i in range(30)])

    result = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        as_of_date="2027-01-01",
    )

    assert result["verdict"] == "CHARTER NOW"


def test_market_timing_dipping_curve_waits_for_window():
    forecast_data = _curve([3000.0 - 50.0 * i for i in range(30)])

    result = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        as_of_date="2027-01-01",
    )

    assert result["verdict"] == "WAIT FOR WINDOW"


def test_refresh_bdi_from_csv_merges_dedupes_and_retrains(tmp_path, monkeypatch):
    import data.refresh_bdi as refresh_bdi

    processed_path = _write_bdi_csv(
        tmp_path / "bdi_clean.csv",
        [
            ("2026-08-31", 3100.0),
            ("2026-09-01", 3150.0),
        ],
    )
    incoming_path = tmp_path / "bdi_download.csv"
    pd.DataFrame(
        {
            "Date": [
                "2026-09-01",
                "2026-09-02",
                "04-09-2026",
            ],
            "Close": ["3,200.0", "3210.0", "3190.0"],
        }
    ).to_csv(incoming_path, index=False)
    model_dir = tmp_path / "artifacts"
    calls = []

    def fake_train(processed, model_dir_arg):
        calls.append((Path(processed), Path(model_dir_arg)))
        model_dir_arg.mkdir(parents=True, exist_ok=True)
        (model_dir_arg / "model_bdi.pkl").write_bytes(b"stub-model")

    monkeypatch.setattr(refresh_bdi, "_train_bdi_model", fake_train)

    exit_code = refresh_bdi.main(
        [
            "--from-csv",
            str(incoming_path),
            "--processed-path",
            str(processed_path),
            "--model-dir",
            str(model_dir),
        ]
    )

    assert exit_code in (0, None)
    merged = pd.read_csv(processed_path)
    assert merged["date"].tolist() == [
        "2026-08-31",
        "2026-09-01",
        "2026-09-02",
        "2026-09-04",
    ]
    assert merged["bdi"].tolist() == [3100.0, 3200.0, 3210.0, 3190.0]
    assert len(calls) == 1
    assert calls[0] == (processed_path, model_dir)
    assert (model_dir / "model_bdi.pkl").read_bytes() == b"stub-model"


@pytest.mark.parametrize(
    "bad_row",
    [
        ("2026-09-03", "0"),
        ("2026-09-03", "-5"),
        ("not-a-date", "3000"),
        ("2026-09-03", "nan"),
        ("2026-09-03", "inf"),
    ],
)
def test_refresh_bdi_rejects_invalid_data_without_touching_files(
    tmp_path, monkeypatch, bad_row
):
    import data.refresh_bdi as refresh_bdi

    processed_path = _write_bdi_csv(
        tmp_path / "bdi_clean.csv",
        [("2026-09-01", 3150.0)],
    )
    original_bytes = processed_path.read_bytes()
    incoming_path = tmp_path / "bad_download.csv"
    pd.DataFrame(
        {"Date": [bad_row[0]], "Price": [bad_row[1]]}
    ).to_csv(incoming_path, index=False)
    model_dir = tmp_path / "artifacts"

    def fail_if_trained(*args, **kwargs):
        raise AssertionError("trainer must not run for invalid input")

    monkeypatch.setattr(refresh_bdi, "_train_bdi_model", fail_if_trained)

    with pytest.raises(ValueError):
        refresh_bdi.refresh_from_csv(
            incoming_path,
            processed_path=processed_path,
            model_dir=model_dir,
        )

    assert processed_path.read_bytes() == original_bytes
    assert not model_dir.exists()
