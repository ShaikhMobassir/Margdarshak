"""Lightweight smoke coverage for the in-process Streamlit decision path."""

from pathlib import Path
import sys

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
    assert all(value is None for value in rate_lookup_usd_per_day.values())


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
