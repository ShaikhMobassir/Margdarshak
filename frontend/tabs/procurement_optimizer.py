"""Tab 4: multi-period, multi-origin procurement optimizer."""

import altair as alt
import pandas as pd
import streamlit as st

from backend.service import optimize_procurement_schedule
from frontend.styles import (
    _format_pct_or_na,
    _format_signed_usd_or_na,
    _format_usd_or_na,
    stale_data_banner_html,
)


def _render_procurement_optimizer_results(result):
    optimizer = result.get("optimizer") or {}
    baseline = result.get("baseline") or {}
    comparison = result.get("comparison") or {}
    inputs = result.get("inputs") or {}
    cost_basis = result.get(
        "cost_basis", "scenario_assumptions_unverified"
    )
    status = str(optimizer.get("status", "UNKNOWN"))
    baseline_status = str(baseline.get("status", "UNKNOWN"))
    enforce_lead_time = bool(inputs.get("enforce_lead_time", False))

    if status == "INFEASIBLE":
        st.error(
            "PROCUREMENT OPTIMIZER INFEASIBLE: No feasible shipment plan satisfies "
            "the selected demand, inventory bounds, and shipment cadence. "
            "Adjust demand, inventory limits, origins, vessel options, or lightening."
        )
        if enforce_lead_time:
            st.info(
                "Lead-time hint: early-period demand may exceed initial inventory + "
                "in-transit cargo within ocean transit lead time (ocean voyages take "
                "1-2 periods). Increase initial inventory or add cargo already at sea "
                "for the early periods, or disable lead-time enforcement."
            )
    elif status not in ("OPTIMAL", "FEASIBLE"):
        st.warning(
            f"Procurement optimizer did not return a solved plan (status: {status}). "
            "Financial figures are unavailable rather than estimated."
        )

    if comparison.get("feasibility_unlocked"):
        st.markdown(
            f"""
        <div class="custom-callout info">
            <strong>FEASIBILITY UNLOCKED:</strong> Optimizer status <strong>{status}</strong>
            versus rigid Panamax baseline <strong>{baseline_status}</strong>.
            Flexible vessel sizing and optional two-port lightening unlocked a feasible delivery plan where the rigid Panamax baseline failed.
        </div>
        """,
            unsafe_allow_html=True,
        )

    expected_cost = optimizer.get("expected_cost_usd")
    scenario_costs = optimizer.get("scenario_costs") or {}
    p90_bucket = scenario_costs.get("p90") or {}
    p90_tail_cost = p90_bucket.get("total_cost_usd")

    expected_savings = comparison.get("expected_cost_savings_usd")
    expected_savings_pct = comparison.get("expected_cost_savings_pct")
    p90_savings = comparison.get("p90_cost_savings_usd")
    p90_savings_pct = comparison.get("p90_cost_savings_pct")
    demurrage_delta = comparison.get("demurrage_delta_usd")

    if comparison.get("feasibility_unlocked"):
        savings_value = "FEASIBILITY UNLOCKED"
        savings_subtext = (
            f"Rigid Panamax baseline: {baseline_status} | Cost savings unavailable"
        )
    elif expected_savings is not None:
        savings_value = (
            f"{_format_usd_or_na(expected_savings)} "
            f"({_format_pct_or_na(expected_savings_pct)})"
        )
        savings_subtext = (
            "Expected savings vs rigid Panamax baseline | "
            f"P90: {_format_usd_or_na(p90_savings)} ({_format_pct_or_na(p90_savings_pct)})"
        )
    else:
        savings_value = "N/A"
        savings_subtext = (
            f"Optimizer: {status} | Rigid Panamax baseline: {baseline_status}"
        )

    kpi_cols = st.columns(4)
    with kpi_cols[0]:
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">Expected Total Cost</div>
            <div class="metric-value" style="font-size: 1.3rem;">{_format_usd_or_na(expected_cost)}</div>
            <div class="metric-subtext">Risk-weighted across p10/p50/p90 BDI scenarios</div>
        </div>
        """,
            unsafe_allow_html=True,
        )
    with kpi_cols[1]:
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">P90 Tail Cost</div>
            <div class="metric-value" style="font-size: 1.3rem;">{_format_usd_or_na(p90_tail_cost)}</div>
            <div class="metric-subtext">Total cost in the high-BDI p90 scenario</div>
        </div>
        """,
            unsafe_allow_html=True,
        )
    with kpi_cols[2]:
        savings_font_size = (
            "1.05rem"
            if comparison.get("feasibility_unlocked")
            else "1.3rem"
        )
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">Savings vs Rigid Panamax Baseline</div>
            <div class="metric-value" style="font-size: {savings_font_size};">{savings_value}</div>
            <div class="metric-subtext">{savings_subtext}</div>
        </div>
        """,
            unsafe_allow_html=True,
        )
    with kpi_cols[3]:
        delta_display = _format_signed_usd_or_na(demurrage_delta)
        delta_subtext = (
            "Optimizer minus rigid baseline expected demurrage"
            if demurrage_delta is not None
            else f"Optimizer: {status} | Baseline: {baseline_status}"
        )
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">Expected Demurrage Delta</div>
            <div class="metric-value" style="font-size: 1.3rem;">{delta_display}</div>
            <div class="metric-subtext">{delta_subtext}</div>
        </div>
        """,
            unsafe_allow_html=True,
        )

    st.caption(
        f"Solver status: {status} | Rigid baseline status: {baseline_status} | "
        f"Cost basis: {cost_basis}"
    )

    forecast_periods = result.get("forecast_periods") or {}
    p10_values = forecast_periods.get("p10") or []
    p50_values = forecast_periods.get("p50") or []
    p90_values = forecast_periods.get("p90") or []
    date_ranges = forecast_periods.get("period_date_ranges") or []
    forecast_rows = []
    n_forecast_rows = max(
        len(p10_values),
        len(p50_values),
        len(p90_values),
        len(date_ranges),
    )
    for index in range(n_forecast_rows):
        date_range = (
            date_ranges[index] if index < len(date_ranges) else {}
        )
        p10 = p10_values[index] if index < len(p10_values) else None
        p50 = p50_values[index] if index < len(p50_values) else None
        p90 = p90_values[index] if index < len(p90_values) else None
        forecast_rows.append(
            {
                "Period": int(date_range.get("period", index)) + 1,
                "Start Date": date_range.get("start_ds", "N/A"),
                "End Date": date_range.get("end_ds", "N/A"),
                "BDI p10": (
                    round(p10, 2) if isinstance(p10, (int, float)) else p10
                ),
                "BDI p50": (
                    round(p50, 2) if isinstance(p50, (int, float)) else p50
                ),
                "BDI p90": (
                    round(p90, 2) if isinstance(p90, (int, float)) else p90
                ),
            }
        )

    st.markdown(
        '<div class="section-title"><span>Forecast BDI Bands by Period</span>'
        '<span class="section-subtitle">Stage 2 ARIMA 80% prediction interval '
        "(p10 / p50 / p90) aggregated per period</span></div>",
        unsafe_allow_html=True,
    )
    if forecast_rows:
        forecast_df = pd.DataFrame(forecast_rows)
        st.dataframe(
            forecast_df,
            width="stretch",
            hide_index=True,
            column_config={
                "BDI p10": st.column_config.NumberColumn(format="%.2f"),
                "BDI p50": st.column_config.NumberColumn(format="%.2f"),
                "BDI p90": st.column_config.NumberColumn(format="%.2f"),
            },
        )
        forecast_chart_df = forecast_df.melt(
            id_vars=["Period"],
            value_vars=["BDI p10", "BDI p50", "BDI p90"],
            var_name="Band",
            value_name="BDI",
        )
        forecast_chart = (
            alt.Chart(forecast_chart_df)
            .mark_line(point=True, strokeWidth=2.5)
            .encode(
                x=alt.X("Period:O", title="Procurement Period"),
                y=alt.Y("BDI:Q", title="BDI Index Points"),
                color=alt.Color(
                    "Band:N",
                    scale=alt.Scale(
                        domain=["BDI p10", "BDI p50", "BDI p90"],
                        range=["#64748B", "#0D9488", "#D97706"],
                    ),
                    legend=alt.Legend(title=None),
                ),
                tooltip=[
                    alt.Tooltip("Period:O", title="Period"),
                    alt.Tooltip("Band:N", title="Band"),
                    alt.Tooltip("BDI:Q", title="BDI", format=".2f"),
                ],
            )
            .properties(height=260)
        )
        st.altair_chart(forecast_chart, width="stretch")
    else:
        st.info(
            "Forecast BDI period buckets are unavailable for this run."
        )

    st.markdown(
        '<div class="section-title"><span>Optimal Procurement Schedule</span>'
        '<span class="section-subtitle">Cost-optimal shipment plan across vessel '
        "classes, voyages, and periods</span></div>",
        unsafe_allow_html=True,
    )
    schedule = optimizer.get("schedule") or []
    if schedule:
        voyage_labels = {
            "direct": "Direct",
            "two_port_lightening": "Two-Port Lightening",
        }
        schedule_rows = []
        for index, row in enumerate(schedule):
            voyage_type = str(row.get("voyage_type", ""))
            p90_line_costs = row.get("scenario_line_costs_usd") or {}
            schedule_row = {}
            if enforce_lead_time:
                schedule_row.update(
                    {
                        "Charter Period": int(
                            row.get("charter_period", row.get("period", index))
                        )
                        + 1,
                        "Arrival Period": int(
                            row.get("arrival_period", row.get("period", index))
                        )
                        + 1,
                        "Lead (Periods)": row.get("lead_periods"),
                        "Voyage Days": row.get("voyage_total_days"),
                    }
                )
            else:
                schedule_row["Period"] = int(row.get("period", index)) + 1
            schedule_row.update(
                {
                    "Origin": row.get("origin", "N/A"),
                    "Destination": row.get("dest", "N/A"),
                    "Vessel Class": row.get("vessel_class", "N/A"),
                    "Voyage Type": voyage_labels.get(
                        voyage_type,
                        voyage_type.replace("_", " ").title(),
                    ),
                    "Primary Deep Port": row.get("primary_deep_port")
                    or "N/A",
                    "Shipments": row.get("count"),
                    "Cargo (MT)": row.get("cargo_t"),
                    "Lightened (MT)": row.get("lighten_cargo_t"),
                    "Remaining (MT)": row.get("remaining_cargo_t"),
                    "Expected Line Cost (USD)": row.get(
                        "expected_line_cost_usd"
                    ),
                    "P90 Line Cost (USD)": p90_line_costs.get("p90"),
                }
            )
            schedule_rows.append(schedule_row)
        schedule_column_config = {
            "Cargo (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Lightened (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Remaining (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Expected Line Cost (USD)": st.column_config.NumberColumn(
                format="$%,.2f"
            ),
            "P90 Line Cost (USD)": st.column_config.NumberColumn(
                format="$%,.2f"
            ),
        }
        if enforce_lead_time:
            schedule_column_config["Lead (Periods)"] = (
                st.column_config.NumberColumn(format="%d")
            )
            schedule_column_config["Voyage Days"] = (
                st.column_config.NumberColumn(format="%.2f")
            )
        st.dataframe(
            pd.DataFrame(schedule_rows),
            width="stretch",
            hide_index=True,
            column_config=schedule_column_config,
        )
    elif status in ("OPTIMAL", "FEASIBLE"):
        st.info(
            "No shipments are required under the selected inventory and demand inputs."
        )
    else:
        st.info(
            "No feasible schedule is available for the current inputs."
        )

    st.markdown(
        '<div class="section-title"><span>Inventory Trajectory</span>'
        '<span class="section-subtitle">Ending inventory versus safety stock and '
        "maximum storage capacity</span></div>",
        unsafe_allow_html=True,
    )
    inventory_trajectory = optimizer.get("inventory_trajectory") or []
    safety_stock_t = inputs.get("safety_stock_t")
    max_inventory_t = inputs.get("max_inventory_t")
    in_transit_inputs = inputs.get("in_transit_arrivals_t") or []
    show_in_transit = any(value != 0 for value in in_transit_inputs)
    if inventory_trajectory:
        inventory_rows = []
        for index, row in enumerate(inventory_trajectory):
            inventory_row = {
                "Period": int(row.get("period", index)) + 1,
                "Demand (MT)": row.get("demand_t"),
            }
            if show_in_transit:
                inventory_row.update(
                    {
                        "Scheduled Arrivals (t)": row.get(
                            "scheduled_arrivals_t"
                        ),
                        "In-Transit Arrivals (t)": row.get(
                            "in_transit_arrivals_t"
                        ),
                    }
                )
            inventory_row.update(
                {
                    "Delivered (MT)": row.get("delivered_t"),
                    "Ending Inventory (MT)": row.get(
                        "ending_inventory_t"
                    ),
                    "Safety Stock (MT)": safety_stock_t,
                    "Max Inventory (MT)": max_inventory_t,
                }
            )
            inventory_rows.append(inventory_row)
        inventory_df = pd.DataFrame(inventory_rows)
        inventory_column_config = {
            "Demand (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Delivered (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Ending Inventory (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Safety Stock (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
            "Max Inventory (MT)": st.column_config.NumberColumn(
                format="%,.1f"
            ),
        }
        if show_in_transit:
            inventory_column_config["Scheduled Arrivals (t)"] = (
                st.column_config.NumberColumn(format="%,.1f")
            )
            inventory_column_config["In-Transit Arrivals (t)"] = (
                st.column_config.NumberColumn(format="%,.1f")
            )
        st.dataframe(
            inventory_df,
            width="stretch",
            hide_index=True,
            column_config=inventory_column_config,
        )
        metric_columns = [
            column
            for column in [
                "Demand (MT)",
                "Delivered (MT)",
                "Scheduled Arrivals (t)",
                "In-Transit Arrivals (t)",
                "Ending Inventory (MT)",
                "Safety Stock (MT)",
                "Max Inventory (MT)",
            ]
            if column in inventory_df.columns
            and inventory_df[column].notna().any()
        ]
        if metric_columns:
            inventory_chart_df = inventory_df.melt(
                id_vars=["Period"],
                value_vars=metric_columns,
                var_name="Series",
                value_name="MT",
            )
            inventory_chart = (
                alt.Chart(inventory_chart_df)
                .mark_line(point=True, strokeWidth=2.2)
                .encode(
                    x=alt.X("Period:O", title="Procurement Period"),
                    y=alt.Y("MT:Q", title="Tonnes (MT)"),
                    color=alt.Color(
                        "Series:N",
                        legend=alt.Legend(title=None),
                    ),
                    tooltip=[
                        alt.Tooltip("Period:O", title="Period"),
                        alt.Tooltip("Series:N", title="Series"),
                        alt.Tooltip(
                            "MT:Q",
                            title="Tonnes (MT)",
                            format=",.1f",
                        ),
                    ],
                )
                .properties(height=280)
            )
            st.altair_chart(inventory_chart, width="stretch")
    else:
        st.info(
            "No inventory trajectory is available for the current inputs."
        )


def render_procurement_optimizer_tab(
    origin_ports,
    dest_ports,
    data_freshness=None,
):
    existing_result = st.session_state.get(
        "procurement_optimizer_result"
    )
    freshness = data_freshness
    if isinstance(existing_result, dict) and existing_result.get(
        "data_freshness"
    ):
        freshness = existing_result["data_freshness"]
    stale_banner = stale_data_banner_html(freshness)
    if stale_banner:
        st.markdown(stale_banner, unsafe_allow_html=True)

    st.markdown(
        '<div class="section-title"><span>PROCUREMENT OPTIMIZER</span>'
        '<span class="section-subtitle">Multi-period, multi-origin, risk-averse '
        'chartering and two-port lightening plan</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        """
    <div class="disclosure-card">
        <strong>UNVERIFIED SCENARIO ASSUMPTIONS (cost_basis: scenario_assumptions_unverified):</strong>
        All USD figures use configurable, unverified scenario assumptions from
        <code>data/reference/optimizer_assumptions.json</code>, paired with Stage 2
        ARIMA 80% BDI prediction bands (p10 / p50 / p90). These are planning scenarios,
        not verified market quotes or guaranteed costs.
    </div>
    """,
        unsafe_allow_html=True,
    )

    origin_names = list(origin_ports.keys())
    dest_names = list(dest_ports.keys())
    default_origins = (
        ["Newcastle (Australia)"]
        if "Newcastle (Australia)" in origin_names
        else origin_names[:1]
    )
    default_dest_index = (
        dest_names.index("Paradip") if "Paradip" in dest_names else 0
    )

    enforce_lead_time = st.checkbox(
        "Enforce Voyage Lead Times (charter-to-arrival lag)",
        value=False,
        key="opt_enforce_lead_time",
    )

    with st.form("procurement_optimizer_form"):
        col_left, col_right = st.columns(2)
        with col_left:
            selected_origins = st.multiselect(
                "Origin Ports",
                options=origin_names,
                default=default_origins,
                key="opt_origin_ports",
            )
            dest_port = st.selectbox(
                "Destination Port",
                options=dest_names,
                index=default_dest_index,
                key="opt_dest_port",
            )
            periods = st.number_input(
                "Periods",
                min_value=2,
                max_value=4,
                value=3,
                step=1,
                key="opt_periods",
            )
            demand_t = st.number_input(
                "Demand per Period (MT)",
                min_value=0.0,
                value=70000.0,
                step=1000.0,
                format="%.0f",
                key="opt_demand_t",
            )
        with col_right:
            initial_inventory_t = st.number_input(
                "Initial Inventory (MT)",
                min_value=0.0,
                value=10000.0,
                step=1000.0,
                format="%.0f",
                key="opt_initial_inventory_t",
            )
            safety_stock_t = st.number_input(
                "Safety Stock (MT)",
                min_value=0.0,
                value=5000.0,
                step=1000.0,
                format="%.0f",
                key="opt_safety_stock_t",
            )
            max_inventory_t = st.number_input(
                "Max Inventory (MT)",
                min_value=0.0,
                value=200000.0,
                step=5000.0,
                format="%.0f",
                key="opt_max_inventory_t",
            )
            risk_aversion_p90 = st.slider(
                "Tail-Risk Aversion (p90 weight)",
                min_value=0.0,
                max_value=1.0,
                value=0.25,
                step=0.05,
                key="opt_risk_aversion_p90",
            )
        col_cadence, col_lightening = st.columns(2)
        with col_cadence:
            max_shipments = st.number_input(
                "Max Shipments / Period",
                min_value=1,
                max_value=4,
                value=2,
                step=1,
                key="opt_max_shipments",
            )
        with col_lightening:
            allow_lightening = st.checkbox(
                "Allow Two-Port Lightening",
                value=True,
                key="opt_allow_lightening",
            )
        in_transit_arrivals = []
        if enforce_lead_time:
            st.markdown(
                "**Cargo Already at Sea (In-Transit Arrivals, MT)**"
            )
            st.caption(
                "Ocean voyages take 1-2 periods (28 calendar days per 20-trading-day "
                "period), so Period 1 demand requires existing stock or cargo already "
                "at sea. Period 1 defaults to Period 1 demand; later periods default "
                "to 0."
            )
            in_transit_cols = st.columns(int(periods))
            default_in_transit = [float(demand_t)] + [0.0] * (
                int(periods) - 1
            )
            for index in range(int(periods)):
                with in_transit_cols[index]:
                    in_transit_value = st.number_input(
                        f"Period {index + 1} (MT)",
                        min_value=0.0,
                        value=default_in_transit[index],
                        step=1000.0,
                        format="%.0f",
                        key=f"opt_in_transit_arrivals_{index}",
                    )
                    in_transit_arrivals.append(float(in_transit_value))
        submitted = st.form_submit_button(
            "RUN PROCUREMENT OPTIMIZER",
            type="primary",
            width="stretch",
            key="opt_run_btn",
        )

    if submitted:
        try:
            if not selected_origins:
                raise ValueError("Select at least one origin port.")
            if float(max_inventory_t) < float(safety_stock_t):
                raise ValueError(
                    "Max inventory must be greater than or equal to safety stock."
                )
            result = optimize_procurement_schedule(
                origin_ports=list(selected_origins),
                dest_port=dest_port,
                period_demand_t=[float(demand_t)] * int(periods),
                initial_inventory_t=float(initial_inventory_t),
                safety_stock_t=float(safety_stock_t),
                max_inventory_t=float(max_inventory_t),
                risk_aversion_p90=float(risk_aversion_p90),
                max_shipments_per_period=int(max_shipments),
                allow_lightening=bool(allow_lightening),
                enforce_lead_time=bool(enforce_lead_time),
                in_transit_arrivals_t=(
                    in_transit_arrivals if enforce_lead_time else None
                ),
            )
            st.session_state["procurement_optimizer_result"] = result
        except Exception as exc:
            st.session_state.pop("procurement_optimizer_result", None)
            st.error(f"Procurement optimization failed: {exc}")

    result = st.session_state.get("procurement_optimizer_result")
    if result is not None:
        _render_procurement_optimizer_results(result)
