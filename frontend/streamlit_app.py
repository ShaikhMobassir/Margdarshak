"""Streamlit entrypoint for the Margdarshak freight decision cockpit."""

import json
import os
import sys

_FRONTEND_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_FRONTEND_DIR)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import streamlit as st

from backend.service import recommend_voyage
from frontend.styles import CUSTOM_CSS
from frontend.tabs import (
    render_cost_timing_tab,
    render_feasibility_tab,
    render_procurement_optimizer_tab,
    render_risk_analysis_tab,
)

st.set_page_config(
    page_title="Margdarshak | Maritime Freight Decision Support",
    layout="centered",
    initial_sidebar_state="expanded",
)


def load_origin_ports():
    """Load overseas origin port names and metadata directly from JSON."""
    ports_path = os.path.join(
        _PROJECT_ROOT, "data", "reference", "origin_ports.json"
    )
    if os.path.exists(ports_path):
        with open(ports_path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    return {}


def load_dest_ports():
    """Load Indian East Coast destination port metadata from JSON."""
    ports_path = os.path.join(
        _PROJECT_ROOT, "data", "reference", "ports.json"
    )
    if os.path.exists(ports_path):
        with open(ports_path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    return {}


def _run_decision_engine(
    cargo_qty,
    origin,
    destination,
    horizon_days,
    origin_ports=None,
    dest_ports=None,
):
    """Run the full backend recommendation pipeline for the UI."""
    return recommend_voyage(
        cargo_qty,
        origin,
        destination,
        horizon_days,
    )


def display_consolidated_dashboard(
    data,
    cargo_qty,
    origin,
    destination,
    horizon_days,
    origin_ports,
    dest_ports,
):
    forecast = data.get("forecast", [])
    meta = data.get("metadata", {})
    start_date = forecast[0]["ds"] if forecast else "N/A"
    end_date = forecast[-1]["ds"] if forecast else "N/A"

    st.markdown(
        f"""
    <div style="display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; background: var(--secondary-background-color, rgba(148, 163, 184, 0.08)); border: 1px solid rgba(148, 163, 184, 0.25); border-left: 4px solid #0D9488; margin-bottom: 14px;">
        <span style="font-size: 1.05rem; font-weight: 700; color: var(--text-color, inherit);">
            VOYAGE EVALUATION: <span style="color: #0D9488;">{cargo_qty:,.0f} MT</span> ({origin} → {destination})
        </span>
        <span style="font-size: 0.82rem; font-weight: 600; color: var(--text-color, inherit); background: rgba(148, 163, 184, 0.15); padding: 4px 10px; border: 1px solid rgba(148, 163, 184, 0.3);">
            HORIZON: {start_date} to {end_date} ({len(forecast)}d)
        </span>
    </div>
    """,
        unsafe_allow_html=True,
    )

    tab_cost_timing, tab_feasibility, tab_risk, tab_optimizer = st.tabs(
        [
            "Tab 1: Cost & Timing",
            "Tab 2: Feasibility",
            "Tab 3: Risk Analysis",
            "Tab 4: Procurement Optimizer",
        ]
    )

    with tab_cost_timing:
        render_cost_timing_tab(
            data,
            cargo_qty,
            origin,
            destination,
            horizon_days,
            origin_ports,
            dest_ports,
        )

    with tab_feasibility:
        render_feasibility_tab(
            data,
            cargo_qty,
            origin,
            destination,
            origin_ports,
            dest_ports,
        )

    with tab_risk:
        render_risk_analysis_tab(data)

    with tab_optimizer:
        render_procurement_optimizer_tab(
            origin_ports,
            dest_ports,
            data_freshness=meta.get("data_freshness"),
        )


def main():
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    st.markdown(
        """
    <div class="header-container">
        <div class="header-title">
            <span class="header-tag">DECISION COCKPIT</span>
            <span>Maritime Freight Decision Support System</span>
        </div>
    </div>
    """,
        unsafe_allow_html=True,
    )

    origin_ports = load_origin_ports()
    dest_ports = load_dest_ports()

    if not origin_ports or not dest_ports:
        st.markdown(
            """
        <div class="custom-callout severe">
            <strong>SYSTEM ALERT: Reference Data Missing</strong><br>
            Could not load port reference data from <code>data/reference/</code>.
        </div>
        """,
            unsafe_allow_html=True,
        )
        return

    origin_port_names = list(origin_ports.keys())
    dest_port_names = list(dest_ports.keys())

    with st.sidebar:
        st.markdown("### VOYAGE CONFIGURATION")
        cargo_qty = st.number_input(
            "Cargo Quantity (MT)",
            min_value=1000,
            max_value=500000,
            value=st.session_state.get("cargo_qty", 50000),
            step=5000,
            help="Total bulk cargo parcel size in metric tonnes",
            key="sb_cargo_qty",
        )
        origin = st.selectbox(
            "Origin (Loading Port)",
            origin_port_names,
            index=(
                origin_port_names.index(
                    st.session_state.get("origin", origin_port_names[0])
                )
                if st.session_state.get("origin") in origin_port_names
                else 0
            ),
            help="Overseas bulk loading port",
            key="sb_origin",
        )
        destination = st.selectbox(
            "Destination (Discharge Port)",
            dest_port_names,
            index=(
                dest_port_names.index(
                    st.session_state.get("destination", "Gangavaram")
                )
                if st.session_state.get("destination") in dest_port_names
                else 2
            ),
            help="Indian East Coast discharge port",
            key="sb_destination",
        )
        horizon_days = st.slider(
            "Forecast Horizon (Days)",
            min_value=7,
            max_value=365,
            value=st.session_state.get("horizon_days", 90),
            step=7,
            help="Forward projection window in trading days",
            key="sb_horizon",
        )
        run_query = st.button(
            "RUN DECISION ENGINE",
            type="primary",
            width="stretch",
            key="sb_run_btn",
        )

        st.markdown("---")
        st.markdown("### ROUTE CONSTRAINTS")
        origin_draft = origin_ports[origin].get("max_draft_m", "N/A")
        dest_draft = dest_ports[destination].get("max_draft_m", "N/A")
        dest_dwt = dest_ports[destination].get("max_vessel_dwt", "N/A")
        dest_dwt_str = (
            f"{dest_dwt:,} DWT"
            if isinstance(dest_dwt, (int, float))
            else str(dest_dwt)
        )
        st.caption(f"**Origin ({origin})**: Max Draft {origin_draft}m")
        st.caption(
            f"**Destination ({destination})**: Max Draft {dest_draft}m | "
            f"Ceiling {dest_dwt_str}"
        )

    if run_query or "recommendation_data" not in st.session_state:
        with st.spinner(
            "Computing freight forecasts, port feasibility evaluations, and volatility risk profiles..."
        ):
            try:
                data = _run_decision_engine(
                    cargo_qty,
                    origin,
                    destination,
                    horizon_days,
                    origin_ports,
                    dest_ports,
                )
                st.session_state["recommendation_data"] = data
                st.session_state["active_params"] = {
                    "cargo_qty": cargo_qty,
                    "origin": origin,
                    "destination": destination,
                    "horizon_days": horizon_days,
                }
            except FileNotFoundError as exc:
                st.error(
                    f"Required data file not found: {exc}. If processed BDI "
                    "data is missing, run data/clean.py or "
                    "data/refresh_bdi.py to regenerate it."
                )
                return
            except Exception as exc:
                st.error(f"Execution Error: {exc}")
                return

    if "recommendation_data" in st.session_state:
        data = st.session_state["recommendation_data"]
        params = st.session_state.get(
            "active_params",
            {
                "cargo_qty": cargo_qty,
                "origin": origin,
                "destination": destination,
                "horizon_days": horizon_days,
            },
        )
        display_consolidated_dashboard(
            data,
            params["cargo_qty"],
            params["origin"],
            params["destination"],
            params["horizon_days"],
            origin_ports,
            dest_ports,
        )


if __name__ == "__main__":
    main()
