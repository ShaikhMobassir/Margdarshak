"""Modular Streamlit tab renderers for Margdarshak."""

from frontend.tabs.cost_timing import render_cost_timing_tab
from frontend.tabs.feasibility import render_feasibility_tab
from frontend.tabs.procurement_optimizer import (
    render_procurement_optimizer_tab,
)
from frontend.tabs.risk_analysis import render_risk_analysis_tab

__all__ = [
    "render_cost_timing_tab",
    "render_feasibility_tab",
    "render_risk_analysis_tab",
    "render_procurement_optimizer_tab",
]
