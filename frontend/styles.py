"""Shared frontend CSS and formatting/HTML helpers."""

from html import escape

CUSTOM_CSS = """
<style>
/* Base typography and container tweaks */
@import url('https://fonts.googleapis.com/css2?family=Lora:ital,wght@0,400;0,700;1,400&family=Inter:wght@400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    color: var(--text-color, #1E293B);
}

/* Medium-style Body text */
.stMarkdown p, .stMarkdown li, div[data-testid="stMarkdownContainer"] > p, div[data-testid="stMarkdownContainer"] > ul {
    font-family: 'Lora', Georgia, serif !important;
    font-size: 20px !important;
    font-weight: 400 !important;
    line-height: 1.6 !important;
    margin-bottom: 1.4rem !important;
}

/* Headings */
.stMarkdown h1, .stMarkdown h2, .stMarkdown h3, .stMarkdown h4, .stMarkdown h5, .stMarkdown h6,
div[data-testid="stMarkdownContainer"] > h1, div[data-testid="stMarkdownContainer"] > h2, div[data-testid="stMarkdownContainer"] > h3 {
    font-family: 'Lora', Georgia, serif !important;
    font-weight: 700 !important;
}
div[data-testid="stMarkdownContainer"] > h1 { font-size: 34px !important; }
div[data-testid="stMarkdownContainer"] > h2 { font-size: 30px !important; }
div[data-testid="stMarkdownContainer"] > h3 { font-size: 26px !important; }

/* Links */
.stMarkdown a, div[data-testid="stMarkdownContainer"] a {
    color: inherit;
    text-decoration: underline !important;
    text-decoration-color: rgba(13, 148, 136, 0.5) !important;
    text-decoration-thickness: 1px !important;
    text-underline-offset: 2px !important;
}
.stMarkdown a:hover, div[data-testid="stMarkdownContainer"] a:hover {
    text-decoration-color: #0D9488 !important;
}

/* Italics */
.stMarkdown em, .stMarkdown i, div[data-testid="stMarkdownContainer"] em, div[data-testid="stMarkdownContainer"] i {
    font-family: 'Lora', Georgia, serif !important;
    font-style: italic !important;
}


/* Allow Streamlit theme to control base background canvas */
.stApp {
    background-color: var(--background-color, transparent);
}

/* Enforce sharp / square borders globally across UI components except buttons */
div, input, select, textarea, .stTabs, [data-baseweb="tab"] {
    border-radius: 0px !important;
}

/* Medium-style pill buttons */
.stButton > button, div[data-testid="stButton"] button {
    border-radius: 999px !important;
    font-weight: 600 !important;
    padding-top: 0.35rem !important;
    padding-bottom: 0.35rem !important;
    padding-left: 1.25rem !important;
    padding-right: 1.25rem !important;
    box-shadow: none !important;
    min-height: 2.2rem !important; 
    line-height: 1.4 !important;
}

/* Clear contrast flat primary button */
.stButton > button[kind="primary"], div[data-testid="stButton"] button[kind="primary"] {
    background: #0D9488 !important;
    color: #FFFFFF !important;
    border: none !important;
}
.stButton > button[kind="primary"]:hover, div[data-testid="stButton"] button[kind="primary"]:hover {
    background: #0F766E !important;
}

/* Clear contrast flat secondary button */
.stButton > button[kind="secondary"], div[data-testid="stButton"] button[kind="secondary"] {
    background: transparent !important;
    color: var(--text-color, #FAFAFA) !important;
    border: 1px solid rgba(250, 250, 250, 0.4) !important;
}
.stButton > button[kind="secondary"]:hover, div[data-testid="stButton"] button[kind="secondary"]:hover {
    background: rgba(250, 250, 250, 0.05) !important;
    border-color: var(--text-color, #FAFAFA) !important;
}

/* Header styling */
.header-container {
    padding-top: 3.5rem;
    padding-bottom: 1.5rem;
    margin-bottom: 3rem;
    color: var(--text-color, #FAFAFA);
}

.header-title {
    font-family: 'Lora', Georgia, serif;
    font-size: 44px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--text-color, #FAFAFA);
    margin: 0 0 1rem 0;
    display: flex;
    align-items: center;
    gap: 12px;
}

.header-tag {
    font-size: 0.70rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    background: #0D9488;
    color: #FFFFFF;
    padding: 4px 10px;
    border-radius: 999px;
}

.header-subtitle {
    font-family: 'Lora', Georgia, serif;
    font-size: 22px;
    color: #94A3B8;
    margin-top: 1rem;
    font-weight: 400;
    letter-spacing: 0.01em;
}

/* Input Form Container (Outside Tabs) */
.input-form-container {
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-left: 4px solid #0D9488;
    border-radius: 0px;
    padding: 10px 18px;
    margin-bottom: 8px;
}

.form-header {
    font-size: 0.78rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-color, inherit);
    margin-bottom: 8px;
    padding-bottom: 4px;
    border-bottom: 1px solid rgba(148, 163, 184, 0.2);
    display: flex;
    justify-content: space-between;
    align-items: center;
}

/* Single Global Benchmark / Disclosure Banners (Outside Tabs) */
.benchmark-card {
    background: var(--secondary-background-color, rgba(13, 148, 136, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-left: 4px solid #0D9488;
    border-radius: 0px;
    padding: 8px 14px;
    margin-bottom: 6px;
    font-size: 0.80rem;
    color: var(--text-color, inherit);
    line-height: 1.4;
}

.disclosure-card {
    background: rgba(217, 119, 6, 0.08);
    border: 1px solid rgba(217, 119, 6, 0.3);
    border-left: 4px solid #D97706;
    border-radius: 0px;
    padding: 8px 14px;
    margin-bottom: 8px;
    font-size: 0.78rem;
    color: var(--text-color, inherit);
    line-height: 1.4;
}

.assessment-strip {
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-left: 4px solid #0D9488;
    border-radius: 0px;
    padding: 8px 16px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}

/* Industrial Streamlit Tabs Overrides - HIGH CONTRAST LIGHT/DARK COMPATIBLE */
.stTabs [data-baseweb="tab-list"] {
    position: sticky;
    top: 0px;
    z-index: 99;
    gap: 8px !important;
    background-color: transparent !important;
    padding: 6px 0px 4px 0px !important;
    border-bottom: 2px solid rgba(148, 163, 184, 0.3) !important;
    margin-bottom: 16px !important;
}

.stTabs [data-baseweb="tab"] {
    height: 44px !important;
    background-color: rgba(148, 163, 184, 0.12) !important;
    border-radius: 4px 4px 0px 0px !important;
    padding: 8px 22px !important;
    border: 1px solid rgba(148, 163, 184, 0.3) !important;
    border-bottom: none !important;
    margin-right: 4px !important;
    cursor: pointer !important;
}

/* Force readable text on all unselected tabs in light and dark */
.stTabs [data-baseweb="tab"],
.stTabs [data-baseweb="tab"] p,
.stTabs [data-baseweb="tab"] div,
.stTabs [data-baseweb="tab"] span {
    color: var(--text-color, currentColor) !important;
    font-weight: 700 !important;
    font-size: 0.94rem !important;
    text-transform: uppercase !important;
    letter-spacing: 0.04em !important;
    opacity: 0.85 !important;
}

.stTabs [data-baseweb="tab"]:hover {
    background-color: rgba(13, 148, 136, 0.15) !important;
    border-color: #0D9488 !important;
}

.stTabs [data-baseweb="tab"]:hover p,
.stTabs [data-baseweb="tab"]:hover div,
.stTabs [data-baseweb="tab"]:hover span {
    color: var(--text-color, currentColor) !important;
    opacity: 1 !important;
}

/* Selected Tab: Vibrant Teal Card with Crisp White Text */
.stTabs [data-baseweb="tab"][aria-selected="true"] {
    background-color: #0D9488 !important;
    border: 1px solid #0D9488 !important;
    border-bottom: none !important;
}

.stTabs [data-baseweb="tab"][aria-selected="true"] p,
.stTabs [data-baseweb="tab"][aria-selected="true"] div,
.stTabs [data-baseweb="tab"][aria-selected="true"] span {
    color: #FFFFFF !important;
    font-weight: 800 !important;
    opacity: 1 !important;
}

.stTabs [data-baseweb="tab-highlight"] {
    background-color: #0D9488 !important;
}

/* Custom Card Container */
.custom-card {
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 0px;
    padding: 20px;
    margin-bottom: 20px;
}

/* Industrial Section Titles */
.section-title {
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--text-color, inherit);
    letter-spacing: 0.04em;
    text-transform: uppercase;
    margin-top: 14px;
    margin-bottom: 14px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 2px solid rgba(148, 163, 184, 0.25);
    padding-bottom: 8px;
}

.section-subtitle {
    font-size: 0.82rem;
    font-weight: 400;
    color: var(--text-color, #94A3B8);
    opacity: 0.75;
    text-transform: none;
    letter-spacing: normal;
}

/* Metric Display Cards */
.metric-box {
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 0px;
    padding: 14px 16px;
    text-align: left;
    height: 100%;
}

.metric-label {
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-color, #94A3B8);
    opacity: 0.8;
    margin-bottom: 4px;
}

.metric-value {
    font-size: 1.55rem;
    font-weight: 700;
    color: var(--text-color, inherit);
    letter-spacing: -0.02em;
    line-height: 1.2;
}

.metric-subtext {
    font-size: 0.76rem;
    color: var(--text-color, #94A3B8);
    opacity: 0.85;
    margin-top: 4px;
}

/* Executive Verdict Banners */
.verdict-banner {
    border-radius: 0px;
    padding: 20px 24px;
    margin-bottom: 20px;
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-left: 6px solid #0D9488;
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
}

.verdict-banner.severe {
    border-left: 6px solid #DC2626;
    background: rgba(220, 38, 38, 0.08);
    border-color: rgba(220, 38, 38, 0.3);
}

.verdict-banner.high {
    border-left: 6px solid #EA580C;
    background: rgba(234, 88, 12, 0.08);
    border-color: rgba(234, 88, 12, 0.3);
}

.verdict-banner.moderate {
    border-left: 6px solid #D97706;
    background: rgba(217, 119, 6, 0.08);
    border-color: rgba(217, 119, 6, 0.3);
}

.verdict-banner.low {
    border-left: 6px solid #0D9488;
    background: rgba(13, 148, 136, 0.08);
    border-color: rgba(13, 148, 136, 0.3);
}

.verdict-badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 0px;
    font-size: 0.76rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin-bottom: 8px;
}

.verdict-badge.severe {
    background: rgba(220, 38, 38, 0.18);
    color: #EF4444;
    border: 1px solid #DC2626;
}

.verdict-badge.high {
    background: rgba(234, 88, 12, 0.18);
    color: #F97316;
    border: 1px solid #EA580C;
}

.verdict-badge.moderate {
    background: rgba(217, 119, 6, 0.18);
    color: #F59E0B;
    border: 1px solid #D97706;
}

.verdict-badge.low {
    background: rgba(13, 148, 136, 0.18);
    color: #14B8A6;
    border: 1px solid #0D9488;
}

.verdict-rec {
    font-size: 0.94rem;
    font-weight: 500;
    color: var(--text-color, inherit);
    line-height: 1.55;
}

/* Callout Box */
.custom-callout {
    padding: 14px 18px;
    border-radius: 0px;
    margin-bottom: 14px;
    font-size: 0.88rem;
    line-height: 1.5;
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-left: 4px solid #64748B;
}

.custom-callout.info {
    background: rgba(13, 148, 136, 0.08);
    border-color: rgba(13, 148, 136, 0.3);
    color: var(--text-color, inherit);
    border-left: 4px solid #0D9488;
}

.custom-callout.warning {
    background: rgba(217, 119, 6, 0.08);
    border-color: rgba(217, 119, 6, 0.3);
    color: var(--text-color, inherit);
    border-left: 4px solid #D97706;
}

.custom-callout.severe {
    background: rgba(220, 38, 38, 0.08);
    border-color: rgba(220, 38, 38, 0.3);
    color: var(--text-color, inherit);
    border-left: 4px solid #DC2626;
}

.custom-callout.neutral {
    background: rgba(148, 163, 184, 0.08);
    border-color: rgba(148, 163, 184, 0.25);
    color: var(--text-color, inherit);
    border-left: 4px solid #64748B;
}

/* Market Timing Executive Card */
.timing-card {
    border-radius: 0px;
    padding: 22px 26px;
    margin-bottom: 22px;
    border: 1px solid rgba(148, 163, 184, 0.25);
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
}

.timing-card.charter-now {
    border-left: 6px solid #0D9488;
    background: rgba(13, 148, 136, 0.08);
    border-color: rgba(13, 148, 136, 0.3);
}

.timing-card.wait-window {
    border-left: 6px solid #D97706;
    background: rgba(217, 119, 6, 0.08);
    border-color: rgba(217, 119, 6, 0.3);
}

.timing-card.monitor {
    border-left: 6px solid #64748B;
    background: rgba(100, 116, 139, 0.08);
    border-color: rgba(100, 116, 139, 0.3);
}

.timing-verdict-badge {
    display: inline-flex;
    align-items: center;
    padding: 4px 12px;
    border-radius: 0px;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
}

.timing-verdict-badge.charter-now {
    background: rgba(13, 148, 136, 0.18);
    color: #0D9488;
    border: 1px solid #0D9488;
}

.timing-verdict-badge.wait-window {
    background: rgba(217, 119, 6, 0.18);
    color: #D97706;
    border: 1px solid #D97706;
}

.timing-verdict-badge.monitor {
    background: rgba(100, 116, 139, 0.18);
    color: #94A3B8;
    border: 1px solid #64748B;
}

.timing-reasoning {
    font-size: 0.98rem;
    font-weight: 500;
    color: var(--text-color, inherit);
    line-height: 1.6;
    margin-top: 10px;
    margin-bottom: 14px;
}

.timing-metric {
    display: flex;
    flex-direction: column;
    min-width: 140px;
}

.timing-metric-label {
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-color, #94A3B8);
    opacity: 0.8;
    margin-bottom: 2px;
}

.timing-metric-val {
    font-size: 1.35rem;
    font-weight: 700;
    color: var(--text-color, inherit);
    line-height: 1.2;
}

.timing-metric-sub {
    font-size: 0.74rem;
    color: var(--text-color, #94A3B8);
    opacity: 0.8;
    margin-top: 2px;
}

/* Empty State Box */
.empty-state-box {
    text-align: center;
    padding: 60px 24px;
    color: var(--text-color, #94A3B8);
    background: var(--secondary-background-color, rgba(148, 163, 184, 0.06));
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 0px;
}

.empty-state-tag {
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #0D9488;
    background: rgba(13, 148, 136, 0.12);
    padding: 4px 10px;
    border: 1px solid #0D9488;
    display: inline-block;
    margin-bottom: 12px;
}

/* Stale Data Warning Banner */
.stale-data-banner {
    background: rgba(220, 38, 38, 0.12);
    border: 1px solid rgba(220, 38, 38, 0.4);
    border-left: 6px solid #DC2626;
    padding: 12px 16px;
    margin-bottom: 14px;
    font-size: 0.86rem;
    line-height: 1.55;
    color: var(--text-color, inherit);
}

.stale-data-banner code {
    background: rgba(148, 163, 184, 0.18);
    padding: 2px 6px;
    font-size: 0.82rem;
}

/* Additional Market Timing States */
.timing-card.stale-data {
    border-left: 6px solid #DC2626;
    background: rgba(220, 38, 38, 0.08);
    border-color: rgba(220, 38, 38, 0.3);
}

.timing-card.no-timing-edge {
    border-left: 6px solid #64748B;
    background: rgba(100, 116, 139, 0.08);
    border-color: rgba(100, 116, 139, 0.3);
}

.timing-verdict-badge.stale-data {
    background: rgba(220, 38, 38, 0.18);
    color: #EF4444;
    border: 1px solid #DC2626;
}

.timing-verdict-badge.no-timing-edge {
    background: rgba(100, 116, 139, 0.18);
    color: #94A3B8;
    border: 1px solid #64748B;
}

/* Tighten Streamlit default container padding */
.block-container {
    padding-top: 1.8rem;
    padding-bottom: 3rem;
    max-width: 1320px;
}
</style>
"""


def _format_usd_or_na(value_usd, decimals=2, suffix=""):
    """Format an explicit USD value without inventing missing rate/cost data."""
    if value_usd is None:
        return "N/A"
    return f"${value_usd:,.{decimals}f}{suffix}"


def _format_signed_usd_or_na(value_usd, decimals=2):
    """Format a signed USD delta without inventing missing values."""
    if value_usd is None:
        return "N/A"
    sign = "-" if value_usd < 0 else "+"
    return f"{sign}${abs(value_usd):,.{decimals}f}"


def _format_pct_or_na(value_pct, decimals=2):
    if value_pct is None:
        return "N/A"
    return f"{value_pct:.{decimals}f}%"


def make_sparkline_svg(values, width=120, height=24, color="#0D9488"):
    """Generate a clean, lightweight inline SVG polyline sparkline."""
    if not values or len(values) < 2:
        return ""
    min_v = min(values)
    max_v = max(values)
    rng = max_v - min_v if max_v != min_v else 1.0

    pts = []
    for i, v in enumerate(values):
        x = round(i / (len(values) - 1) * (width - 4) + 2, 1)
        y = round(height - 4 - ((v - min_v) / rng) * (height - 8), 1)
        pts.append(f"{x},{y}")
    polyline = " ".join(pts)

    return (
        f'<svg width="{width}" height="{height}" style="vertical-align: middle; overflow: visible;">'
        f'<polyline fill="none" stroke="{color}" stroke-width="2" stroke-linecap="square" stroke-linejoin="miter" points="{polyline}" />'
        f'</svg>'
    )


def stale_data_banner_html(data_freshness):
    """Return a prominent stale-data warning banner or an empty string."""
    if not data_freshness or not data_freshness.get("is_stale"):
        return ""
    last_observation = escape(
        str(data_freshness.get("last_observation_date", "N/A"))
    )
    age_days = data_freshness.get("data_age_days")
    age_label = "N/A" if age_days is None else escape(str(age_days))
    return (
        '<div class="stale-data-banner">'
        "<strong>STALE DATA WARNING:</strong> The BDI observation history is "
        f"stale. LAST OBSERVATION: <strong>{last_observation}</strong> | "
        f"DATA AGE: <strong>{age_label} days</strong>. Timing signals and "
        "forecasts are based on historical data and must not be treated as "
        "current market quotes. Refresh the dataset before relying on market "
        "timing: <code>python -m data.refresh_bdi --from-csv &lt;path&gt;</code>"
        "</div>"
    )

