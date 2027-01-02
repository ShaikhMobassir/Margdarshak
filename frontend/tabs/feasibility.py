"""Tab 2: vessel feasibility, port constraints, and maritime route map."""

import pandas as pd
import pydeck as pdk
import streamlit as st


def get_maritime_route_data(
    origin_name,
    dest_name,
    origin_lat,
    origin_lon,
    dest_lat,
    dest_lon,
):
    """Construct maritime shipping corridors with waypoints and chokepoints."""
    orig_pt = [origin_lon, origin_lat]
    dest_pt = [dest_lon, dest_lat]

    dondra_head = [80.80, 5.70]
    east_sri_lanka = [82.20, 8.50]
    south_bob = [83.50, 13.00]
    six_degree = [94.50, 6.00]
    central_bob = [88.00, 12.50]
    chokepoints = []

    if "Newcastle" in origin_name:
        corridor_name = "Cape Leeuwin & Southern Ocean Bulk Route"
        waypoints = [
            orig_pt,
            [151.60, -34.50],
            [150.20, -37.80],
            [148.00, -39.30],
            [145.00, -39.80],
            [142.50, -39.80],
            [135.00, -37.50],
            [125.00, -36.00],
            [115.00, -35.20],
            [112.00, -33.00],
            [105.00, -25.00],
            [98.00, -15.00],
            [90.00, -3.00],
            [84.00, 4.00],
            dondra_head,
            east_sri_lanka,
            south_bob,
            dest_pt,
        ]
        chokepoints = [
            {
                "name": "Maritime Chokepoint: Bass Strait",
                "lon": 145.00,
                "lat": -39.80,
            },
            {
                "name": "Strategic Turning Point: Cape Leeuwin",
                "lon": 115.00,
                "lat": -35.20,
            },
            {
                "name": "Navigational Waypoint: Dondra Head (Sri Lanka)",
                "lon": 80.80,
                "lat": 5.70,
            },
        ]
    elif "Nacala" in origin_name:
        corridor_name = (
            "Mozambique Channel & Equatorial Indian Ocean Transit"
        )
        waypoints = [
            orig_pt,
            [42.00, -13.00],
            [44.00, -11.00],
            [49.00, -8.00],
            [55.00, -4.50],
            [65.00, 0.00],
            [73.50, 2.50],
            dondra_head,
            east_sri_lanka,
            south_bob,
            dest_pt,
        ]
        chokepoints = [
            {
                "name": "Transit Channel: Mozambique Channel",
                "lon": 44.00,
                "lat": -11.00,
            },
            {
                "name": "Equatorial Crossing: Central Indian Ocean",
                "lon": 65.00,
                "lat": 0.00,
            },
            {
                "name": "Navigational Waypoint: Dondra Head (Sri Lanka)",
                "lon": 80.80,
                "lat": 5.70,
            },
        ]
    elif "Tanjung Bara" in origin_name:
        corridor_name = (
            "Makassar Strait, Sunda Strait & Six Degree Channel"
        )
        waypoints = [
            orig_pt,
            [118.20, -1.50],
            [117.50, -4.20],
            [114.50, -5.50],
            [110.00, -5.80],
            [106.50, -5.90],
            [105.70, -6.05],
            [104.50, -6.60],
            [99.50, -3.50],
            [95.50, 0.50],
            [93.80, 4.50],
            six_degree,
            central_bob,
            dest_pt,
        ]
        chokepoints = [
            {
                "name": "Strategic Strait: Makassar Strait",
                "lon": 118.20,
                "lat": -1.50,
            },
            {
                "name": "Strategic Strait: Sunda Strait",
                "lon": 105.70,
                "lat": -6.05,
            },
            {
                "name": "Strategic Chokepoint: Six Degree Channel",
                "lon": 94.50,
                "lat": 6.00,
            },
        ]
    elif "Vostochny" in origin_name:
        corridor_name = (
            "Tsushima, Singapore & Malacca Straits Shipping Lane"
        )
        waypoints = [
            orig_pt,
            [131.50, 39.00],
            [130.00, 36.00],
            [129.20, 34.20],
            [125.00, 30.50],
            [122.50, 25.50],
            [118.50, 22.00],
            [114.00, 16.00],
            [110.00, 10.00],
            [106.00, 3.50],
            [104.20, 1.30],
            [103.80, 1.20],
            [101.50, 2.70],
            [98.50, 4.50],
            six_degree,
            central_bob,
            dest_pt,
        ]
        chokepoints = [
            {
                "name": "Strategic Strait: Tsushima Strait",
                "lon": 129.20,
                "lat": 34.20,
            },
            {
                "name": "Major Chokepoint: Singapore Strait",
                "lon": 103.80,
                "lat": 1.20,
            },
            {
                "name": "Strategic Chokepoint: Malacca Strait",
                "lon": 101.50,
                "lat": 2.70,
            },
            {
                "name": "Exit Chokepoint: Six Degree Channel",
                "lon": 94.50,
                "lat": 6.00,
            },
        ]
    elif "Hampton Roads" in origin_name:
        corridor_name = "Gibraltar, Suez Canal & Red Sea Maritime Route"
        waypoints = [
            orig_pt,
            [-75.50, 36.80],
            [-60.00, 36.50],
            [-40.00, 36.00],
            [-20.00, 36.00],
            [-9.00, 36.00],
            [-5.50, 35.95],
            [3.00, 37.00],
            [15.00, 36.00],
            [26.00, 34.00],
            [32.35, 31.30],
            [32.55, 29.95],
            [33.50, 27.50],
            [38.00, 20.00],
            [43.30, 12.60],
            [48.00, 12.50],
            [60.00, 11.00],
            [73.00, 7.50],
            dondra_head,
            east_sri_lanka,
            south_bob,
            dest_pt,
        ]
        chokepoints = [
            {
                "name": "Strategic Strait: Gibraltar",
                "lon": -5.50,
                "lat": 35.95,
            },
            {
                "name": "Canal Chokepoint: Suez Canal",
                "lon": 32.55,
                "lat": 29.95,
            },
            {
                "name": "Strategic Strait: Bab-el-Mandeb",
                "lon": 43.30,
                "lat": 12.60,
            },
            {
                "name": "Navigational Waypoint: Dondra Head (Sri Lanka)",
                "lon": 80.80,
                "lat": 5.70,
            },
        ]
    else:
        corridor_name = "Oceanic Transit Arc"
        mid_lon = (origin_lon + dest_lon) / 2
        mid_lat = min(origin_lat, dest_lat) - 8.0
        waypoints = [orig_pt, [mid_lon, mid_lat], dest_pt]
        chokepoints = []

    return waypoints, chokepoints, corridor_name


def _ballast_draft_for_vessel(vessel):
    if vessel.get("ballast_draft_m") is not None:
        return float(vessel["ballast_draft_m"])
    vessel_class = vessel.get("vessel_class")
    if not vessel_class:
        return None
    try:
        from backend.service import load_reference_data

        vessel_specs, _, _ = load_reference_data()
        spec = vessel_specs.get(vessel_class, {})
        if spec.get("ballast_draft_m") is not None:
            return float(spec["ballast_draft_m"])
    except Exception:
        return None
    return None


def _effective_operational_draft_m(vessel, cargo_qty):
    if vessel.get("effective_draft_m") is not None:
        return float(vessel["effective_draft_m"])
    full_draft_m = vessel.get("draft_m")
    if full_draft_m is None:
        return None
    full_draft_m = float(full_draft_m)
    dwt_max = vessel.get("dwt_max")
    if not dwt_max or dwt_max <= 0:
        return full_draft_m
    load_fraction = min(max(float(cargo_qty) / float(dwt_max), 0.0), 1.0)
    if load_fraction >= 1.0:
        return full_draft_m
    ballast_draft_m = _ballast_draft_for_vessel(vessel)
    if ballast_draft_m is None:
        return full_draft_m
    return ballast_draft_m + (
        (full_draft_m - ballast_draft_m) * load_fraction
    )


def _format_draft_m(value):
    text = f"{value:.2f}".rstrip("0")
    if text.endswith("."):
        text += "0"
    return text


def _format_usd_estimate(value, suffix="", decimals=0):
    if value is None:
        return "N/A"
    return f"${float(value):,.{decimals}f}{suffix}"


def _parcel_below_min_vessel_capacity(vessels, cargo_qty):
    dwt_min_values = [
        float(v["dwt_min"])
        for v in vessels
        if isinstance(v.get("dwt_min"), (int, float))
    ]
    if dwt_min_values and float(cargo_qty) < min(dwt_min_values):
        return True
    if not vessels:
        return False
    found_below_reason = False
    all_below_reason = True
    for vessel in vessels:
        reasons = vessel.get("reasons") or []
        below = any(
            "below vessel minimum capacity" in str(reason).lower()
            for reason in reasons
        )
        found_below_reason = found_below_reason or below
        all_below_reason = all_below_reason and below
    return found_below_reason and all_below_reason


def render_feasibility_tab(
    data,
    cargo_qty,
    origin,
    destination,
    origin_ports,
    dest_ports,
):
    vessels = data.get("vessel_recommendations", [])
    meta = data.get("metadata", {})
    feasible = [v for v in vessels if v["feasible"]]
    infeasible = [v for v in vessels if not v["feasible"]]

    origin_spec = origin_ports.get(origin, {})
    dest_spec = dest_ports.get(destination, {})
    origin_max_draft = float(origin_spec.get("max_draft_m", 16.0))
    dest_max_draft = float(dest_spec.get("max_draft_m", 18.0))

    if feasible:
        top_v = feasible[0]
        effective_draft_m = _effective_operational_draft_m(top_v, cargo_qty)
        operational_draft_label = (
            f"{_format_draft_m(effective_draft_m)}m"
            if effective_draft_m is not None
            else f"{top_v['draft_m']}m"
        )
        st.markdown(
            f"""
            <div class="verdict-banner low" style="padding: 22px 26px;">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;">
                    <span class="verdict-badge low">FEASIBILITY STATUS: COMPLIANT ALLOCATION AVAILABLE</span>
                    <span style="font-size: 0.74rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #10B981;">
                        PHYSICAL CONSTRAINTS SATISFIED — SEE VERIFICATION FLAGS
                    </span>
                </div>
                <div style="font-size: 1.35rem; font-weight: 700; color: var(--text-color, inherit); margin-bottom: 6px;">
                    Primary Recommended Class: <span style="color: #0D9488;">{top_v['vessel_class'].upper()}</span> ({top_v['dwt_min']:,} – {top_v['dwt_max']:,} DWT)
                </div>
                <div class="verdict-rec">
                    Vessel operational draft ({operational_draft_label}) and LOA ({top_v['loa_m']}m) satisfy physical terminal constraints at both <strong>{origin}</strong> (max {origin_max_draft}m draft) and <strong>{destination}</strong> (max {dest_max_draft}m draft{f", max {dest_spec.get('max_vessel_dwt'):,} DWT ceiling" if dest_spec.get('max_vessel_dwt') else ""}). {len(feasible)} of {len(vessels)} evaluated vessel classes are technically viable.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        below_min_capacity = _parcel_below_min_vessel_capacity(vessels, cargo_qty)
        if below_min_capacity:
            capacity_badge = "PARCEL BELOW MINIMUM VESSEL CAPACITY"
            restriction_title = (
                "Cargo Parcel Below Minimum Vessel Class Capacity"
            )
            restriction_detail = (
                f"The cargo parcel ({cargo_qty:,.0f} MT) is smaller than "
                "the minimum deadweight capacity of the smallest evaluated "
                "vessel class. Recommended mitigation: consolidate the "
                "parcel into a larger shipment or evaluate a smaller "
                "coaster/part-cargo vessel."
            )
        else:
            capacity_badge = "BERTH CONSTRAINT BREACH"
            restriction_title = (
                f"Cargo Parcel ({cargo_qty:,.0f} MT) Exceeds Port Physical "
                "Clearances"
            )
            restriction_detail = (
                "Neither origin loading berths nor destination discharge "
                "berths can safely accommodate a single vessel with capacity "
                f"for {cargo_qty:,.0f} MT within permissible draft, LOA, or "
                "beam limits. Recommended mitigation: parcel the shipment "
                "across multiple smaller voyages or reassign to an "
                "alternative deep-water discharge terminal."
            )
        st.markdown(
            f"""
            <div class="verdict-banner severe" style="padding: 22px 26px;">
                <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;">
                    <span class="verdict-badge severe">FEASIBILITY RESTRICTION: NO COMPLIANT SINGLE-VESSEL ALLOCATION</span>
                    <span style="font-size: 0.74rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #EF4444;">
                        {capacity_badge}
                    </span>
                </div>
                <div style="font-size: 1.30rem; font-weight: 700; color: #EF4444; margin-bottom: 6px;">
                    {restriction_title}
                </div>
                <div class="verdict-rec" style="color: #EF4444;">
                    {restriction_detail}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        '<div class="section-title"><span>Vessel Class Allocation & Port Fit</span>'
        '<span class="section-subtitle">Ranked by deadweight capacity and physical compliance</span></div>',
        unsafe_allow_html=True,
    )

    if feasible:
        has_daily_rate = any(
            v.get("daily_charter_rate") is not None for v in feasible
        )
        has_freight_rate = any(
            v.get("rate_per_tonne") is not None for v in feasible
        )
        has_total_cost = any(
            v.get("total_cost") is not None for v in feasible
        )
        if has_daily_rate or has_freight_rate or has_total_cost:
            st.markdown(
                """
                <div class="disclosure-card">
                    <strong>VESSEL COST BASIS: BDI-CALIBRATED ASSUMPTION ESTIMATES (NOT LIVE CHARTER QUOTES):</strong>
                    Daily rates, freight $/t, and voyage costs are BDI-calibrated
                    assumption-based estimates using
                    <code>data/reference/optimizer_assumptions.json</code>, not
                    live broker quotes or Baltic sub-indices.
                </div>
                """,
                unsafe_allow_html=True,
            )
        rows = []
        for v in feasible:
            row = {
                "Vessel Class": v["vessel_class"],
                "Capacity (DWT)": f"{v['dwt_min']:,} – {v['dwt_max']:,} MT",
                "Draft / Beam / LOA": f"{v['draft_m']}m / {v.get('beam_m', '-')}m / {v['loa_m']}m",
                "Speed (knots)": (
                    f"{float(v['speed_knots']):.1f}"
                    if isinstance(v.get("speed_knots"), (int, float))
                    else "-"
                ),
                "Sea Days": f"{v.get('sea_days', v.get('voyage_days', '-'))} d",
                "Berth Days": f"{v.get('berth_days', '-')} d",
            }
            if has_daily_rate:
                row["Est. Daily Rate (USD/day)"] = _format_usd_estimate(
                    v.get("daily_charter_rate"), "/day"
                )
            if has_freight_rate:
                row["Est. Freight ($/t)"] = _format_usd_estimate(
                    v.get("rate_per_tonne"), "/t", decimals=2
                )
            if has_total_cost:
                row["Est. Voyage Cost (USD)"] = _format_usd_estimate(
                    v.get("total_cost")
                )
            row["Allocation Status"] = "FEASIBLE"
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    if infeasible:
        with st.expander(
            f"Review Non-Compliant Vessel Classes ({len(infeasible)})",
            expanded=(not feasible),
        ):
            for v in infeasible:
                reasons_str = "; ".join(
                    v.get("reasons", ["Exceeds port constraints"])
                )
                st.markdown(
                    f"""
                    <div style="border-left: 3px solid #DC2626; padding: 6px 12px; margin-bottom: 6px; background: rgba(220, 38, 38, 0.08); border: 1px solid rgba(220, 38, 38, 0.25); border-left: 3px solid #DC2626; font-size: 0.85rem; color: var(--text-color, inherit);">
                        <strong>{v['vessel_class']}</strong>: {reasons_str}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    st.markdown(
        "<div style='margin-bottom: 20px;'></div>",
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="section-title"><span>Navigational Route & Maritime Sea Lane</span>'
        '<span class="section-subtitle">Real maritime corridors bypassing landmasses via international straits & chokepoints</span></div>',
        unsafe_allow_html=True,
    )

    route_dist = meta.get("route_distance_nm") or 0
    adj_dist = meta.get("route_adjusted_distance_nm") or int(
        route_dist * 1.10
    )
    route_speed_knots = meta.get("route_speed_knots")
    if route_speed_knots is None and feasible:
        route_speed_knots = feasible[0].get("speed_knots")
    sea_days = meta.get("route_sea_days")
    if sea_days is None:
        if isinstance(route_speed_knots, (int, float)) and route_speed_knots:
            sea_days = round(adj_dist / (route_speed_knots * 24), 1)
        else:
            sea_days = "-"
    route_adjustment_factor = meta.get("route_adjustment_factor", 1.0)
    if route_adjustment_factor == 1.0:
        route_distance_subtext = "Cached searoute sea-lane distance"
    else:
        route_distance_subtext = (
            f"Haversine fallback: {route_dist:,} nm (1.10x factor)"
        )

    origin_lat = float(origin_spec.get("lat", 0.0))
    origin_lon = float(origin_spec.get("lon", 0.0))
    dest_lat = float(dest_spec.get("lat", 0.0))
    dest_lon = float(dest_spec.get("lon", 0.0))

    if origin_lat != 0.0 and dest_lat != 0.0:
        try:
            route_path, chokepoints, corridor_name = (
                get_maritime_route_data(
                    origin,
                    destination,
                    origin_lat,
                    origin_lon,
                    dest_lat,
                    dest_lon,
                )
            )

            df_route_path = pd.DataFrame(
                [
                    {
                        "path": route_path,
                        "name": f"{origin} → {destination}",
                        "corridor": corridor_name,
                        "distance": f"{adj_dist:,} nm ({sea_days} Sea Days)",
                    }
                ]
            )

            df_terminals = pd.DataFrame(
                [
                    {
                        "name": f"Loading Terminal: {origin}",
                        "lat": origin_lat,
                        "lon": origin_lon,
                        "color": [13, 148, 136, 240],
                        "radius": 110000,
                    },
                    {
                        "name": f"Discharge Terminal: {destination}",
                        "lat": dest_lat,
                        "lon": dest_lon,
                        "color": [220, 38, 38, 240],
                        "radius": 110000,
                    },
                ]
            )

            path_layer = pdk.Layer(
                "PathLayer",
                data=df_route_path,
                get_path="path",
                get_color=[13, 148, 136, 230],
                width_scale=1,
                width_min_pixels=3,
                get_width=5,
                pickable=True,
                auto_highlight=True,
            )

            terminals_layer = pdk.Layer(
                "ScatterplotLayer",
                data=df_terminals,
                get_position=["lon", "lat"],
                get_color="color",
                get_radius="radius",
                pickable=True,
                auto_highlight=True,
            )

            map_layers = [path_layer, terminals_layer]

            if chokepoints:
                df_cp = pd.DataFrame(
                    [
                        {
                            "name": cp["name"],
                            "lat": cp["lat"],
                            "lon": cp["lon"],
                            "color": [217, 119, 6, 230],
                            "radius": 65000,
                        }
                        for cp in chokepoints
                    ]
                )
                cp_layer = pdk.Layer(
                    "ScatterplotLayer",
                    data=df_cp,
                    get_position=["lon", "lat"],
                    get_color="color",
                    get_radius="radius",
                    pickable=True,
                    auto_highlight=True,
                )
                map_layers.append(cp_layer)

            center_lat = (origin_lat + dest_lat) / 2
            center_lon = (origin_lon + dest_lon) / 2
            if abs(origin_lon - dest_lon) > 180:
                center_lon = ((origin_lon + dest_lon + 360) / 2) % 360

            deck = pdk.Deck(
                layers=map_layers,
                initial_view_state=pdk.ViewState(
                    latitude=center_lat,
                    longitude=center_lon,
                    zoom=1.7,
                    min_zoom=1,
                    max_zoom=10,
                    pitch=0,
                ),
                tooltip={"html": "<strong>{name}</strong><br>{distance}"},
                map_style=None,
            )
            st.pydeck_chart(deck, width="stretch")

        except Exception:
            st.info(
                f"Route: {origin} ({origin_lat:.2f}N, {origin_lon:.2f}E) → "
                f"{destination} ({dest_lat:.2f}N, {dest_lon:.2f}E)"
            )

        n1, n2, n3, n4 = st.columns(4)
        with n1:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Loading Origin</div>
                    <div class="metric-value" style="font-size: 1.10rem;">{origin}</div>
                    <div class="metric-subtext">{origin_lat:.2f}°, {origin_lon:.2f}°</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with n2:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Discharge Port</div>
                    <div class="metric-value" style="font-size: 1.10rem;">{destination}</div>
                    <div class="metric-subtext">{dest_lat:.2f}°, {dest_lon:.2f}°</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with n3:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Route Distance</div>
                    <div class="metric-value" style="font-size: 1.30rem;">{adj_dist:,} nm</div>
                    <div class="metric-subtext">{route_distance_subtext}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with n4:
            st.markdown(
                f"""
                <div class="metric-box">
                    <div class="metric-label">Laden Sea Transit</div>
                    <div class="metric-value" style="font-size: 1.30rem;">{sea_days} days</div>
                    <div class="metric-subtext">{f"Service speed: {float(route_speed_knots):.1f} knots (per-class assumption)" if isinstance(route_speed_knots, (int, float)) else "Per-class assumed service speed"}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
