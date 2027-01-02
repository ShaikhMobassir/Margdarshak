"""Tab 1: voyage cost, freight rate breakdown, and market entry timing."""

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from backend.service import estimate_direct_voyage_scenarios
from frontend.styles import (
    _format_usd_or_na,
    stale_data_banner_html,
)


def _render_timing_card(market_timing, horizon_days):
    if not market_timing or not market_timing.get("verdict"):
        return

    mt_verdict = market_timing.get("verdict", "MONITOR")
    mt_reason_code = market_timing.get("reason_code", "")
    mt_start = market_timing.get("recommended_window_start", "N/A")
    mt_end = market_timing.get("recommended_window_end", "N/A")
    mt_rate = market_timing.get("expected_avg_rate")
    mt_conf = market_timing.get("expected_confidence")
    mt_pct_below = market_timing.get("pct_below_horizon_avg", 0.0)
    mt_reasoning = market_timing.get("reasoning", "")
    mt_curr_rate = market_timing.get("current_window_avg_rate")
    mt_horizon_avg = market_timing.get("horizon_avg_rate")

    if mt_verdict == "STALE_DATA":
        timing_cls = "stale-data"
        badge_text = "HISTORICAL / STALE DATA"
        accent_color = "#DC2626"
        adv_color = "#DC2626"
        adv_text = "Timing guidance withheld"
        window_html = (
            "TIMING GUIDANCE WITHHELD: "
            f'<strong style="color: {accent_color}; font-size: 1.05rem;">'
            "REFRESH REQUIRED</strong>"
        )
        if not mt_reasoning:
            mt_reasoning = (
                "Underlying BDI observations are stale. Entry-window guidance "
                "is withheld until the historical dataset is refreshed."
            )
        diff_text = "Withheld"
        diff_color = "#DC2626"
    elif mt_reason_code == "NO_TIMING_EDGE":
        timing_cls = "no-timing-edge"
        badge_text = "NO TIMING EDGE"
        accent_color = "#64748B"
        adv_color = "#64748B"
        adv_text = "No actionable timing edge"
        window_html = (
            "CONTRACTING WINDOW: "
            f'<strong style="color: {accent_color}; font-size: 1.05rem;">'
            "NO ACTIONABLE TIMING EDGE</strong>"
        )
        if not mt_reasoning:
            mt_reasoning = (
                "The forecast does not show a materially cheaper entry window "
                "versus the horizon average; no timing edge is claimed."
            )
        diff_text = "No edge"
        diff_color = "#64748B"
    else:
        if mt_verdict == "CHARTER NOW":
            timing_cls = "charter-now"
            badge_text = "CHARTER NOW"
            accent_color = "#0D9488"
            adv_color = "#0D9488"
            adv_text = (
                f"At horizon floor ({mt_pct_below:+.1f}%)"
                if mt_pct_below <= 0
                else f"{mt_pct_below:.1f}% below avg"
            )
        elif mt_verdict == "WAIT FOR WINDOW":
            timing_cls = "wait-window"
            badge_text = "WAIT FOR WINDOW"
            accent_color = "#D97706"
            adv_color = "#D97706"
            adv_text = f"{mt_pct_below:.1f}% below avg"
        else:
            timing_cls = "monitor"
            badge_text = "MONITOR MARKET"
            accent_color = "#94A3B8"
            adv_color = "#94A3B8"
            adv_text = f"{mt_pct_below:.1f}% below avg"

        window_html = (
            "RECOMMENDED CONTRACTING WINDOW: "
            f'<strong style="color: {accent_color}; font-size: 1.05rem;">'
            f"{mt_start}</strong> TO "
            f'<strong style="color: {accent_color}; font-size: 1.05rem;">'
            f"{mt_end}</strong>"
        )
        if mt_curr_rate is not None and mt_curr_rate > 0:
            diff_pct = ((mt_curr_rate - mt_rate) / mt_curr_rate) * 100.0
            if diff_pct > 0:
                diff_text = f"-{diff_pct:.1f}% cheaper"
                diff_color = "#0D9488"
            elif diff_pct < 0:
                diff_text = f"+{abs(diff_pct):.1f}% higher"
                diff_color = "#DC2626"
            else:
                diff_text = "Parity with Day 1"
                diff_color = "#94A3B8"
        else:
            diff_text = "N/A"
            diff_color = "#94A3B8"

    conf_value = (
        float(mt_conf) if isinstance(mt_conf, (int, float)) else 0.0
    )
    if conf_value < 20.0:
        conf_tier = "High confidence"
    elif conf_value < 50.0:
        conf_tier = "Moderate confidence"
    elif conf_value < 100.0:
        conf_tier = "Moderate-to-wide band"
    else:
        conf_tier = "Elevated uncertainty"

    rate_display = (
        f"{mt_rate:,.0f}"
        if isinstance(mt_rate, (int, float))
        else "N/A"
    )
    if mt_horizon_avg:
        horizon_label = f"{mt_horizon_avg:,.0f} BDI"
    else:
        horizon_label = "horizon avg"

    timing_html = (
        f'<div class="timing-card {timing_cls}">'
        '<div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 8px;">'
        '<div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">'
        f'<span class="timing-verdict-badge {timing_cls}">{badge_text}</span>'
        '<span style="font-size: 0.76rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-color, #94A3B8); opacity: 0.85;">'
        "OPTIMAL MARKET ENTRY TIMING"
        "</span>"
        "</div>"
        f'<div style="font-size: 0.90rem; font-weight: 600; color: var(--text-color, inherit);">{window_html}</div>'
        "</div>"
        f'<div class="timing-reasoning">{escape(str(mt_reasoning))}</div>'
        '<div style="display: flex; gap: 24px; flex-wrap: wrap; margin-top: 14px; padding-top: 12px; border-top: 1px solid rgba(148, 163, 184, 0.2);">'
        '<div class="timing-metric">'
        '<span class="timing-metric-label">Expected Window Index</span>'
        f'<span class="timing-metric-val">{rate_display} <span style="font-size: 0.8rem; color: var(--text-color, #94A3B8); opacity: 0.8; font-weight: 500;">BDI points</span></span>'
        '<span class="timing-metric-sub">Forecast index; not a charter rate</span>'
        "</div>"
        '<div class="timing-metric">'
        '<span class="timing-metric-label">Horizon Cost Advantage</span>'
        f'<span class="timing-metric-val" style="color: {adv_color};">{adv_text}</span>'
        f'<span class="timing-metric-sub">vs {horizon_days}d mean ({horizon_label})</span>'
        "</div>"
        '<div class="timing-metric">'
        '<span class="timing-metric-label">Confidence Band Width</span>'
        f'<span class="timing-metric-val">{conf_value:.1f}%</span>'
        f'<span class="timing-metric-sub">{conf_tier}</span>'
        "</div>"
        '<div class="timing-metric">'
        '<span class="timing-metric-label">Spot Differential</span>'
        f'<span class="timing-metric-val" style="color: {diff_color};">{diff_text}</span>'
        '<span class="timing-metric-sub">vs Day 1 forward baseline</span>'
        "</div>"
        "</div>"
        "</div>"
    )
    st.markdown(timing_html, unsafe_allow_html=True)


def render_cost_timing_tab(
    data,
    cargo_qty,
    origin,
    destination,
    horizon_days,
    origin_ports,
    dest_ports,
):
    forecast = data.get("forecast", [])
    vessels = data.get("vessel_recommendations", [])
    meta = data.get("metadata", {})
    market_timing = data.get("market_timing", {})

    rate_lookup_usd_per_day = meta.get("rate_lookup", {})
    rate_chips = []
    for k in ["capesize", "panamax", "supramax", "handysize"]:
        rate_usd_per_day = rate_lookup_usd_per_day.get(k)
        if rate_usd_per_day is not None:
            rate_chips.append(
                f"<strong>{k.upper()}</strong>: ${rate_usd_per_day:,.2f}/day"
            )
    rate_summary_html = (
        " &nbsp;|&nbsp; ".join(rate_chips) if rate_chips else ""
    )

    stale_banner = stale_data_banner_html(meta.get("data_freshness"))
    if stale_banner:
        st.markdown(stale_banner, unsafe_allow_html=True)

    if rate_summary_html:
        st.markdown(
            f"""
        <div style="background: var(--secondary-background-color, rgba(13, 148, 136, 0.08)); border: 1px solid rgba(148, 163, 184, 0.25); border-left: 4px solid #0D9488; padding: 8px 14px; margin-bottom: 14px; font-size: 0.82rem; color: var(--text-color, inherit);">
            <strong>BDI-CALIBRATED ASSUMPTION DAILY RATES (ESTIMATES — NOT LIVE CHARTER QUOTES OR BALTIC SUB-INDICES):</strong> &nbsp;{rate_summary_html}
        </div>
        """,
            unsafe_allow_html=True,
        )

    # 1. Optimal Market Entry Timing Card (TOP OF TAB)
    _render_timing_card(market_timing, horizon_days)

    # 2. Freight Rate Forecast & Entry Window
    st.markdown(
        '<div class="section-title"><span>Freight Rate Forecast & Entry Window</span>'
        '<span class="section-subtitle">Composite BDI forecast curve with 80% confidence band and highlighted entry window</span></div>',
        unsafe_allow_html=True,
    )

    forecast_df = (
        pd.DataFrame(forecast)
        if forecast
        else pd.DataFrame(
            columns=["ds", "yhat", "yhat_lower", "yhat_upper"]
        )
    )
    if not forecast_df.empty and "ds" in forecast_df.columns:
        forecast_df["date"] = pd.to_datetime(forecast_df["ds"])
    else:
        forecast_df["date"] = pd.Series(dtype="datetime64[ns]")

    chart_rendered = False
    try:
        f_df = forecast_df.copy()

        band = alt.Chart(f_df).mark_area(
            opacity=0.20, color="#94A3B8"
        ).encode(
            x=alt.X(
                "date:T",
                title="Timeline",
                axis=alt.Axis(format="%b %d", labelAngle=-30),
            ),
            y=alt.Y("yhat_lower:Q", title="Baltic Dry Index (BDI)"),
            y2="yhat_upper:Q",
        )

        line = alt.Chart(f_df).mark_line(
            color="#0D9488", strokeWidth=2.6
        ).encode(
            x="date:T",
            y=alt.Y("yhat:Q"),
            tooltip=[
                alt.Tooltip("ds:N", title="Date"),
                alt.Tooltip("yhat:Q", title="Forecast (BDI)", format=",.0f"),
                alt.Tooltip(
                    "yhat_lower:Q", title="Lower (80%)", format=",.0f"
                ),
                alt.Tooltip(
                    "yhat_upper:Q", title="Upper (80%)", format=",.0f"
                ),
            ],
        )

        chart_layers = [band]

        if (
            market_timing
            and market_timing.get("recommended_window_start")
            and market_timing.get("reason_code")
            not in {"STALE_DATA", "NO_TIMING_EDGE"}
        ):
            w_start = market_timing["recommended_window_start"]
            w_end = market_timing["recommended_window_end"]
            w_verdict = market_timing.get("verdict", "CHARTER NOW")
            w_color = (
                "#0D9488"
                if w_verdict == "CHARTER NOW"
                else (
                    "#D97706"
                    if w_verdict == "WAIT FOR WINDOW"
                    else "#64748B"
                )
            )

            w_df = pd.DataFrame(
                [
                    {
                        "start": pd.to_datetime(w_start),
                        "end": pd.to_datetime(w_end),
                        "label": f"Optimal Entry Window: {w_start} to {w_end} ({w_verdict})",
                    }
                ]
            )

            rect = alt.Chart(w_df).mark_rect(
                opacity=0.20, color=w_color
            ).encode(
                x="start:T",
                x2="end:T",
                tooltip=[alt.Tooltip("label:N", title="Optimal Window")],
            )
            r1 = alt.Chart(w_df).mark_rule(
                color=w_color, strokeDash=[4, 4], strokeWidth=1.5
            ).encode(x="start:T")
            r2 = alt.Chart(w_df).mark_rule(
                color=w_color, strokeDash=[4, 4], strokeWidth=1.5
            ).encode(x="end:T")
            chart_layers.extend([rect, r1, r2])

        chart_layers.append(line)

        forecast_chart = (
            alt.layer(*chart_layers)
            .properties(height=340)
            .configure_view(strokeWidth=0)
            .configure_axis(
                labelFontSize=11,
                titleFontSize=12,
                gridColor="rgba(148, 163, 184, 0.15)",
            )
        )

        st.altair_chart(forecast_chart, width="stretch")
        chart_rendered = True

    except Exception:
        chart_rendered = False

    if not chart_rendered and not forecast_df.empty:
        fallback_df = forecast_df.set_index("date").rename(
            columns={
                "yhat": "Forecast",
                "yhat_lower": "Lower (80%)",
                "yhat_upper": "Upper (80%)",
            }
        )
        st.line_chart(
            fallback_df[["Forecast", "Lower (80%)", "Upper (80%)"]],
            color=["#0D9488", "#94A3B8", "#94A3B8"],
            width="stretch",
        )

    mcol1, mcol2, mcol3 = st.columns(3)
    if not forecast_df.empty and "yhat" in forecast_df.columns:
        c_val = float(forecast_df["yhat"].iloc[0])
        m_val = float(forecast_df["yhat"].iloc[:30].mean())
        e_val = float(forecast_df["yhat"].iloc[-1])
        delta_val = e_val - c_val
    else:
        c_val = m_val = e_val = delta_val = 0.0

    with mcol1:
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">Current Forecast Baseline</div>
            <div class="metric-value">{c_val:,.0f} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">BDI</span></div>
            <div class="metric-subtext">Day 1 forward estimate</div>
        </div>
        """,
            unsafe_allow_html=True,
        )

    with mcol2:
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">30-Day Mean Expectation</div>
            <div class="metric-value">{m_val:,.0f} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">BDI</span></div>
            <div class="metric-subtext">Near-term operational benchmark</div>
        </div>
        """,
            unsafe_allow_html=True,
        )

    with mcol3:
        delta_color = "#0D9488" if delta_val >= 0 else "#DC2626"
        delta_sign = "+" if delta_val >= 0 else ""
        st.markdown(
            f"""
        <div class="metric-box">
            <div class="metric-label">Horizon Terminal Value</div>
            <div class="metric-value">{e_val:,.0f} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">BDI</span></div>
            <div class="metric-subtext" style="color: {delta_color}; font-weight: 600;">{delta_sign}{delta_val:,.0f} BDI over {horizon_days}d</div>
        </div>
        """,
            unsafe_allow_html=True,
        )

    st.markdown(
        "<div style='margin-bottom: 20px;'></div>",
        unsafe_allow_html=True,
    )

    # 3. Per-Vessel-Class Rate & Voyage Cost Breakdown
    st.markdown(
        '<div class="section-title"><span>Per-Vessel-Class Freight Rate Breakdown</span>'
        '<span class="section-subtitle">Direct voyage cost estimates and mapped Baltic sub-index</span></div>',
        unsafe_allow_html=True,
    )

    custom_tce_usd_per_day = st.number_input(
        "Custom Daily Charter Rate (USD/day, optional)",
        min_value=0.0,
        max_value=500000.0,
        value=0.0,
        step=500.0,
        format="%.0f",
        help=(
            "Enter a positive USD/day TCE quote to override charter hire. "
            "Leave at 0 to use unverified scenario assumptions."
        ),
        key="ct_custom_tce_usd_per_day",
    )

    avg_bdi = meta.get("avg_bdi_forecast")
    if avg_bdi is None and forecast:
        avg_bdi = sum(point.get("yhat", 0.0) for point in forecast) / len(
            forecast
        )
    if avg_bdi is None:
        avg_bdi = 0.0

    custom_tce_override = (
        float(custom_tce_usd_per_day) if custom_tce_usd_per_day > 0 else None
    )
    estimate_result = None
    estimate_error = None
    try:
        estimate_result = estimate_direct_voyage_scenarios(
            cargo_qty,
            origin,
            destination,
            avg_bdi,
            custom_tce_usd_per_day=custom_tce_override,
        )
    except Exception as exc:
        estimate_error = str(exc)

    if estimate_result is not None:
        cost_basis = estimate_result["cost_basis"]
        cost_basis_label = estimate_result["cost_basis_label"]
        if custom_tce_override is None:
            disclosure_detail = (
                "Direct voyage estimates use unverified scenario assumptions from "
                "<code>data/reference/optimizer_assumptions.json</code> "
                "(BDI-to-TCE factor, bunker price, port costs, congestion, and "
                "demurrage). These are planning estimates, not market quotes."
            )
        else:
            disclosure_detail = (
                "Charter hire uses your custom daily TCE quote. Bunker, port, "
                "demurrage, and voyage duration assumptions still come from "
                "unverified scenario assumptions in "
                "<code>data/reference/optimizer_assumptions.json</code>."
            )
        st.markdown(
            f"""
            <div class="disclosure-card">
                <strong>VOYAGE COST BASIS: {escape(cost_basis_label)} (cost_basis: {escape(cost_basis)}):</strong>
                {disclosure_detail}
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif estimate_error:
        st.warning(f"Voyage cost scenarios unavailable: {estimate_error}")

    scenarios = (
        estimate_result.get("scenarios", {}) if estimate_result else {}
    )
    cost_basis_label = (
        estimate_result.get("cost_basis_label", "N/A")
        if estimate_result
        else "N/A"
    )
    rate_rows = []
    for v in vessels:
        v_class = v.get("vessel_class", "")
        sub_idx = v.get("rate_index", "BDI")
        scenario = scenarios.get(v_class, {})
        is_feas = v.get("feasible", False)
        if estimate_result is not None and scenario.get("feasible"):
            r_per_t = scenario.get("landed_freight_usd_per_t")
            day_rate = scenario.get("tce_usd_per_day")
            tot_cost = scenario.get("total_cost_usd")
        else:
            r_per_t = None
            day_rate = None
            tot_cost = None

        rate_rows.append(
            {
                "Vessel Class": v_class,
                "Capacity Range": f"{v.get('dwt_min', 0):,} – {v.get('dwt_max', 0):,} DWT",
                "Composite BDI Index": sub_idx,
                "Freight Rate ($/t)": _format_usd_or_na(r_per_t, suffix="/t"),
                "Daily Charter Rate": _format_usd_or_na(
                    day_rate, decimals=0, suffix="/day"
                ),
                "Est. Voyage Cost": _format_usd_or_na(tot_cost, decimals=0),
                "Cost Basis": cost_basis_label,
                "Feasibility": (
                    "FEASIBLE" if is_feas else "INFEASIBLE (See Tab 2)"
                ),
            }
        )
    st.dataframe(pd.DataFrame(rate_rows), width="stretch", hide_index=True)

    st.markdown(
        "<div style='margin-bottom: 20px;'></div>",
        unsafe_allow_html=True,
    )

    # 4. Voyage Operational Breakdown
    st.markdown(
        '<div class="section-title"><span>Voyage Operational Breakdown</span>'
        '<span class="section-subtitle">Transit durations, berth handling, and turnaround modeling</span></div>',
        unsafe_allow_html=True,
    )

    route_dist = meta.get("route_distance_nm")
    adj_dist = meta.get("route_adjusted_distance_nm")
    route_speed_knots = meta.get("route_speed_knots")
    sea_days = meta.get("route_sea_days")
    berth_days = meta.get("berth_days")
    cong_days = meta.get("congestion_days")
    total_days = meta.get("total_voyage_days")

    if route_dist:
        route_adjustment_factor = meta.get("route_adjustment_factor", 1.0)
        if route_adjustment_factor == 1.0:
            route_distance_subtext = "Cached searoute sea-lane distance"
        else:
            route_distance_subtext = (
                f"Haversine fallback: {route_dist:,} nm (1.10x factor)"
            )
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Route Distance</div>
                    <div class="metric-value">{adj_dist:,} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">nm</span></div>
                    <div class="metric-subtext">{route_distance_subtext}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c2:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Sailing Duration</div>
                    <div class="metric-value">{sea_days} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">days</span></div>
                    <div class="metric-subtext">{f"Laden transit @ {float(route_speed_knots):.1f} knots" if isinstance(route_speed_knots, (int, float)) else "Laden transit @ per-class assumed speed"}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c3:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Berth Handling</div>
                    <div class="metric-value">{berth_days} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">days</span></div>
                    <div class="metric-subtext">Load + discharge handling</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c4:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Total Turnaround</div>
                    <div class="metric-value">{total_days} <span style="font-size: 0.85rem; font-weight: 500; color: var(--text-color, #94A3B8); opacity: 0.8;">days</span></div>
                    <div class="metric-subtext">Includes {cong_days}d congestion estimate</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
