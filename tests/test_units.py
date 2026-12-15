"""Unit-boundary regressions for charter rates and forecast indices."""

import ast
from pathlib import Path
import sys

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import backend.forecasting.forecast as forecast


def test_recommender_has_no_magnitude_based_rate_scaling():
    """USD/day rates must never be rescaled based on their magnitude."""
    path = PROJECT_ROOT / "backend" / "vessel_recommender" / "recommend.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def contains_rate_name(node):
        return any(
            (
                isinstance(child, ast.Name)
                and "rate" in child.id.casefold()
            )
            or (
                isinstance(child, ast.Attribute)
                and "rate" in child.attr.casefold()
            )
            for child in ast.walk(node)
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            assert not any(
                isinstance(operator, ast.Lt)
                and isinstance(comparator, ast.Constant)
                and comparator.value == 1000
                and contains_rate_name(node.left)
                for operator, comparator in zip(node.ops, node.comparators)
            ), "USD/day rates must not be classified by comparison with 1000"

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            assert not (
                contains_rate_name(node)
                and any(
                    isinstance(child, ast.Constant) and child.value == 1000
                    for child in (node.left, node.right)
                )
            ), "USD/day rates must not be multiplied by 1000"


def test_missing_class_model_does_not_derive_from_bdi(monkeypatch, tmp_path):
    """A missing class model must not fabricate a scaled BDI sub-index."""
    monkeypatch.setattr(forecast, "MODEL_DIR", str(tmp_path))
    real_get_forecast = forecast.get_forecast
    bdi_calls = []

    def get_forecast_with_bdi_stub(vessel_class="bdi", horizon_days=90):
        if vessel_class.lower() == "bdi":
            bdi_calls.append((vessel_class, horizon_days))
            return [{
                "ds": "2026-01-01",
                "yhat": 2000.0,
                "yhat_lower": 1800.0,
                "yhat_upper": 2200.0,
            }]
        return real_get_forecast(vessel_class, horizon_days)

    monkeypatch.setattr(forecast, "get_forecast", get_forecast_with_bdi_stub)

    with pytest.raises(FileNotFoundError):
        forecast.get_forecast("capesize", horizon_days=1)

    assert bdi_calls == []
