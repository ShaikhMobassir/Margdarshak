import io
import json
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.forecasting import forecast, train_model
from data import refresh_bdi


def _write_bdi_csv(path, last_date):
    pd.DataFrame({"date": [last_date], "bdi": [1000.0]}).to_csv(path, index=False)


def _write_meta(model_dir, payload):
    os.makedirs(model_dir, exist_ok=True)
    path = os.path.join(model_dir, "model_bdi.meta.json")
    with open(path, "w") as handle:
        if isinstance(payload, str):
            handle.write(payload)
        else:
            json.dump(payload, handle)
    return path


def _setup_dirs(tmp_path, monkeypatch):
    model_dir = tmp_path / "artifacts"
    model_dir.mkdir()
    data_path = tmp_path / "bdi_clean.csv"
    monkeypatch.setattr(forecast, "MODEL_DIR", str(model_dir))
    monkeypatch.setattr(forecast, "DATA_PATH", str(data_path))
    return model_dir, data_path


def _fake_trainer(calls):
    def _train(col_name="bdi", **kwargs):
        calls.append((col_name, kwargs))
        os.makedirs(kwargs["model_dir"], exist_ok=True)
        model_path = os.path.join(kwargs["model_dir"], f"model_{col_name}.pkl")
        with open(model_path, "wb") as handle:
            handle.write(b"retrained")
        meta_path = os.path.join(
            kwargs["model_dir"], f"model_{col_name}.meta.json"
        )
        with open(meta_path, "w") as handle:
            json.dump({"train_end": "2026-01-15"}, handle)
        return None

    return _train


def test_get_data_freshness_uses_older_model_train_end(tmp_path, monkeypatch):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-10")
    _write_meta(model_dir, {"train_end": "2025-12-20"})

    result = forecast.get_data_freshness(
        as_of_date="2026-01-12", data_path=str(data_path)
    )

    assert result["last_observation_date"] == "2026-01-10"
    assert result["model_train_end"] == "2025-12-20"
    assert result["data_age_days"] == 23
    assert result["is_stale"] is True
    assert result["staleness_warning"] is not None


def test_get_data_freshness_fresh_when_csv_and_model_recent(tmp_path, monkeypatch):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-10")
    _write_meta(model_dir, {"train_end": "2026-01-08"})

    result = forecast.get_data_freshness(
        as_of_date="2026-01-10", data_path=str(data_path)
    )

    assert result["model_train_end"] == "2026-01-08"
    assert result["data_age_days"] == 2
    assert result["is_stale"] is False
    assert result["staleness_warning"] is None


def test_get_data_freshness_uses_full_fit_end_over_holdout_train_end(
    tmp_path, monkeypatch
):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-09-01")
    _write_meta(
        model_dir,
        {
            "train_end": "2026-06-29",
            "final_fit_end": "2026-09-01",
            "data_end": "2026-09-01",
        },
    )

    result = forecast.get_data_freshness(
        as_of_date="2026-09-02", data_path=str(data_path)
    )

    assert result["is_stale"] is False
    assert result["data_age_days"] == 1
    assert result["model_train_end"] == "2026-09-01"


def test_get_data_freshness_without_metadata_uses_csv_date(tmp_path, monkeypatch):
    _, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-10")

    result = forecast.get_data_freshness(
        as_of_date="2026-01-12", data_path=str(data_path)
    )

    assert result["model_train_end"] is None
    assert result["data_age_days"] == 2
    assert result["is_stale"] is False


def test_ensure_model_artifact_retrains_when_metadata_missing(tmp_path, monkeypatch):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-15")
    (model_dir / "model_bdi.pkl").write_bytes(b"old")
    calls = []
    monkeypatch.setattr(train_model, "train", _fake_trainer(calls))

    result = forecast.ensure_model_artifact("bdi")

    assert result == str(model_dir / "model_bdi.pkl")
    assert len(calls) == 1


@pytest.mark.parametrize("payload", ["{not json", {"train_end": "not-a-date"}, {}])
def test_ensure_model_artifact_retrains_when_metadata_unreadable(
    tmp_path, monkeypatch, payload
):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-15")
    (model_dir / "model_bdi.pkl").write_bytes(b"old")
    _write_meta(model_dir, payload)
    calls = []
    monkeypatch.setattr(train_model, "train", _fake_trainer(calls))

    forecast.ensure_model_artifact("bdi")

    assert len(calls) == 1


def test_ensure_model_artifact_retrains_when_csv_newer_than_train_end(
    tmp_path, monkeypatch
):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-16")
    (model_dir / "model_bdi.pkl").write_bytes(b"old")
    _write_meta(model_dir, {"train_end": "2026-01-15"})
    calls = []
    monkeypatch.setattr(train_model, "train", _fake_trainer(calls))

    forecast.ensure_model_artifact("bdi")

    assert len(calls) == 1


def test_ensure_model_artifact_keeps_model_when_up_to_date(tmp_path, monkeypatch):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-15")
    pkl = model_dir / "model_bdi.pkl"
    pkl.write_bytes(b"fresh")
    _write_meta(model_dir, {"train_end": "2026-01-15"})

    def _unexpected_train(*args, **kwargs):
        raise AssertionError("should not retrain an up-to-date model")

    monkeypatch.setattr(train_model, "train", _unexpected_train)

    assert forecast.ensure_model_artifact("bdi") == str(pkl)


def test_ensure_model_artifact_accepts_legacy_last_date_metadata(
    tmp_path, monkeypatch
):
    model_dir, data_path = _setup_dirs(tmp_path, monkeypatch)
    _write_bdi_csv(data_path, "2026-01-15")
    pkl = model_dir / "model_bdi.pkl"
    pkl.write_bytes(b"fresh")
    _write_meta(model_dir, {"last_date": "2026-01-15"})

    def _unexpected_train(*args, **kwargs):
        raise AssertionError("should not retrain an up-to-date model")

    monkeypatch.setattr(train_model, "train", _unexpected_train)

    assert forecast.ensure_model_artifact("bdi") == str(pkl)


def test_refresh_bdi_parses_iso_dates_first():
    frame = refresh_bdi._parse_bdi_csv(
        io.StringIO("date,bdi\n2026-03-02,1000\n")
    )
    assert list(frame["date"]) == [pd.Timestamp("2026-03-02")]


def test_refresh_bdi_preserves_dayfirst_dates_when_disambiguated():
    frame = refresh_bdi._parse_bdi_csv(
        io.StringIO("date,bdi\n13/01/2026,1000\n02/03/2026,1001\n")
    )
    assert list(frame["date"]) == [
        pd.Timestamp("2026-01-13"),
        pd.Timestamp("2026-03-02"),
    ]


def test_refresh_bdi_does_not_swap_us_dates_when_disambiguated():
    frame = refresh_bdi._parse_bdi_csv(
        io.StringIO("date,bdi\n01/15/2026,1000\n01/02/2026,1001\n")
    )
    assert list(frame["date"]) == [
        pd.Timestamp("2026-01-15"),
        pd.Timestamp("2026-01-02"),
    ]


def test_refresh_bdi_rejects_mixed_ambiguous_date_formats():
    with pytest.raises(ValueError, match="(?i)ambiguous"):
        refresh_bdi._parse_bdi_csv(
            io.StringIO("date,bdi\n13/01/2026,1000\n01/15/2026,1001\n")
        )


def test_refresh_bdi_defaults_ambiguous_dates_to_dayfirst():
    frame = refresh_bdi._parse_bdi_csv(
        io.StringIO("date,bdi\n02/03/2026,1000\n")
    )
    assert list(frame["date"]) == [pd.Timestamp("2026-03-02")]
