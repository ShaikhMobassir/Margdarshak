"""Regression tests for PR 5 UI accuracy fixes."""

from pathlib import Path
import sys

import pytest
from streamlit.testing.v1 import AppTest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.service import recommend_voyage
import frontend.streamlit_app as streamlit_app
import frontend.tabs.cost_timing as cost_timing
import frontend.tabs.feasibility as feasibility
import frontend.tabs.risk_analysis as risk_analysis


class _DummyCtx:
    def __init__(self, markdown_capture=None):
        self._markdown_capture = markdown_capture

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def markdown(self, body, **kwargs):
        if self._markdown_capture is not None:
            self._markdown_capture.append(body)


def _patch_columns(monkeypatch, module, captures):
    def fake_columns(count, *args, **kwargs):
        return [_DummyCtx(captures) for _ in range(count)]

    monkeypatch.setattr(module.st, "columns", fake_columns)


def test_timing_card_monitor_no_timing_edge_never_recommends_contracting_window(
    monkeypatch,
):
    captured = []
    monkeypatch.setattr(
        cost_timing.st,
        "markdown",
        lambda body, **kwargs: captured.append(body),
    )

    cost_timing._render_timing_card(
        {
            "verdict": "MONITOR",
            "reason_code": "NO_TIMING_EDGE",
            "recommended_window_start": "2027-01-10",
            "recommended_window_end": "2027-01-17",
            "expected_avg_rate": 3100.0,
            "expected_confidence": 14.5,
            "pct_below_horizon_avg": 0.2,
            "reasoning": "No material timing edge.",
            "current_window_avg_rate": 3100.0,
            "horizon_avg_rate": 3100.0,
        },
        horizon_days=30,
    )

    html = "\n".join(captured)
    assert "RECOMMENDED CONTRACTING WINDOW" not in html
    assert "NO ACTIONABLE TIMING EDGE" in html


@pytest.mark.parametrize(
    "confidence, expected_label, unexpected_label",
    [
        (19.9, "High confidence", "Moderate confidence"),
        (20.0, "Moderate confidence", "High confidence"),
        (22.0, "Moderate confidence", "High confidence"),
    ],
)
def test_timing_confidence_badge_matches_backend_threshold(
    monkeypatch, confidence, expected_label, unexpected_label
):
    captured = []
    monkeypatch.setattr(
        cost_timing.st,
        "markdown",
        lambda body, **kwargs: captured.append(body),
    )

    cost_timing._render_timing_card(
        {
            "verdict": "CHARTER NOW",
            "reason_code": "CHARTER_NOW",
            "recommended_window_start": "2027-01-10",
            "recommended_window_end": "2027-01-17",
            "expected_avg_rate": 3100.0,
            "expected_confidence": confidence,
            "pct_below_horizon_avg": 0.0,
            "reasoning": "Near-term window is cheapest.",
            "current_window_avg_rate": 3100.0,
            "horizon_avg_rate": 3100.0,
        },
        horizon_days=30,
    )

    html = "\n".join(captured)
    assert expected_label in html
    assert unexpected_label not in html


def _render_cost_timing(monkeypatch, data, cargo_qty=50000):
    captured = {"markdown": [], "charts": [], "tables": [], "columns": []}

    monkeypatch.setattr(
        cost_timing.st,
        "markdown",
        lambda body, **kwargs: captured["markdown"].append(body),
    )
    monkeypatch.setattr(
        cost_timing.st,
        "altair_chart",
        lambda chart, **kwargs: captured["charts"].append(chart),
    )
    monkeypatch.setattr(
        cost_timing.st,
        "dataframe",
        lambda frame, **kwargs: captured["tables"].append(frame),
    )
    monkeypatch.setattr(cost_timing.st, "number_input", lambda *a, **k: 0.0)
    monkeypatch.setattr(
        cost_timing.st,
        "line_chart",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(cost_timing.st, "warning", lambda *a, **k: None)
    _patch_columns(monkeypatch, cost_timing, captured["markdown"])
    monkeypatch.setattr(
        cost_timing,
        "estimate_direct_voyage_scenarios",
        lambda *a, **k: {
            "cost_basis": "scenario_assumptions_unverified",
            "cost_basis_label": "Scenario Est. (Unverified)",
            "scenarios": {},
        },
    )

    cost_timing.render_cost_timing_tab(
        data,
        50000,
        "Newcastle (Australia)",
        "Paradip",
        30,
        {},
        {},
    )
    return captured


def test_cost_timing_chart_does_not_highlight_monitor_no_timing_edge(monkeypatch):
    data = {
        "forecast": [
            {
                "ds": "2027-01-01",
                "yhat": 3000.0,
                "yhat_lower": 2800.0,
                "yhat_upper": 3200.0,
            },
            {
                "ds": "2027-01-02",
                "yhat": 3010.0,
                "yhat_lower": 2810.0,
                "yhat_upper": 3210.0,
            },
        ],
        "vessel_recommendations": [],
        "metadata": {},
        "market_timing": {
            "verdict": "MONITOR",
            "reason_code": "NO_TIMING_EDGE",
            "recommended_window_start": "2027-01-01",
            "recommended_window_end": "2027-01-02",
        },
    }
    captured = _render_cost_timing(monkeypatch, data)
    assert captured["charts"], "forecast chart should render"
    spec = str(captured["charts"][0].to_dict())
    assert "Optimal Entry Window" not in spec
    assert "mark_rect" not in spec


def test_cost_timing_rate_table_header_names_composite_bdi(monkeypatch):
    data = {
        "forecast": [
            {
                "ds": "2027-01-01",
                "yhat": 3000.0,
                "yhat_lower": 2800.0,
                "yhat_upper": 3200.0,
            }
        ],
        "vessel_recommendations": [
            {
                "vessel_class": "Handysize",
                "dwt_min": 15000,
                "dwt_max": 39999,
                "rate_index": "BHSI",
                "feasible": True,
            }
        ],
        "metadata": {},
        "market_timing": {},
    }
    captured = _render_cost_timing(monkeypatch, data)
    assert captured["tables"], "rate table should render"
    columns = list(captured["tables"][0].columns)
    assert "Baltic Sub-Index" not in columns
    assert any("Composite BDI" in column for column in columns)


def _patch_feasibility_st(monkeypatch):
    captured = []

    monkeypatch.setattr(
        feasibility.st,
        "markdown",
        lambda body, **kwargs: captured.append(body),
    )
    monkeypatch.setattr(
        feasibility.st,
        "expander",
        lambda *a, **k: _DummyCtx(captured),
    )
    monkeypatch.setattr(feasibility.st, "dataframe", lambda *a, **k: None)
    monkeypatch.setattr(feasibility.st, "pydeck_chart", lambda *a, **k: None)
    monkeypatch.setattr(feasibility.st, "info", lambda *a, **k: None)
    _patch_columns(monkeypatch, feasibility, captured)
    return captured


def test_feasibility_below_min_capacity_uses_capacity_message(monkeypatch):
    captured = _patch_feasibility_st(monkeypatch)
    origin = "Newcastle (Australia)"
    destination = "Paradip"
    data = recommend_voyage(5000, origin, destination, 14)

    feasibility.render_feasibility_tab(
        data,
        5000,
        origin,
        destination,
        streamlit_app.load_origin_ports(),
        streamlit_app.load_dest_ports(),
    )

    rendered = "\n".join(captured)
    assert "Cargo Parcel Below Minimum Vessel Class Capacity" in rendered
    assert "Cargo Parcel Exceeds Port Physical Clearances" not in rendered


def test_feasibility_banner_uses_effective_part_load_draft(monkeypatch):
    captured = _patch_feasibility_st(monkeypatch)
    origin = "Newcastle (Australia)"
    destination = "Haldia"
    data = recommend_voyage(20000, origin, destination, 14)
    top_v = next(v for v in data["vessel_recommendations"] if v["feasible"])
    assert top_v["draft_m"] > 9.0

    feasibility.render_feasibility_tab(
        data,
        20000,
        origin,
        destination,
        streamlit_app.load_origin_ports(),
        streamlit_app.load_dest_ports(),
    )

    banner = "\n".join(captured)
    assert "Vessel operational draft (7.5m)" in banner
    assert f"Vessel operational draft ({top_v['draft_m']}m)" not in banner


def _patch_risk_st(monkeypatch):
    captured = []

    def markdown(body, **kwargs):
        captured.append(body)

    monkeypatch.setattr(risk_analysis.st, "markdown", markdown)
    monkeypatch.setattr(
        risk_analysis.st,
        "altair_chart",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(risk_analysis.st, "line_chart", lambda *a, **k: None)
    monkeypatch.setattr(risk_analysis.st, "dataframe", lambda *a, **k: None)
    monkeypatch.setattr(risk_analysis.st, "write", lambda *a, **k: None)
    monkeypatch.setattr(
        risk_analysis.st,
        "expander",
        lambda *a, **k: _DummyCtx(captured),
    )
    _patch_columns(monkeypatch, risk_analysis, captured)
    return captured


def test_risk_rate_trajectory_sparkline_uses_forecast_yhat(monkeypatch):
    captured = _patch_risk_st(monkeypatch)
    spark_inputs = []

    def fake_sparkline(values, **kwargs):
        spark_inputs.append(list(values))
        return "<svg>spark</svg>"

    monkeypatch.setattr(risk_analysis, "make_sparkline_svg", fake_sparkline)
    data = {
        "forecast": [
            {"ds": "2027-01-01", "yhat": 1000.0},
            {"ds": "2027-01-02", "yhat": 1100.0},
            {"ds": "2027-01-03", "yhat": 1200.0},
        ],
        "risk_analysis": {
            "overall_verdict": "Low",
            "daily_volatility": [
                {"date": "2027-01-01", "volatility_pct": 12.5},
                {"date": "2027-01-02", "volatility_pct": 14.0},
                {"date": "2027-01-03", "volatility_pct": 15.5},
            ],
            "daily_flags": [],
        },
        "idle_time_flags": [],
    }

    risk_analysis.render_risk_analysis_tab(data)

    assert spark_inputs == [[1000.0, 1100.0, 1200.0]]
    assert "<svg>spark</svg>" in "\n".join(captured)


def test_risk_rate_trajectory_handles_empty_forecast(monkeypatch):
    captured = _patch_risk_st(monkeypatch)
    spark_inputs = []

    def fake_sparkline(values, **kwargs):
        spark_inputs.append(list(values))
        return "<svg>spark</svg>"

    monkeypatch.setattr(risk_analysis, "make_sparkline_svg", fake_sparkline)
    data = {
        "forecast": [],
        "risk_analysis": {
            "overall_verdict": "Low",
            "daily_volatility": [
                {"date": "2027-01-01", "volatility_pct": 12.5}
            ],
            "daily_flags": [],
        },
        "idle_time_flags": [],
    }

    risk_analysis.render_risk_analysis_tab(data)

    assert spark_inputs == []
    assert "RATE TRAJECTORY:" in "\n".join(captured)


def test_risk_idle_advisory_headings_match_recommendations(monkeypatch):
    captured = _patch_risk_st(monkeypatch)
    monkeypatch.setattr(
        risk_analysis,
        "make_sparkline_svg",
        lambda *a, **k: "<svg>spark</svg>",
    )
    data = {
        "forecast": [{"ds": "2027-01-01", "yhat": 1000.0}],
        "risk_analysis": {
            "overall_verdict": "Low",
            "daily_volatility": [],
            "daily_flags": [],
        },
        "idle_time_flags": [
            {
                "type": "declining_market",
                "message": "Consider repeated spot fixtures.",
            },
            {
                "type": "rising_market",
                "message": "Consider a multiple-voyage contract (COA).",
            },
        ],
    }

    risk_analysis.render_risk_analysis_tab(data)

    rendered = "\n".join(captured)
    spot_block = next(
        block
        for block in captured
        if "Consider repeated spot fixtures." in block
    )
    coa_block = next(
        block
        for block in captured
        if "Consider a multiple-voyage contract (COA)." in block
    )
    assert "(SPOT ADVISORY)" in spot_block
    assert "(COA ADVISORY)" not in spot_block
    assert "(COA ADVISORY)" in coa_block
    assert "(SPOT ADVISORY)" not in coa_block
    assert "SPOT ADVISORY" in rendered


def test_horizon_slider_help_uses_trading_days():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=30,
    )
    at.run()
    assert not at.exception

    help_text = at.slider(key="sb_horizon").help.lower()
    assert "trading days" in help_text
    assert "calendar days" not in help_text


def test_file_not_found_error_shows_exception_and_data_refresh_guidance(
    monkeypatch,
):
    import backend.service as backend_service

    def raise_missing(*args, **kwargs):
        raise FileNotFoundError("processed BDI data file missing.csv")

    monkeypatch.setattr(backend_service, "recommend_voyage", raise_missing)
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=30,
    )
    at.run()
    assert not at.exception

    rendered_errors = "\n".join(error.value for error in at.error)
    assert "processed BDI data file missing.csv" in rendered_errors
    assert "data/clean.py" in rendered_errors
    assert "data/refresh_bdi.py" in rendered_errors
    assert "train_model.py" not in rendered_errors
