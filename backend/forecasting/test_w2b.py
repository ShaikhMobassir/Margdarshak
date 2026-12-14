"""Regression tests for W2b model artifact storage and training entry point."""

import json
from pathlib import Path

import pandas as pd

from backend.forecasting import forecast, train, train_model, validate


def test_model_artifacts_use_project_artifacts_directory():
    expected = str(Path(__file__).resolve().parents[2] / "artifacts")
    assert train_model.MODEL_DIR == expected
    assert forecast.MODEL_DIR == expected
    assert validate.MODEL_DIR == expected


def test_training_writes_metadata_for_actual_training_rows(tmp_path, monkeypatch):
    data_path = tmp_path / "bdi_clean.csv"
    model_dir = tmp_path / "artifacts"
    dates = pd.date_range("2024-01-01", periods=35, freq="D")
    pd.DataFrame({"date": dates, "bdi": range(35)}).to_csv(data_path, index=False)

    monkeypatch.setattr(train_model, "DATA_PATH", str(data_path))
    monkeypatch.setattr(train_model, "MODEL_DIR", str(model_dir))
    monkeypatch.setattr(train_model, "USE_PROPHET", False)

    def fake_train_sarimax(df, col_name, model_path):
        with open(model_path, "wb") as model_file:
            model_file.write(b"model")
        return object()

    monkeypatch.setattr(train_model, "train_sarimax", fake_train_sarimax)
    train_model.train("bdi")

    assert (model_dir / "model_bdi.pkl").exists()
    with open(model_dir / "model_bdi.meta.json") as meta_file:
        metadata = json.load(meta_file)
    assert metadata == {
        "train_start": "2024-01-01",
        "train_end": "2024-01-05",
        "row_count": 5,
        "engine": "sarimax",
    }


def test_module_entry_point_uses_train_model_main():
    assert train.main is train_model.main
