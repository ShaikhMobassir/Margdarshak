"""Tab 3: market, seasonal, FX, and fleet-utilization risk analysis."""

import altair as alt
import pandas as pd
import streamlit as st

from frontend.styles import make_sparkline_svg


def _badge_html(t_label):
    t_str = str(t_label).strip()
    tl = t_str.lower()
    if "severe" in tl:
        return (
            '<span style="background: rgba(220, 38, 38, 0.15); '
            "color: #EF4444; border: 1px solid #DC2626; padding: 2px 8px; "
            "font-weight: 700; font-size: 0.72rem; "
            f'text-transform: uppercase;">{t_str}</span>'
        )
    if "high" in tl:
        return (
            '<span style="background: rgba(234, 88, 12, 0.15); '
            "color: #F97316; border: 1px solid #EA580C; padding: 2px 8px; "
            "font-weight: 700; font-size: 0.72rem; "
            f'text-transform: uppercase;">{t_str}</span>'
        )
    if "moderate" in tl:
        return (
            '<span style="background: rgba(217, 119, 6, 0.15); '
            "color: #F59E0B; border: 1px solid #D97706; padding: 2px 8px; "
            "font-weight: 700; font-size: 0.72rem; "
            f'text-transform: uppercase;">{t_str}</span>'
        )
    if "unavail" in tl or "error" in tl:
        return (
            '<span style="background: rgba(148, 163, 184, 0.15); '
            "color: var(--text-color, #94A3B8); border: 1px solid #64748B; "
            "padding: 2px 8px; font-weight: 700; font-size: 0.72rem; "
            f'text-transform: uppercase;">{t_str}</span>'
        )
    return (
        '<span style="background: rgba(13, 148, 136, 0.15); '
        "color: #14B8A6; border: 1px solid #0D9488; padding: 2px 8px; "
        "font-weight: 700; font-size: 0.72rem; "
        f'text-transform: uppercase;">{t_str}</span>'
    )


def render_risk_analysis_tab(data):
    forecast = data.get("forecast", [])
    risk_analysis = data.get("risk_analysis", {})
    idle_flags = data.get("idle_time_flags", [])

    verdict = risk_analysis.get("overall_verdict", "Low")
    pct_flagged = risk_analysis.get("pct_days_flagged", 0.0)
    peak_info = risk_analysis.get("peak_volatility", {})
    peak_val = peak_info.get("value", 0.0)
    peak_dt = peak_info.get("date", "N/A")
    realized_vol_30d = risk_analysis.get("realized_volatility_30d_pct")
    first_mod = (
        risk_analysis.get("first_moderate_date") or "None in window"
    )
    trend = risk_analysis.get("volatility_trend", "stable")
    recommendation = risk_analysis.get(
        "recommendation",
        "Standard contracting terms are appropriate.",
    )
    daily_vol = risk_analysis.get("daily_volatility", [])
    daily_flags = risk_analysis.get("daily_flags", [])

    composite_score = risk_analysis.get("composite_score")
    composite_tier = risk_analysis.get("composite_tier", verdict)
    display_tier = (
        composite_tier if composite_score is not None else verdict
    )
    verdict_lower = display_tier.lower().replace("-", "")

    if "severe" in verdict_lower:
        card_cls = "severe"
        spark_color = "#DC2626"
    elif "high" in verdict_lower:
        card_cls = "high"
        spark_color = "#EA580C"
    elif "moderate" in verdict_lower:
        card_cls = "moderate"
        spark_color = "#D97706"
    else:
        card_cls = "low"
        spark_color = "#0D9488"

    forecast_spark_vals = [
        float(point["yhat"])
        for point in (forecast or [])
        if isinstance(point, dict) and point.get("yhat") is not None
    ]
    if forecast_spark_vals:
        spark_svg = make_sparkline_svg(
            forecast_spark_vals, width=120, height=24, color=spark_color
        )
    else:
        spark_svg = ""

    headline_title = (
        f"COMPOSITE RISK VERDICT: {display_tier.upper()} RISK ({composite_score:.1f}/100)"
        if composite_score is not None
        else f"OVERALL VERDICT: {verdict.upper()} RISK"
    )

    st.markdown(
        f"""
        <div class="verdict-banner {card_cls}" style="padding: 22px 26px;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;">
                <span class="verdict-badge {card_cls}">{headline_title}</span>
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 0.74rem; color: var(--text-color, #94A3B8); opacity: 0.85; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;">
                        RATE TRAJECTORY:
                    </span>
                    {spark_svg}
                </div>
            </div>
            <div class="verdict-rec" style="font-size: 1.02rem; font-weight: 500;">{recommendation}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="section-title"><span>Multi-Criteria Risk Scorecard</span>'
        '<span class="section-subtitle">Weighted composite evaluation across market, seasonal, currency & fleet dimensions</span></div>',
        unsafe_allow_html=True,
    )

    crit = risk_analysis.get("criteria", {})
    crit_market = crit.get("market_volatility", {})
    crit_seasonal = crit.get("seasonal_cyclone", {})
    crit_fx = crit.get("currency_fx", {})
    crit_idle = crit.get("idle_utilization", {})

    seasonal_info = risk_analysis.get("seasonal_risk", {})
    fx_info = risk_analysis.get("fx_risk", {})
    idle_info = risk_analysis.get("idle_risk", {})

    mc1, mc2, mc3, mc4 = st.columns(4)

    with mc1:
        m_tier = crit_market.get("tier", "Low")
        m_score = crit_market.get("score", 25.0)
        m_weight_eff = crit_market.get("effective_weight", 0.40) * 100.0
        realized_vol_str = (
            f"30d Realized Vol: <strong>{realized_vol_30d:.2f}% std</strong><br>"
            if realized_vol_30d is not None
            else ""
        )
        st.markdown(
            f"""
            <div class="metric-box">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div class="metric-label" style="margin-bottom: 0;">1. Market Volatility</div>
                    {_badge_html(m_tier)}
                </div>
                <div class="metric-value" style="font-size: 1.35rem;">{m_score:.0f}<span style="font-size: 0.82rem; color: var(--text-color, #94A3B8); opacity: 0.8; font-weight: 500;">/100</span></div>
                <div class="metric-subtext">
                    Weight: <strong>40%</strong> (Active: {m_weight_eff:.1f}%)<br>
                    {realized_vol_str}Peak Volatility: <strong>{peak_val:.1f}%</strong> ({peak_dt})<br>
                    Flagged Days: <strong>{pct_flagged:.0f}%</strong> ({trend.upper()})<br>
                    <span style="font-size: 0.70rem; color: var(--text-color, #94A3B8); opacity: 0.7;">Source: Baltic Dry Index (Realized 30d Returns + ARIMA Forecast)</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with mc2:
        s_tier = seasonal_info.get("tier", "Low")
        s_score = seasonal_info.get("score", 25)
        s_weight_eff = crit_seasonal.get("effective_weight", 0.30) * 100.0
        s_state = seasonal_info.get("state", "Odisha")
        s_peak = seasonal_info.get("peak_month_name", "October")
        s_overlap = (
            "Peak Month Overlap"
            if seasonal_info.get("overlaps_peak")
            else (
                "Season Overlap"
                if seasonal_info.get("overlaps_season")
                else "Off-Season Window"
            )
        )
        st.markdown(
            f"""
            <div class="metric-box">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div class="metric-label" style="margin-bottom: 0;">2. Seasonal / Cyclone</div>
                    {_badge_html(s_tier)}
                </div>
                <div class="metric-value" style="font-size: 1.35rem;">{s_score:.0f}<span style="font-size: 0.82rem; color: var(--text-color, #94A3B8); opacity: 0.8; font-weight: 500;">/100</span></div>
                <div class="metric-subtext">
                    Weight: <strong>30%</strong> (Active: {s_weight_eff:.1f}%)<br>
                    Port State: <strong>{s_state}</strong><br>
                    Peak Landfall: <strong>{s_peak}</strong> ({s_overlap})<br>
                    <span style="font-size: 0.70rem; color: var(--text-color, #94A3B8); opacity: 0.7;">Source: IMD / RSMC New Delhi Climatology</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with mc3:
        fx_status = fx_info.get("status", "available")
        fx_tier = fx_info.get("tier", "Low")
        fx_score = fx_info.get("score")
        fx_weight_eff = crit_fx.get("effective_weight", 0.20) * 100.0
        fx_vol = fx_info.get("rolling_30d_volatility_pct")
        fx_rate = fx_info.get("latest_rate")

        if fx_status == "available" and fx_score is not None:
            fx_badge_str = _badge_html(fx_tier)
            fx_score_str = (
                f"{fx_score:.0f}"
                "<span style='font-size: 0.82rem; color: var(--text-color, #94A3B8); opacity: 0.8; font-weight: 500;'>/100</span>"
            )
            fx_vol_str = (
                f"{fx_vol:.2f}% std" if fx_vol is not None else "N/A"
            )
            fx_rate_str = (
                f"₹{fx_rate:.2f}/$" if fx_rate is not None else "N/A"
            )
            fx_sub_str = (
                f"Weight: <strong>20%</strong> (Active: {fx_weight_eff:.1f}%)<br>"
                f"30d Daily Vol: <strong>{fx_vol_str}</strong><br>"
                f"Latest Rate: <strong>{fx_rate_str}</strong><br>"
                "<span style='font-size: 0.70rem; color: var(--text-color, #94A3B8); opacity: 0.7;'>Source: Frankfurter API (live, central bank rates)</span>"
            )
        else:
            fx_badge_str = _badge_html("DATA UNAVAILABLE")
            fx_score_str = (
                "<span style='font-size: 1.05rem; color: var(--text-color, "
                "#94A3B8); opacity: 0.7;'>N/A</span>"
            )
            fx_sub_str = (
                "Weight: <strong>20% (Reallocated)</strong><br>"
                "Status: <strong>Live API Unavailable</strong><br>"
                "Central bank rates unreachable / timed out<br>"
                "<span style='font-size: 0.70rem; color: var(--text-color, #94A3B8); opacity: 0.7;'>Source: Frankfurter API (live)</span>"
            )

        st.markdown(
            f"""
            <div class="metric-box">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div class="metric-label" style="margin-bottom: 0;">3. Currency / FX (USD/INR)</div>
                    {fx_badge_str}
                </div>
                <div class="metric-value" style="font-size: 1.35rem;">{fx_score_str}</div>
                <div class="metric-subtext">{fx_sub_str}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with mc4:
        i_tier = idle_info.get("tier", "Low")
        i_score = idle_info.get("score", 25.0)
        i_weight_eff = crit_idle.get("effective_weight", 0.10) * 100.0
        i_util = idle_info.get("utilization_pct")
        i_util_str = f"{i_util:.1f}%" if i_util is not None else "N/A"
        st.markdown(
            f"""
            <div class="metric-box">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <div class="metric-label" style="margin-bottom: 0;">4. Fleet Utilization</div>
                    {_badge_html(i_tier)}
                </div>
                <div class="metric-value" style="font-size: 1.35rem;">{i_score:.0f}<span style="font-size: 0.82rem; color: var(--text-color, #94A3B8); opacity: 0.8; font-weight: 500;">/100</span></div>
                <div class="metric-subtext">
                    Weight: <strong>10%</strong> (Active: {i_weight_eff:.1f}%)<br>
                    Load Factor: <strong>{i_util_str}</strong> capacity<br>
                    Flags: <strong>{len(idle_flags)}</strong> contract advisory flag(s)<br>
                    <span style="font-size: 0.70rem; color: var(--text-color, #94A3B8); opacity: 0.7;">Source: Vessel specs & voyage geometry</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        '<div class="section-title"><span>Actionable Volatility Metrics</span>'
        '<span class="section-subtitle">Forward market exposure thresholds and cutoff dates</span></div>',
        unsafe_allow_html=True,
    )

    rk1, rk2, rk3, rk4 = st.columns(4)
    with rk1:
        st.markdown(
            f"""
            <div class="metric-box">
                <div class="metric-label">Peak Volatility</div>
                <div class="metric-value">{peak_val:.1f}%</div>
                <div class="metric-subtext">Peak Date: <strong>{peak_dt}</strong></div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with rk2:
        st.markdown(
            f"""
            <div class="metric-box">
                <div class="metric-label">Action Cutoff Date</div>
                <div class="metric-value" style="font-size: 1.25rem;">{first_mod}</div>
                <div class="metric-subtext">First day crossing Moderate tier (≥15%)</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with rk3:
        st.markdown(
            f"""
            <div class="metric-box">
                <div class="metric-label">Elevated Volatility Days</div>
                <div class="metric-value">{pct_flagged:.0f}%</div>
                <div class="metric-subtext">{len(daily_flags)} of {len(forecast)} horizon days flagged</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with rk4:
        trend_label = (
            "INCREASING"
            if trend == "increasing"
            else ("DECREASING" if trend == "decreasing" else "STABLE")
        )
        st.markdown(
            f"""
            <div class="metric-box">
                <div class="metric-label">Volatility Trend</div>
                <div class="metric-value" style="font-size: 1.25rem;">{trend_label}</div>
                <div class="metric-subtext">Confidence-band width slope</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        "<div style='margin-bottom: 20px;'></div>",
        unsafe_allow_html=True,
    )

    if daily_vol:
        st.markdown(
            '<div class="section-title"><span>Volatility Profile Across Forecast Horizon</span>'
            '<span class="section-subtitle">Confidence band width as percentage of expected freight rate</span></div>',
            unsafe_allow_html=True,
        )

        vol_df = pd.DataFrame(daily_vol)
        vol_df["date"] = pd.to_datetime(vol_df["date"])

        try:
            max_vol = (
                float(vol_df["volatility_pct"].max())
                if not vol_df.empty
                else 25.0
            )
            y_max = max(28.0, max_vol + 4.0)

            vol_line = alt.Chart(vol_df).mark_line(
                color="#0D9488", strokeWidth=2.6
            ).encode(
                x=alt.X(
                    "date:T",
                    title="Forecast Date",
                    axis=alt.Axis(format="%b %d", labelAngle=-30),
                ),
                y=alt.Y(
                    "volatility_pct:Q",
                    title="Uncertainty Spread (% of Freight Rate)",
                    scale=alt.Scale(domain=[0, y_max]),
                ),
                tooltip=[
                    alt.Tooltip(
                        "date:T", title="Date", format="%Y-%m-%d"
                    ),
                    alt.Tooltip(
                        "volatility_pct:Q",
                        title="Volatility Spread (%)",
                        format=".1f",
                    ),
                ],
            )

            thresh_df = pd.DataFrame(
                [
                    {
                        "threshold": 15.0,
                        "label": "Moderate Risk Threshold (15.0%)",
                    }
                ]
            )
            thresh_rule = alt.Chart(thresh_df).mark_rule(
                color="#D97706", strokeDash=[6, 4], strokeWidth=2.0
            ).encode(y="threshold:Q")

            thresh_text = alt.Chart(thresh_df).mark_text(
                align="right",
                baseline="bottom",
                dx=-10,
                dy=-6,
                color="#D97706",
                fontSize=11,
                fontWeight="bold",
            ).encode(
                x=alt.value(720),
                y="threshold:Q",
                text="label:N",
            )

            vol_chart = (
                alt.layer(vol_line, thresh_rule, thresh_text)
                .properties(height=280)
                .configure_view(strokeWidth=0)
                .configure_axis(
                    labelFontSize=11,
                    titleFontSize=12,
                    gridColor="rgba(148, 163, 184, 0.15)",
                )
            )

            st.altair_chart(vol_chart, width="stretch")

        except Exception:
            fallback_chart_df = vol_df.set_index("date")
            fallback_chart_df["Moderate Threshold (15%)"] = 15.0
            st.line_chart(
                fallback_chart_df[
                    ["volatility_pct", "Moderate Threshold (15%)"]
                ],
                color=["#0D9488", "#D97706"],
                width="stretch",
            )

    if idle_flags:
        st.markdown(
            '<div class="section-title"><span>Contracting Strategy & Fleet Guidance</span>'
            '<span class="section-subtitle">Operational chartering terms based on rate momentum & parcel size</span></div>',
            unsafe_allow_html=True,
        )
        for f in idle_flags:
            f_type = f.get("type", "")
            f_msg = f.get("message", "")
            if f_type == "under_utilization":
                st.markdown(
                    f"""
                    <div class="custom-callout warning">
                        <strong>CAPACITY UNDER-UTILIZATION:</strong> {f_msg}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif f_type == "declining_market":
                st.markdown(
                    f"""
                    <div class="custom-callout info">
                        <strong>DOWNWARD RATE MOMENTUM (SPOT ADVISORY):</strong> {f_msg}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif f_type == "rising_market":
                st.markdown(
                    f"""
                    <div class="custom-callout info">
                        <strong>UPWARD RATE MOMENTUM (COA ADVISORY):</strong> {f_msg}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"""
                    <div class="custom-callout neutral">
                        <strong>STRATEGY ADVISORY:</strong> {f_msg}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    st.markdown(
        "<div style='margin-top: 10px;'></div>",
        unsafe_allow_html=True,
    )
    with st.expander(
        f"View Detailed Day-by-Day Volatility Log ({len(daily_flags)} flagged days)",
        expanded=False,
    ):
        if daily_flags:
            flag_rows = []
            for df_item in daily_flags:
                flag_rows.append(
                    {
                        "Date": df_item["date"],
                        "Band Width": f"{df_item['volatility_pct']:.1f}%",
                        "Severity Tier": df_item["tier"].upper(),
                        "Advisory": df_item["message"],
                    }
                )
            st.dataframe(
                pd.DataFrame(flag_rows), width="stretch", hide_index=True
            )
        else:
            st.write(
                "All forecast dates remain below the 15% volatility threshold."
            )
