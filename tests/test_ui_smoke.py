"""Lightweight smoke coverage for the in-process Streamlit decision path."""

from pathlib import Path
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import frontend.streamlit_app as streamlit_app
from streamlit.testing.v1 import AppTest


def test_streamlit_decision_engine_renders_all_tabs_without_exceptions():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=30,
    )
    at.run()
    assert not at.exception

    at.button(key="sb_run_btn").click().run()
    assert not at.exception


def test_newcastle_decision_engine_preserves_index_rate_boundaries():
    result = streamlit_app._run_decision_engine(
        cargo_qty=50000,
        origin="Newcastle (Australia)",
        destination="Gangavaram",
        horizon_days=90,
        origin_ports=streamlit_app.load_origin_ports(),
        dest_ports=streamlit_app.load_dest_ports(),
    )

    assert len(result["forecast"]) == 90
    assert result["vessel_recommendations"]

    rate_lookup_usd_per_day = result["metadata"]["rate_lookup"]
    assert set(rate_lookup_usd_per_day) == {
        "bdi",
        "capesize",
        "panamax",
        "supramax",
        "handysize",
    }
    assert all(
        isinstance(value, (int, float)) and value > 0
        for value in rate_lookup_usd_per_day.values()
    )


def _open_optimizer_tab(at):
    at.run()
    assert not at.exception
    at.button(key="sb_run_btn").click().run()
    assert not at.exception


def _rendered_text(at):
    markdown_text = "\n".join(item.value for item in at.markdown)
    table_rows = []
    for item in at.dataframe:
        value = item.value
        if hasattr(value, "itertuples"):
            for row in value.itertuples(index=False, name=None):
                table_rows.append(" | ".join(str(cell) for cell in row))
        else:
            table_rows.append(str(value))
    return markdown_text + "\n" + "\n".join(table_rows)


def _open_voyage_tab(at, destination):
    at.run()
    assert not at.exception
    at.selectbox(key="sb_origin").select("Newcastle (Australia)")
    at.selectbox(key="sb_destination").select(destination)
    at.button(key="sb_run_btn").click().run()
    assert not at.exception
    return at


def _cost_breakdown_table(at):
    for item in at.dataframe:
        value = item.value
        columns = set(getattr(value, "columns", []))
        if {"Vessel Class", "Freight Rate ($/t)", "Cost Basis"} <= columns:
            return value
    raise AssertionError("Tab 1 per-vessel cost breakdown table not rendered")


@pytest.mark.parametrize("destination", ["Paradip", "Visakhapatnam"])
def test_cost_timing_tab_renders_numeric_voyage_estimates(destination):
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=60,
    )
    _open_voyage_tab(at, destination)

    table = _cost_breakdown_table(at)
    feasible_rows = table[table["Feasibility"] == "FEASIBLE"]
    assert not feasible_rows.empty
    for column in ["Freight Rate ($/t)", "Daily Charter Rate", "Est. Voyage Cost"]:
        assert all(
            isinstance(value, str)
            and value.startswith("$")
            and value != "N/A"
            for value in feasible_rows[column]
        ), column
    assert set(feasible_rows["Cost Basis"]) == {"Scenario Est. (Unverified)"}

    rendered = _rendered_text(at)
    assert "scenario_assumptions_unverified" in rendered
    assert "Scenario Est. (Unverified)" in rendered


def test_cost_timing_tab_renders_custom_tce_quote_label():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=60,
    )
    _open_voyage_tab(at, "Paradip")
    at.number_input(key="ct_custom_tce_usd_per_day").set_value(30000.0).run()
    assert not at.exception

    table = _cost_breakdown_table(at)
    feasible_rows = table[table["Feasibility"] == "FEASIBLE"]
    assert not feasible_rows.empty
    assert set(feasible_rows["Cost Basis"]) == {"User TCE + Scenario Ops"}
    assert "$30,000/day" in " ".join(
        str(value) for value in feasible_rows["Daily Charter Rate"]
    )
    rendered = _rendered_text(at)
    assert "User TCE + Scenario Ops" in rendered


def test_cost_timing_tab_surfaces_stale_data_timing_state_and_banner():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=60,
    )
    _open_voyage_tab(at, "Paradip")

    rendered = _rendered_text(at)
    assert "HISTORICAL / STALE DATA" in rendered
    assert "python -m data.refresh_bdi --from-csv" in rendered
    assert "LAST OBSERVATION" in rendered.upper()


def test_streamlit_optimizer_tab_default_paradip_runs_cleanly():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=120,
    )
    _open_optimizer_tab(at)

    at.button(key="opt_run_btn").click().run()
    assert not at.exception

    rendered = _rendered_text(at)
    assert "PROCUREMENT OPTIMIZER" in rendered
    assert "scenario_assumptions_unverified" in rendered
    assert "$3,467,991.02" in rendered
    assert "$4,013,490.17" in rendered
    assert "$349,506.51" in rendered
    assert "9.16%" in rendered
    assert "Direct" in rendered


def test_streamlit_optimizer_tab_haldia_lightening_unlocks_feasibility():
    at = AppTest.from_file(
        str(PROJECT_ROOT / "frontend" / "streamlit_app.py"),
        default_timeout=120,
    )
    _open_optimizer_tab(at)

    at.selectbox(key="opt_dest_port").select("Haldia")
    at.number_input(key="opt_demand_t").set_value(40000)
    at.button(key="opt_run_btn").click().run()
    assert not at.exception

    rendered = _rendered_text(at)
    assert "FEASIBILITY UNLOCKED" in rendered
    assert "$3,086,558.53" in rendered
    assert "$3,580,236.35" in rendered
    assert "Two-Port Lightening" in rendered
    assert "Dhamra" in rendered
