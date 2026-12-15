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
