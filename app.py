"""SurfaceTrace-IN Review Dashboard.

Owned by Devanshi.
Run with: streamlit run app.py
Features 5 interactive pages:
  1. Overview: stats, interactive Altair graphs (Active vs. Taken Down, Priority Bands, Sources, STIX Export).
  2. Leads: filterable, sortable list with multi-parameter search (Band, Review, Operational Status, STIX & CSV Export).
  3. Lead Detail: score breakdown, context snippets, review & operational status update buttons.
  4. Threat Network Graph: interactive cross-web entity-relationship knowledge graph (force-directed canvas).
  5. Volatility & Decay: longitudinal survival curve across days and run-over-run link status tracker.
Addresses are masked by default (first 8 chars + ...) with a toggle for team review.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

# Ensure src is on sys.path
SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402

from st.db import init_db  # noqa: E402
from st.extract import clean_text, cut_context, find_onions  # noqa: E402
from st.graph import build_graph_data, render_interactive_network_html  # noqa: E402
from st.scheduler import (  # noqa: E402
    AUTO_FETCH_INTERVAL_SECONDS,
    get_scheduler_status,
    start_background_scheduler,
)
from st.score import score_all  # noqa: E402
from st.stix import generate_stix_bundle  # noqa: E402
from st.verify import verify_operational_status  # noqa: E402
from st.volatility import (  # noqa: E402
    compute_volatility_metrics,
    ensure_history_populated,
    record_status_snapshot,
)

LOGO_PATH = Path(__file__).resolve().parent / "Assets" / "logo.png"

st.set_page_config(
    page_title="SurfaceTrace-IN Dashboard",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🛡️",
    layout="wide",
)

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "st.db"


def get_db_path() -> Path:
    custom = os.environ.get("DATABASE_PATH")
    if custom:
        return Path(custom)
    data_dir = os.environ.get("DATA_DIR")
    if data_dir:
        return Path(data_dir) / "st.db"
    return DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    path = get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.row_factory = sqlite3.Row
    return conn


def mask_onion(address: str) -> str:
    if not address:
        return "..."
    addr = address.strip()
    return f"{addr[:8]}..."


def format_address(address: str, show_full: bool) -> str:
    return address if show_full else mask_onion(address)


def format_op_status(status: str | None) -> str:
    mapping = {
        "active": "🟢 Active",
        "taken_down": "🔴 Taken Down",
        "seized": "⚖️ Seized",
    }
    return mapping.get((status or "active").lower(), "🟢 Active")


# --- Sidebar ---
if LOGO_PATH.exists():
    _logo_c1, _logo_c2 = st.sidebar.columns([1, 2.6], vertical_alignment="center")
    with _logo_c1:
        st.image(str(LOGO_PATH), width=64)
    with _logo_c2:
        st.markdown("<h2 style='margin:0;padding:0;'>SurfaceTrace-IN</h2>", unsafe_allow_html=True)
else:
    st.sidebar.title("SurfaceTrace-IN")
st.sidebar.caption("Surface-Web OSINT Discovery for Terrorism-related .onion Footprints")

reviewer_name = st.sidebar.text_input("Reviewer Name", value="Analyst")
show_full_onion = st.sidebar.toggle("Show Full .onion Addresses (Team Only)", value=False)
theme_mode = st.sidebar.radio(
    "🎨 Theme Mode",
    ["🌓 Auto", "☀️ Light", "🌙 Dark"],
    horizontal=True,
    index=0,
    help="Auto follows your OS/browser dark or light setting, or pick Light/Dark manually.",
)

_LIGHT_VARS = """
    --st-bg: #FFFFFF;
    --st-sidebar: #F8FAFC;
    --st-card: #FFFFFF;
    --st-text: #0F172A;
    --st-muted: #475569;
    --st-border: #E2E8F0;
    --st-border-strong: #94A3B8;
    --st-toggle-bg: #CBD5E1;
    --st-accent: #2563EB;
    --st-btn-bg: #FFFFFF;
    --st-btn-text: #0F172A;
    --st-input-bg: #FFFFFF;
    --st-hover: #EFF6FF;
    --st-code-bg: #F1F5F9;
    --st-code-text: #1E293B;
    --st-alert-bg: #EFF6FF;
    --st-alert-border: #BFDBFE;
    --st-delta-bg: #F1F5F9;
    --st-shadow: rgba(15, 23, 42, 0.04);
"""

_DARK_VARS = """
    --st-bg: #0F172A;
    --st-sidebar: #1E293B;
    --st-card: #1E293B;
    --st-text: #F8FAFC;
    --st-muted: #CBD5E1;
    --st-border: #334155;
    --st-border-strong: #64748B;
    --st-toggle-bg: #475569;
    --st-accent: #38BDF8;
    --st-btn-bg: #1E293B;
    --st-btn-text: #F8FAFC;
    --st-input-bg: #0F172A;
    --st-hover: #334155;
    --st-code-bg: #334155;
    --st-code-text: #7DD3FC;
    --st-alert-bg: #1E293B;
    --st-alert-border: #38BDF8;
    --st-delta-bg: rgba(15, 23, 42, 0.72);
    --st-shadow: rgba(0, 0, 0, 0.35);
"""

if theme_mode == "☀️ Light":
    _root_css = f":root {{ {_LIGHT_VARS} }}"
elif theme_mode == "🌙 Dark":
    _root_css = f":root {{ {_DARK_VARS} }}"
else:
    _root_css = f"""
    :root {{ {_LIGHT_VARS} }}
    @media (prefers-color-scheme: dark) {{
        :root {{ {_DARK_VARS} }}
    }}
    """

st.markdown(
    f"""
    <style>
    {_root_css}
    html, body, .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"],
    [data-testid="stMainBlockContainer"],
    header[data-testid="stHeader"] {{
        background-color: var(--st-bg) !important;
        color: var(--st-text) !important;
    }}
    header[data-testid="stHeader"] button,
    header[data-testid="stHeader"] svg {{
        color: var(--st-text) !important;
        fill: var(--st-text) !important;
    }}
    section[data-testid="stSidebar"],
    section[data-testid="stSidebar"] > div,
    [data-testid="stSidebarContent"],
    [data-testid="stSidebarHeader"] {{
        background-color: var(--st-sidebar) !important;
        border-right: 1px solid var(--st-border) !important;
        color: var(--st-text) !important;
    }}
    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] strong,
    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] * {{
        color: var(--st-text) !important;
    }}
    h1, h2, h3, h4, h5, h6,
    [data-testid="stHeading"],
    [data-testid="stHeading"] *,
    [data-testid="stHeadingWithActionElements"],
    [data-testid="stHeadingWithActionElements"] *,
    [data-testid="stMarkdownContainer"] h1,
    [data-testid="stMarkdownContainer"] h2,
    [data-testid="stMarkdownContainer"] h3,
    [data-testid="stMarkdownContainer"] h4,
    [data-testid="stMarkdownContainer"] h5,
    [data-testid="stMarkdownContainer"] h6,
    [data-testid="stMarkdownContainer"] p,
    [data-testid="stMarkdownContainer"] li,
    [data-testid="stMarkdownContainer"] strong,
    [data-testid="stMarkdownContainer"] em,
    [data-testid="stWidgetLabel"],
    [data-testid="stWidgetLabel"] *,
    div[role="radiogroup"] label p,
    div[role="radiogroup"] label div,
    [data-testid="stCheckbox"] label p,
    [data-testid="stCheckbox"] label span,
    [data-testid="stExpander"] summary p,
    [data-testid="stExpander"] summary span,
    [data-testid="stExpander"] summary svg,
    [data-testid="stSlider"] p,
    [data-testid="stTickBarMin"],
    [data-testid="stTickBarMax"],
    [data-testid="stThumbValue"] {{
        color: var(--st-text) !important;
    }}
    [data-testid="stCaptionContainer"],
    [data-testid="stCaptionContainer"] p,
    [data-testid="stCaptionContainer"] span {{
        color: var(--st-muted) !important;
    }}
    [data-testid="stTooltipHoverTarget"] svg {{
        color: var(--st-muted) !important;
        stroke: var(--st-muted) !important;
        fill: none !important;
    }}
    code, pre,
    [data-testid="stMarkdownContainer"] code,
    [data-testid="stCaptionContainer"] code,
    section[data-testid="stSidebar"] code {{
        background-color: var(--st-code-bg) !important;
        color: var(--st-code-text) !important;
        border: 1px solid var(--st-border) !important;
        border-radius: 5px;
    }}
    [data-testid="stAlert"],
    [data-testid="stAlertContainer"],
    div[role="alert"],
    div[role="status"] {{
        background-color: var(--st-alert-bg) !important;
        border-color: var(--st-alert-border) !important;
        color: var(--st-text) !important;
        border-radius: 8px !important;
    }}
    [data-testid="stAlert"] p,
    [data-testid="stAlert"] li,
    [data-testid="stAlert"] strong,
    [data-testid="stAlertContainer"] p,
    [data-testid="stAlertContainer"] li,
    [data-testid="stAlertContainer"] strong,
    [data-testid="stAlertContainer"] div {{
        color: var(--st-text) !important;
    }}
    [data-testid="stAlertContainer"] code {{
        background-color: var(--st-code-bg) !important;
        color: var(--st-code-text) !important;
    }}
    [data-testid="stMetric"] {{
        background-color: var(--st-card) !important;
        border: 1px solid var(--st-border) !important;
        border-top: 3px solid var(--st-accent) !important;
        border-radius: 10px;
        padding: 12px 12px;
        box-shadow: 0 2px 6px var(--st-shadow);
    }}
    [data-testid="stMetricLabel"],
    [data-testid="stMetricLabel"] p,
    [data-testid="stMetricLabel"] div,
    [data-testid="stMetricLabel"] span,
    [data-testid="stMetricLabel"] label {{
        color: var(--st-muted) !important;
        font-weight: 600 !important;
        font-size: 0.84rem !important;
        white-space: normal !important;
        overflow: visible !important;
        text-overflow: clip !important;
        line-height: 1.25 !important;
    }}
    [data-testid="stMetricLabel"] svg {{
        color: var(--st-muted) !important;
        stroke: var(--st-muted) !important;
    }}
    [data-testid="stMetricValue"],
    [data-testid="stMetricValue"] > div {{
        color: var(--st-text) !important;
        font-weight: 700 !important;
        font-size: 1.45rem !important;
        white-space: normal !important;
        overflow: visible !important;
    }}
    [data-testid="stMetricDelta"] {{
        background-color: var(--st-delta-bg) !important;
        border: 1px solid var(--st-border) !important;
        border-radius: 6px !important;
        padding: 2px 6px !important;
        width: fit-content !important;
    }}
    .stButton > button, .stDownloadButton > button {{
        background-color: var(--st-btn-bg) !important;
        color: var(--st-btn-text) !important;
        border-radius: 8px;
        border: 1px solid var(--st-border) !important;
        font-weight: 600;
        transition: all 0.15s ease;
    }}
    .stButton > button p, .stDownloadButton > button p {{
        color: var(--st-btn-text) !important;
    }}
    .stButton > button:hover, .stDownloadButton > button:hover {{
        border-color: var(--st-accent) !important;
        color: var(--st-accent) !important;
        box-shadow: 0 2px 6px rgba(37, 99, 235, 0.16);
    }}
    .stButton > button:hover p, .stDownloadButton > button:hover p {{
        color: var(--st-accent) !important;
    }}
    div[data-testid="stExpander"],
    div[data-testid="stExpander"] details,
    div[data-testid="stExpander"] summary,
    [data-testid="stExpanderDetails"] {{
        background-color: var(--st-card) !important;
        border-color: var(--st-border) !important;
        color: var(--st-text) !important;
        border-radius: 8px;
    }}
    div[data-baseweb="select"] > div,
    div[data-baseweb="base-input"],
    div[data-baseweb="base-input"] > div,
    div[data-baseweb="textarea"],
    div[data-baseweb="textarea"] > div,
    [data-testid="stSelectbox"] > div:last-child > div,
    [data-testid="stMultiSelect"] > div:last-child > div,
    [data-testid="stMultiSelectTagsContainer"],
    input, textarea {{
        background-color: var(--st-input-bg) !important;
        color: var(--st-text) !important;
        border-color: var(--st-border) !important;
    }}
    [data-testid="stSelectbox"] button[aria-label="Open"],
    [data-testid="stSelectbox"] button[aria-label="Clear value"],
    [data-testid="stMultiSelect"] button[aria-label="Open"],
    [data-testid="stMultiSelect"] button[aria-label="Clear value"] {{
        background-color: var(--st-input-bg) !important;
        color: var(--st-text) !important;
    }}
    [data-testid="stSelectbox"] button svg,
    [data-testid="stMultiSelect"] button svg {{
        color: var(--st-text) !important;
        fill: var(--st-text) !important;
    }}
    [data-testid="stMultiSelect"] > div:last-child > div {{
        height: auto !important;
        min-height: 40px !important;
        max-width: 100% !important;
        width: 100% !important;
        box-sizing: border-box !important;
    }}
    [data-testid="stMultiSelectTagsContainer"],
    [data-testid="stMultiSelectTagsContainer"] > span {{
        display: flex !important;
        flex-wrap: wrap !important;
        gap: 4px !important;
        max-width: 100% !important;
        min-width: 0 !important;
        flex: 1 1 0% !important;
        overflow: hidden !important;
        height: auto !important;
    }}
    [data-testid="stMultiSelectTagsContainer"] input {{
        min-width: 24px !important;
        background-color: transparent !important;
    }}
    [data-testid="stMultiSelectTagsContainer"] span[data-tag] {{
        background-color: #2563EB !important;
        color: #FFFFFF !important;
        flex-shrink: 0 !important;
        max-width: none !important;
    }}
    [data-testid="stMultiSelectTagsContainer"] span[data-tag] * {{
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
    }}
    div[data-baseweb="select"] > div > div:first-child {{
        background-color: transparent !important;
        color: var(--st-text) !important;
        flex-wrap: wrap !important;
        gap: 4px !important;
    }}
    div[data-baseweb="select"] > div > div:last-child {{
        background-color: var(--st-input-bg) !important;
        color: var(--st-text) !important;
    }}
    input::placeholder, textarea::placeholder {{
        color: var(--st-muted) !important;
        opacity: 0.78 !important;
    }}
    div[data-baseweb="select"] input,
    div[data-baseweb="select"] svg {{
        color: var(--st-text) !important;
        fill: var(--st-text) !important;
    }}
    span[data-baseweb="tag"] {{
        background-color: #2563EB !important;
        color: #FFFFFF !important;
    }}
    span[data-baseweb="tag"] span,
    span[data-baseweb="tag"] svg {{
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
    }}
    div[data-baseweb="popover"],
    div[data-baseweb="popover"] > div,
    div[data-baseweb="popover"] ul,
    div[data-baseweb="menu"],
    [data-testid="stSelectboxVirtualDropdown"],
    [data-testid="stSelectboxVirtualDropdown"] *,
    [data-testid="stMultiSelectDropdown"],
    [data-testid="stMultiSelectDropdown"] *,
    ul[role="listbox"],
    [role="listbox"],
    [role="option"],
    li[role="option"],
    li[role="option"] > div,
    li[role="option"] span {{
        background-color: var(--st-card) !important;
        color: var(--st-text) !important;
    }}
    [role="option"]:hover,
    [role="option"]:hover *,
    [role="option"][aria-selected="true"],
    [role="option"][aria-selected="true"] *,
    [role="option"][data-focused="true"],
    [role="option"][data-focused="true"] *,
    li[role="option"]:hover,
    li[role="option"]:hover > div,
    li[role="option"]:hover span,
    li[role="option"][aria-selected="true"],
    li[role="option"][aria-selected="true"] > div,
    li[role="option"][aria-selected="true"] span {{
        background-color: var(--st-hover) !important;
        color: var(--st-text) !important;
    }}
    div[data-baseweb="tooltip"] {{
        background-color: var(--st-card) !important;
        color: var(--st-text) !important;
        border: 1px solid var(--st-border) !important;
    }}
    div[data-testid="stDataFrame"] {{
        border: 1px solid var(--st-border) !important;
        border-radius: 8px;
        overflow: hidden;
    }}
    [data-testid="stCheckbox"] div:has(> div:empty):not([data-testid="stWidgetLabel"]) {{
        background-color: var(--st-toggle-bg) !important;
        border: 1px solid var(--st-border-strong) !important;
    }}
    [data-testid="stCheckbox"] div:has(> div:empty):not([data-testid="stWidgetLabel"]) > div {{
        background-color: #FFFFFF !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.25) !important;
    }}
    [data-testid="stCheckbox"]:has(input:checked) div:has(> div:empty):not([data-testid="stWidgetLabel"]) {{
        background-color: var(--st-accent) !important;
        border-color: var(--st-accent) !important;
    }}
    [data-testid="stRadioOption"] > div > div:first-child {{
        background-color: var(--st-input-bg) !important;
        border: 1.5px solid var(--st-border-strong) !important;
    }}
    [data-testid="stRadioOption"]:has(input:checked) > div > div:first-child {{
        background-color: var(--st-accent) !important;
        border-color: var(--st-accent) !important;
    }}
    hr {{
        border-color: var(--st-border) !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)


def style_chart(chart: alt.Chart) -> alt.Chart:
    """Apply clean transparent background and theme-aware axis/legend styling."""
    if theme_mode == "🌙 Dark":
        label_col, grid_col = "#E2E8F0", "#334155"
    elif theme_mode == "☀️ Light":
        label_col, grid_col = "#334155", "#E2E8F0"
    else:
        label_col, grid_col = "#64748B", "#CBD5E1"
    return (
        chart.configure(background="transparent")
        .configure_axis(
            labelColor=label_col,
            titleColor=label_col,
            gridColor=grid_col,
            domainColor=grid_col,
        )
        .configure_legend(labelColor=label_col, titleColor=label_col)
        .configure_view(strokeWidth=0)
    )

page = st.sidebar.radio(
    "Navigation",
    ["1. Overview", "2. Leads", "3. Lead Detail", "4. Threat Network Graph", "5. Volatility & Decay"],
)

data_scope = st.sidebar.radio(
    "📡 Data Scope",
    ["All (Baseline + Live)", "Live Only (24h)"],
    index=0,
    help="View full benchmark + live <24h data, or filter strictly to newly fetched live data (24h TTL).",
)
origin_filter = "live" if data_scope == "Live Only (24h)" else None

st.sidebar.markdown("---")
st.sidebar.info(
    "⚠️ **Hard Rule:** This pipeline operates exclusively on surface-web data. "
    "Never connect to or visit any `.onion` service."
)


@st.cache_resource
def _ensure_db_ready() -> bool:
    """Initialize schema/migrations and auto-seed baseline on fresh deployments."""
    db_path = get_db_path()
    init_db(db_path)
    if os.environ.get("ST_SKIP_AUTO_SEED") != "1":
        check_conn = get_connection()
        try:
            cur = check_conn.cursor()
            cur.execute("SELECT COUNT(*) FROM leads")
            if int(cur.fetchone()[0]) == 0:
                from st.demo_seed import generate_demo_database

                generate_demo_database(db_path)
        finally:
            check_conn.close()
    return True


_db_ready = _ensure_db_ready()


@st.cache_resource
def _ensure_auto_fetch_daemon() -> bool:
    """Start built-in 30-min background link fetcher when running standalone."""
    return start_background_scheduler(interval=AUTO_FETCH_INTERVAL_SECONDS) is not None


_bg_scheduler_active = _ensure_auto_fetch_daemon()

conn = get_connection()

# Digital Refresh Clock & Auto-Fetch Status Widget in Sidebar
def _format_local_ts(iso_ts: str) -> str:
    if not iso_ts:
        return "Pending initial scan"
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return iso_ts[:19].replace("T", " ")


def _render_refresh_clock() -> None:
    _sched = get_scheduler_status(interval=AUTO_FETCH_INTERVAL_SECONDS)
    _last_iso = _sched.get("last_refresh_at") or ""
    _next_iso = _sched.get("next_refresh_at") or ""
    _is_active = _sched.get("active", True)
    _is_syncing = _sched.get("syncing", False) or (_is_active and not _next_iso)

    if theme_mode == "☀️ Light":
        _clk_root_css = ":root { --c-bg:#FFFFFF;--c-border:#CBD5E1;--c-text:#0F172A;--c-muted:#475569;--c-accent:#2563EB;--c-digit-bg:#F1F5F9;--c-green:#10B981; }"
    elif theme_mode == "🌙 Dark":
        _clk_root_css = ":root { --c-bg:#0F172A;--c-border:#334155;--c-text:#F8FAFC;--c-muted:#94A3B8;--c-accent:#38BDF8;--c-digit-bg:#1E293B;--c-green:#34D399; }"
    else:
        _clk_root_css = (
            ":root { --c-bg:#FFFFFF;--c-border:#CBD5E1;--c-text:#0F172A;--c-muted:#475569;--c-accent:#2563EB;--c-digit-bg:#F1F5F9;--c-green:#10B981; } "
            "@media (prefers-color-scheme: dark) { "
            ":root { --c-bg:#0F172A;--c-border:#334155;--c-text:#F8FAFC;--c-muted:#94A3B8;--c-accent:#38BDF8;--c-digit-bg:#1E293B;--c-green:#34D399; } "
            "}"
        )

    _last_fmt = _format_local_ts(_last_iso)
    _status_badge = "SYNCING" if _is_syncing else ("LIVE • 30m" if _is_active else "PAUSED")
    _dot_color = "#F59E0B" if _is_syncing else ("#10B981" if _is_active else "#94A3B8")

    _clock_html = f"""
<!DOCTYPE html>
<html>
<head>
<style>
  {_clk_root_css}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: transparent; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  .clock-card {{
    background: var(--c-bg);
    border: 1px solid var(--c-border);
    border-top: 3px solid var(--c-accent);
    border-radius: 10px;
    padding: 10px 12px;
    color: var(--c-text);
  }}
  .top-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
  }}
  .title {{
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    color: var(--c-muted);
    text-transform: uppercase;
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 10px;
    font-weight: 700;
    color: {_dot_color};
  }}
  .dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: {_dot_color};
    animation: pulse 1.6s infinite;
  }}
  @keyframes pulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.35; }}
  }}
  .digit-box {{
    background: var(--c-digit-bg);
    border: 1px solid var(--c-border);
    border-radius: 7px;
    padding: 7px 10px;
    text-align: center;
    margin-bottom: 7px;
  }}
  .digit-label {{
    font-size: 9.5px;
    font-weight: 600;
    color: var(--c-muted);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin-bottom: 2px;
  }}
  .digits {{
    font-family: "JetBrains Mono", "Consolas", "Courier New", monospace;
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 0.08em;
    color: var(--c-accent);
  }}
  .bar-bg {{
    width: 100%;
    height: 4px;
    background: var(--c-border);
    border-radius: 3px;
    overflow: hidden;
    margin-bottom: 7px;
  }}
  .bar-fill {{
    height: 100%;
    width: 0%;
    background: var(--c-accent);
    transition: width 0.5s linear;
  }}
  .last-row {{
    font-size: 10.5px;
    color: var(--c-muted);
    line-height: 1.35;
  }}
  .last-ts {{
    font-family: "JetBrains Mono", "Consolas", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: var(--c-text);
  }}
</style>
</head>
<body>
  <div class="clock-card">
    <div class="top-row">
      <span class="title">🛰️ Auto-Fetch</span>
      <span class="badge"><span class="dot"></span>{_status_badge}</span>
    </div>
    <div class="digit-box">
      <div class="digit-label">Next Refresh In</div>
      <div class="digits" id="timer">--:--</div>
    </div>
    <div class="bar-bg"><div class="bar-fill" id="progress"></div></div>
    <div class="last-row">
      Last Refresh (Local):<br/>
      <span class="last-ts" id="last-ts">{_last_fmt}</span>
    </div>
  </div>
  <script>
    const active = {str(_is_active).lower()};
    const syncing = {str(_is_syncing).lower()};
    const intervalSec = {int(AUTO_FETCH_INTERVAL_SECONDS)};
    const lastIso = "{_last_iso}";
    const nextIso = "{_next_iso}";
    let nextMs = nextIso ? Date.parse(nextIso) : (Date.now() + intervalSec * 1000);

    function pad(n) {{ return n < 10 ? "0" + n : "" + n; }}

    if (lastIso) {{
      const d = new Date(lastIso);
      if (!isNaN(d.getTime())) {{
        const localStr = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
          " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
        document.getElementById("last-ts").textContent = localStr;
      }}
    }}

    function tick() {{
      const el = document.getElementById("timer");
      const bar = document.getElementById("progress");
      if (!active) {{
        el.textContent = "PAUSED";
        bar.style.width = "0%";
        return;
      }}
      if (syncing) {{
        el.textContent = "SYNCING";
        bar.style.width = "100%";
        return;
      }}
      let rem = Math.floor((nextMs - Date.now()) / 1000);
      if (rem <= 0) {{
        el.textContent = "SYNCING";
        bar.style.width = "100%";
        return;
      }}
      const mins = Math.floor(rem / 60);
      const secs = rem % 60;
      el.textContent = pad(mins) + ":" + pad(secs);
      const elapsedPct = Math.min(100, Math.max(0, ((intervalSec - rem) / intervalSec) * 100));
      bar.style.width = elapsedPct.toFixed(1) + "%";
    }}

    tick();
    setInterval(tick, 1000);
  </script>
</body>
</html>
"""
    components.html(_clock_html, height=152, scrolling=False)


with st.sidebar:
    if os.environ.get("ST_DISABLE_BG_FETCH") == "1":
        _render_refresh_clock()
    else:
        @st.fragment(run_every=5)
        def _live_clock_fragment() -> None:
            _render_refresh_clock()

        _live_clock_fragment()


# --- Page 1: Overview ---
if page == "1. Overview":
    st.header("📊 Pipeline & Infrastructure Overview")

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM documents WHERE (? IS NULL OR origin = ?)", (origin_filter, origin_filter))
    total_docs = cur.fetchone()[0]

    cur.execute(
        "SELECT COUNT(*) FROM onion_mentions om JOIN documents d ON om.doc_id = d.id WHERE (? IS NULL OR d.origin = ?)",
        (origin_filter, origin_filter),
    )
    total_mentions = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM leads WHERE (? IS NULL OR origin = ?)", (origin_filter, origin_filter))
    total_leads = cur.fetchone()[0]

    cur.execute(
        "SELECT COUNT(*) FROM leads WHERE review_status IN ('relevant', 'irrelevant', 'escalate') AND (? IS NULL OR origin = ?)",
        (origin_filter, origin_filter),
    )
    reviewed_leads = cur.fetchone()[0]

    # Operational status counts
    try:
        cur.execute(
            "SELECT operational_status, COUNT(*) as cnt FROM leads WHERE (? IS NULL OR origin = ?) GROUP BY operational_status",
            (origin_filter, origin_filter),
        )
        op_counts = {r["operational_status"]: r["cnt"] for r in cur.fetchall()}
    except Exception:
        op_counts = {}

    active_cnt = op_counts.get("active", 0)
    down_cnt = op_counts.get("taken_down", 0)
    seized_cnt = op_counts.get("seized", 0)

    # Core Pipeline KPIs
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Documents Ingested", total_docs)
    c2.metric("Cryptographic Mentions", total_mentions)
    c3.metric("Discovered Unique Leads", total_leads)
    c4.metric("Human Triage Progress", f"{reviewed_leads} / {total_leads}")

    st.markdown("---")

    # Infrastructure Status KPIs (Automated Passive Clearnet Verification)
    st.subheader("🛡️ Infrastructure Status (Automated Passive Clearnet Verification)")
    st.caption(
        "Automated clearnet verification via takedown/seizure NLP cues, citing source reachability, "
        "optional clearnet APIs & indexed baseline — strictly zero-Tor."
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("🟢 Active Threat Sites", f"{active_cnt}", help="Active clearnet footprint with no seizure or takedown signals")
    m2.metric("🔴 Taken Down / Offline", f"{down_cnt}", help="Detected offline/defunct in clearnet advisories or source checks")
    m3.metric("⚖️ Law Enforcement Seized", f"{seized_cnt}", help="Confirmed seizure indicators in clearnet advisories")
    active_rate = (active_cnt / max(1, total_leads)) * 100
    m4.metric("Active Availability Rate", f"{active_rate:.1f}%")

    if "verify_alert" in st.session_state:
        st.success(st.session_state.pop("verify_alert"))

    v_col1, v_col2 = st.columns([2, 5])
    with v_col1:
        if st.button("🔄 Run Passive Verification Now", use_container_width=True, key="btn_verify_p1"):
            v_res = verify_operational_status(conn=conn, origin_scope="live")
            if v_res["updated"] > 0:
                record_status_snapshot(conn=conn)
            if v_res["checked"] == 0:
                st.session_state["verify_alert"] = (
                    "ℹ️ Verified 0 live-origin leads in the current 24h window "
                    "(synthetic benchmark baseline 64 Active / 35 Taken Down / 6 Seized preserved)."
                )
            else:
                st.session_state["verify_alert"] = (
                    f"✓ Passive Verification checked {v_res['checked']} live lead(s): "
                    f"🟢 {v_res['active']} Active | 🔴 {v_res['taken_down']} Taken Down | ⚖️ {v_res['seized']} Seized "
                    f"({v_res['updated']} updated)."
                )
            st.rerun()

    st.markdown("<br/>", unsafe_allow_html=True)

    # Interactive Graph Row 1: Active vs Down Donut & Stacked Band Distribution
    g_col1, g_col2 = st.columns(2)

    with g_col1:
        st.markdown("##### 🍩 Active vs. Taken Down Sites")
        df_donut = pd.DataFrame([
            {"Status": "Active", "Count": active_cnt},
            {"Status": "Taken Down", "Count": down_cnt},
            {"Status": "Seized", "Count": seized_cnt},
        ])
        df_donut = df_donut[df_donut["Count"] > 0]

        if not df_donut.empty:
            total_stat = df_donut["Count"].sum()
            df_donut["Percentage"] = (df_donut["Count"] / total_stat * 100).round(1).astype(str) + "%"

            arc_stroke = "#1E293B" if theme_mode == "🌙 Dark" else "#FFFFFF"
            donut_chart = (
                alt.Chart(df_donut)
                .mark_arc(innerRadius=65, stroke=arc_stroke, strokeWidth=2.5)
                .encode(
                    theta=alt.Theta(field="Count", type="quantitative"),
                    color=alt.Color(
                        field="Status",
                        type="nominal",
                        scale=alt.Scale(
                            domain=["Active", "Taken Down", "Seized"],
                            range=["#10B981", "#EF4444", "#F59E0B"],
                        ),
                        legend=alt.Legend(title="Operational Status", orient="bottom"),
                    ),
                    tooltip=["Status", "Count", "Percentage"],
                )
                .properties(height=320)
            )
            st.altair_chart(style_chart(donut_chart), use_container_width=True)
        else:
            st.info("No leads available.")

    with g_col2:
        st.markdown("##### 📊 Operational Status by Priority Band")
        try:
            cur.execute(
                """
                SELECT band, operational_status, COUNT(*) as cnt
                FROM leads
                WHERE (? IS NULL OR origin = ?)
                GROUP BY band, operational_status
                """,
                (origin_filter, origin_filter),
            )
            raw_band_op = cur.fetchall()
            band_op_data = []
            for r in raw_band_op:
                st_name = (r["operational_status"] or "active").replace("_", " ").title()
                band_op_data.append({
                    "Band": r["band"].capitalize(),
                    "Status": st_name,
                    "Count": r["cnt"],
                })
            df_band_op = pd.DataFrame(band_op_data)
        except Exception:
            df_band_op = pd.DataFrame()

        if not df_band_op.empty:
            stacked_chart = (
                alt.Chart(df_band_op)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("Band:N", sort=["High", "Medium", "Low"], title="Priority Band"),
                    y=alt.Y("Count:Q", title="Number of Leads"),
                    color=alt.Color(
                        "Status:N",
                        scale=alt.Scale(
                            domain=["Active", "Taken Down", "Seized"],
                            range=["#10B981", "#EF4444", "#F59E0B"],
                        ),
                        legend=alt.Legend(title="Status", orient="bottom"),
                    ),
                    tooltip=["Band", "Status", "Count"],
                )
                .properties(height=320)
            )
            st.altair_chart(style_chart(stacked_chart), use_container_width=True)
        else:
            st.info("No status data available.")

    st.markdown("---")

    # Interactive Graph Row 2: Score Bands & Sources
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Leads by Score Band")
        cur.execute(
            "SELECT band, COUNT(*) as cnt FROM leads WHERE (? IS NULL OR origin = ?) GROUP BY band ORDER BY cnt DESC",
            (origin_filter, origin_filter),
        )
        band_data = cur.fetchall()
        if band_data:
            df_band = pd.DataFrame(band_data, columns=["Band", "Count"])
            df_band["Band_Cap"] = df_band["Band"].str.capitalize()
            band_chart = (
                alt.Chart(df_band)
                .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5, color="#2563EB")
                .encode(
                    x=alt.X("Band_Cap:N", sort=["High", "Medium", "Low"], title="Band"),
                    y=alt.Y("Count:Q", title="Lead Count"),
                    tooltip=["Band_Cap", "Count"],
                )
                .properties(height=280)
            )
            st.altair_chart(style_chart(band_chart), use_container_width=True)
        else:
            st.info("No leads scored yet.")

    with col2:
        st.subheader("Documents by OSINT Pillar")
        cur.execute(
            "SELECT source, COUNT(*) as cnt FROM documents WHERE (? IS NULL OR origin = ?) GROUP BY source ORDER BY cnt DESC",
            (origin_filter, origin_filter),
        )
        source_data = cur.fetchall()
        if source_data:
            df_src = pd.DataFrame(source_data, columns=["Source", "Count"])
            src_chart = (
                alt.Chart(df_src)
                .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5, color="#6366F1")
                .encode(
                    x=alt.X("Source:N", sort="-y", title="Collector Source"),
                    y=alt.Y("Count:Q", title="Document Count"),
                    tooltip=["Source", "Count"],
                )
                .properties(height=280)
            )
            st.altair_chart(style_chart(src_chart), use_container_width=True)
        else:
            st.info("No documents collected yet.")

    # Recent Live Fetched Documents (24h Window)
    st.markdown("---")
    st.subheader("🛰️ Recent Live Clearnet Documents (24h Window)")
    st.caption(
        "Live surface-web pages queued or fetched during recent surveillance cycles and human-in-the-loop "
        "imports (retained up to 24h even when 0 valid .onion addresses are present)."
    )
    cur.execute(
        """
        SELECT source, status, COALESCE(title, '') AS title, url,
               COALESCE(error, '') AS error,
               COALESCE(discovered_at, fetched_at, '') AS discovered_at
        FROM documents
        WHERE origin = 'live'
        ORDER BY id DESC
        LIMIT 100
        """
    )
    live_doc_rows = cur.fetchall()
    if live_doc_rows:
        df_live_docs = pd.DataFrame(
            [
                {
                    "Source": r["source"],
                    "Fetch Status": r["status"].upper(),
                    "Title": (r["title"] or "Untitled")[:70],
                    "URL": r["url"],
                    "Note / Error": (r["error"] or "OK")[:60] if r["error"] else ("Queued" if r["status"] == "new" else "OK"),
                    "Discovered (UTC)": (r["discovered_at"] or "")[:19].replace("T", " "),
                }
                for r in live_doc_rows
            ]
        )
        done_live = sum(1 for r in live_doc_rows if r["status"] == "done")
        new_live = sum(1 for r in live_doc_rows if r["status"] == "new")
        fail_live = sum(1 for r in live_doc_rows if r["status"] in ("failed", "blocked"))
        st.caption(
            f"Showing **{len(live_doc_rows)}** recent live document(s): "
            f"**{done_live}** Fetched (`DONE`) · **{new_live}** Queued (`NEW`) · **{fail_live}** Rejected (`FAILED`/`BLOCKED`)"
        )
        st.dataframe(df_live_docs, use_container_width=True, height=260)
    else:
        st.info(
            "No live documents in the 24-hour window yet. Live clearnet items appear here as cycles complete "
            "(optional API keys: `GITHUB_TOKEN`, `SEARCH_API_KEY` + `SEARCH_ENGINE_ID`, or `SEARXNG_BASE_URL`)."
        )

    # Threat Intelligence Feeds Export
    st.markdown("---")
    st.subheader("📦 Threat Intelligence Data Feeds")
    st.caption("Export discovered infrastructure for SIEM/SOAR platforms (Splunk, OpenCTI, MISP) or tabular review.")

    exp_c1, exp_c2 = st.columns(2)
    with exp_c1:
        cur.execute(
            """
            SELECT onion, score, band, operational_status, doc_count, source_count,
                   review_status, reviewer, note, updated_at
            FROM leads
            WHERE (? IS NULL OR origin = ?)
            ORDER BY score DESC
            """,
            (origin_filter, origin_filter),
        )
        all_leads_raw = cur.fetchall()
        df_all = pd.DataFrame([dict(r) for r in all_leads_raw])
        if not df_all.empty:
            df_all["onion"] = df_all["onion"].apply(mask_onion)
            csv_all = df_all.to_csv(index=False)
            st.download_button(
                "📥 Download Masked Leads (CSV)",
                data=csv_all,
                file_name=f"surfacetrace_leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
                use_container_width=True,
            )
        else:
            st.info("No leads in current scope to export CSV.")
    with exp_c2:
        stix_all = generate_stix_bundle(masked=not show_full_onion, min_band="all", origin=origin_filter)
        st.download_button(
            "🛡️ Export STIX 2.1 Threat Intel (JSON)",
            data=json.dumps(stix_all, indent=2),
            file_name=f"surfacetrace_stix21_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            mime="application/json",
            use_container_width=True,
        )


# --- Page 2: Leads Catalog ---
elif page == "2. Leads":
    st.header("📋 Leads Catalog & Filtering")

    if "import_alert" in st.session_state:
        st.success(st.session_state.pop("import_alert"))

    with st.expander("🔍 Human-in-the-Loop Ahmia / Analyst Lead Import (24h Live)", expanded=False):
        st.caption(
            "Paste clearnet snippets or search results copied from Ahmia (`ahmia.fi`) in your browser. "
            "Every address is verified via Tor v3 Ed25519 + SHA3-256 checksum math, scored automatically, "
            "and auto-purged after 24 hours."
        )
        imp_col1, imp_col2 = st.columns([3, 2])
        with imp_col1:
            imp_url = st.text_input(
                "Clearnet Reference URL (optional)",
                value="",
                placeholder="https://ahmia.fi/search/?q=...",
                key="ahmia_import_url",
            )
        with imp_col2:
            imp_status_mode = st.selectbox(
                "Initial Verification Mode",
                ["auto", "active", "taken_down", "seized"],
                format_func=lambda s: {
                    "auto": "🤖 Auto-Verify (Passive NLP)",
                    "active": "🟢 Active (Online)",
                    "taken_down": "🔴 Taken Down / Offline",
                    "seized": "⚖️ Law Enforcement Seized",
                }.get(s, s),
                key="ahmia_import_status",
            )
        imp_text = st.text_area(
            "Paste Snippets / Clearnet Text Containing `.onion` Addresses",
            placeholder="Paste search output or advisory text here (supports defanged [.]onion notation)...",
            height=110,
            key="ahmia_import_text",
        )
        if st.button("🔐 Verify & Import Live Leads", key="btn_ahmia_import"):
            cleaned_imp = clean_text(imp_text or "")
            matches_imp = find_onions(cleaned_imp)
            if not matches_imp:
                st.warning("No valid Tor v3 Ed25519 `.onion` addresses were detected in the pasted text.")
            else:
                now_imp = datetime.now(timezone.utc).isoformat()
                ref_url = (imp_url or "").strip() or f"ahmia://analyst-import/{int(datetime.now(timezone.utc).timestamp())}"
                with conn:
                    conn.execute(
                        """
                        INSERT INTO documents (url, title, source, query, text, status, fetched_at, origin, discovered_at)
                        VALUES (?, 'Human-in-the-Loop Ahmia Import', 'ahmia', 'analyst_ahmia', ?, 'done', ?, 'live', ?)
                        ON CONFLICT(url) DO UPDATE SET
                          text = excluded.text,
                          status = 'done',
                          fetched_at = excluded.fetched_at,
                          origin = 'live',
                          discovered_at = COALESCE(documents.discovered_at, excluded.discovered_at)
                        """,
                        (ref_url, cleaned_imp[:20000], now_imp, now_imp),
                    )
                    imp_doc_id = conn.execute("SELECT id FROM documents WHERE url = ?", (ref_url,)).fetchone()["id"]
                    unique_imported: set[str] = set()
                    for addr, start, end in matches_imp:
                        ctx = cut_context(cleaned_imp, start, end, window=150)
                        conn.execute(
                            "INSERT OR IGNORE INTO onion_mentions (onion, doc_id, context) VALUES (?, ?, ?)",
                            (addr, imp_doc_id, ctx),
                        )
                        unique_imported.add(addr)
                score_all(db_path=get_db_path())
                if imp_status_mode == "auto":
                    verify_operational_status(conn=conn, origin_scope="live", use_remote_apis=False)
                else:
                    with conn:
                        for addr in unique_imported:
                            conn.execute(
                                """
                                UPDATE leads
                                SET operational_status = ?,
                                    updated_at = ?,
                                    note = CASE
                                        WHEN COALESCE(note, '') LIKE '%[manual-status]%' THEN note
                                        ELSE TRIM(COALESCE(note, '') || ' [manual-status]')
                                    END
                                WHERE onion = ?
                                """,
                                (imp_status_mode, now_imp, addr),
                            )
                record_status_snapshot(conn=conn, recorded_at=now_imp)
                st.session_state["import_alert"] = (
                    f"✅ Cryptographically verified & imported **{len(unique_imported)}** live Tor v3 lead(s) "
                    f"under `ahmia` (24h ephemeral TTL + Page 5 telemetry recorded)."
                )
                st.rerun()

    # Filter controls
    f_col1, f_col2, f_col3, f_col4 = st.columns([2, 2, 2, 3])
    with f_col1:
        band_filter = st.selectbox("Score Band", ["All", "High", "Medium", "Low"], index=0)
    with f_col2:
        review_filter = st.selectbox(
            "Review Status",
            ["All", "New", "Relevant", "Irrelevant", "Escalate"],
            index=0,
        )
    with f_col3:
        status_filter = st.selectbox(
            "Operational Status",
            ["All", "Active", "Taken Down", "Seized"],
            index=0,
            help="Filter by Ahmia passive reachability",
        )
    with f_col4:
        search_query = st.text_input("Search (Address or Note)", placeholder="Type to search...")

    query = """
        SELECT onion, score, band, operational_status, doc_count, source_count,
               review_status, reviewer, note, updated_at
        FROM leads
        WHERE (? IS NULL OR origin = ?)
    """
    params: list[object] = [origin_filter, origin_filter]

    if band_filter != "All":
        query += " AND band = ?"
        params.append(band_filter.lower())

    if review_filter != "All":
        query += " AND review_status = ?"
        params.append(review_filter.lower())

    if status_filter != "All":
        query += " AND operational_status = ?"
        params.append(status_filter.lower().replace(" ", "_"))

    if search_query.strip():
        query += " AND (onion LIKE ? OR note LIKE ?)"
        q_wild = f"%{search_query.strip()}%"
        params.extend([q_wild, q_wild])

    query += " ORDER BY score DESC"

    cur = conn.cursor()
    cur.execute(query, params)
    rows = cur.fetchall()

    st.caption(f"Displaying **{len(rows)}** matching leads (ordered by Threat Score descending)")

    if rows:
        data = []
        for r in rows:
            data.append(
                {
                    "Onion Address": format_address(r["onion"], show_full_onion),
                    "Raw Onion": r["onion"],
                    "Score": r["score"],
                    "Band": r["band"].upper(),
                    "Operational Status": format_op_status(r["operational_status"]),
                    "Documents": r["doc_count"],
                    "Sources": r["source_count"],
                    "Review Status": r["review_status"].upper(),
                    "Reviewer": r["reviewer"] or "",
                    "Note": r["note"] or "",
                    "Updated": r["updated_at"] or "",
                }
            )
        df_leads = pd.DataFrame(data)
        st.dataframe(df_leads.drop(columns=["Raw Onion"]), use_container_width=True)

        # Export Buttons
        col_exp1, col_exp2 = st.columns(2)
        with col_exp1:
            csv_buffer = io.StringIO()
            export_df = df_leads.copy()
            export_df["Onion Address"] = export_df["Raw Onion"].apply(mask_onion)
            export_df.drop(columns=["Raw Onion"]).to_csv(csv_buffer, index=False)

            st.download_button(
                label="📥 Export Masked CSV",
                data=csv_buffer.getvalue(),
                file_name=f"surfacetrace_leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with col_exp2:
            stix_bundle = generate_stix_bundle(masked=not show_full_onion, min_band="all", origin=origin_filter)
            st.download_button(
                label="🛡️ Export STIX 2.1 Threat Intel (JSON)",
                data=json.dumps(stix_bundle, indent=2),
                file_name=f"surfacetrace_stix21_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                mime="application/json",
                use_container_width=True,
            )
    else:
        st.info("No leads found matching the selected filters.")


# --- Page 3: Lead Detail ---
elif page == "3. Lead Detail":
    st.header("🔎 Lead Detail & Annotation")

    # Display persistent alert if a lead was just reviewed
    if "review_alert" in st.session_state:
        st.success(st.session_state.pop("review_alert"))

    cur = conn.cursor()

    filter_choice = st.radio(
        "Triage Filter",
        ["All Leads", "Unreviewed (new) Only", "High Band Only"],
        horizontal=True,
        key="lead_triage_filter",
    )

    triage_query = "SELECT onion, score, band, operational_status, review_status FROM leads WHERE (? IS NULL OR origin = ?)"
    triage_params: list[object] = [origin_filter, origin_filter]
    if filter_choice == "Unreviewed (new) Only":
        triage_query += " AND review_status = 'new'"
    elif filter_choice == "High Band Only":
        triage_query += " AND band = 'high'"
    triage_query += " ORDER BY score DESC"

    cur.execute(triage_query, triage_params)
    eligible_leads = cur.fetchall()

    if not eligible_leads:
        st.warning("No leads match the selected filter.")
    else:
        onion_options = [r["onion"] for r in eligible_leads]

        # Keep current selection if valid, otherwise pick first
        default_idx = 0
        if "current_lead_onion" in st.session_state and st.session_state["current_lead_onion"] in onion_options:
            default_idx = onion_options.index(st.session_state["current_lead_onion"])

        selected_onion = st.selectbox(
            "Select Lead to Review",
            onion_options,
            index=default_idx,
            format_func=lambda o: f"{format_address(o, show_full_onion)} | Score: {dict(next(r for r in eligible_leads if r['onion'] == o))['score']} ({format_op_status(dict(next(r for r in eligible_leads if r['onion'] == o))['operational_status'])})",
        )

        cur.execute(
            """
            SELECT onion, score, band, operational_status, doc_count, source_count,
                   review_status, reviewer, note, updated_at, origin, discovered_at
            FROM leads WHERE onion = ?
            """,
            (selected_onion,),
        )
        lead = cur.fetchone()

        # Score breakdown estimation
        base_keyword = min(50, lead["score"] - min(25, (lead["doc_count"] - 1) * 5) - min(25, (lead["source_count"] - 1) * 8))
        recurrence_comp = min(25, max(0, (lead["doc_count"] - 1) * 5))
        source_comp = min(25, max(0, (lead["source_count"] - 1) * 8))

        st.markdown(f"### Target: `{format_address(selected_onion, show_full_onion)}`")
        origin_badge = "🛰️ **Live Discovery (24h Ephemeral TTL)**" if lead["origin"] == "live" else "🧪 **Synthetic Benchmark Baseline**"
        st.caption(f"Origin: {origin_badge}")

        col_a, col_b, col_c, col_d, col_e = st.columns(5)
        col_a.metric("Composite Score", f"{lead['score']} / 100")
        col_b.metric("Priority Band", lead["band"].upper())
        col_c.metric("Status", format_op_status(lead["operational_status"]))
        col_d.metric("Document Frequency", lead["doc_count"])
        col_e.metric("Source Diversity", f"{lead['source_count']} pillars")

        st.progress(lead["score"] / 100)

        st.caption(
            f"**Score Formula Breakdown:** Context Keyword Weight: ~`{max(0, base_keyword)}/50` | "
            f"Recurrence Boost: `+{recurrence_comp}/25` | Source Diversity Boost: `+{source_comp}/25`"
        )

        st.markdown("---")
        st.subheader("Surrounding Context Snippets (Surface Web Mentions)")

        cur.execute(
            """
            SELECT om.context, d.fetched_at AS found_at, d.url, d.source, d.title
            FROM onion_mentions om
            JOIN documents d ON om.doc_id = d.id
            WHERE om.onion = ?
            ORDER BY om.id ASC
            """,
            (selected_onion,),
        )
        mentions = cur.fetchall()

        if mentions:
            for idx, m in enumerate(mentions, 1):
                with st.expander(f"Mention #{idx} — Source: {m['source']} ({m['title'] or 'Untitled'})", expanded=(idx == 1)):
                    st.markdown(f"**Document URL:** `{m['url']}`")
                    st.markdown(f"**Discovered / Fetched at:** `{m['found_at'] or 'Recorded during ingestion'}`")
                    st.markdown("**Context Snippet:**")
                    st.info(f"...{m['context']}...")
        else:
            st.info("No context snippets recorded for this lead.")

        st.markdown("---")
        st.subheader("Human Analyst Review & Triage")

        st.markdown(f"**Current Status:** `{lead['review_status'].upper()}` | **Infrastructure:** {format_op_status(lead['operational_status'])}")
        if lead["reviewer"]:
            st.caption(f"Last recorded reviewer: `{lead['reviewer']}` | Updated at: `{lead['updated_at']}`")

        # Operational status adjustment
        current_op = (lead["operational_status"] or "active").lower()
        op_options = ["active", "taken_down", "seized"]
        op_index = op_options.index(current_op) if current_op in op_options else 0

        selected_op_status = st.selectbox(
            "Operational Status (Ahmia Passive Verification)",
            op_options,
            index=op_index,
            format_func=lambda s: {"active": "🟢 Active (Online)", "taken_down": "🔴 Taken Down / Offline", "seized": "⚖️ Seized by Authorities"}.get(s, s),
            key=f"op_select_{selected_onion}",
        )

        note_key = f"note_area_{selected_onion}"
        note_input = st.text_area(
            "Reviewer Note",
            value=lead["note"] or "",
            placeholder="Enter context observations or investigative notes...",
            key=note_key,
        )

        btn_c1, btn_c2, btn_c3 = st.columns(3)

        def save_review(new_status: str):
            now_iso = datetime.now(timezone.utc).isoformat()
            typed_note = st.session_state.get(note_key, lead["note"] or "")
            status_changed = selected_op_status != current_op
            if status_changed and "[manual-status]" not in typed_note:
                typed_note = f"{typed_note.strip()} [manual-status]".strip()
            with conn:
                conn.execute(
                    """
                    UPDATE leads
                    SET review_status = ?, reviewer = ?, note = ?, updated_at = ?, operational_status = ?
                    WHERE onion = ?
                    """,
                    (new_status, reviewer_name, typed_note, now_iso, selected_op_status, selected_onion),
                )
            if status_changed:
                record_status_snapshot(conn=conn, recorded_at=now_iso)
            st.session_state["current_lead_onion"] = selected_onion
            st.session_state["review_alert"] = (
                f"✅ Lead `{format_address(selected_onion, show_full_onion)}` updated to **{new_status.upper()}** "
                f"({format_op_status(selected_op_status)}) by {reviewer_name}!"
            )
            st.rerun()

        with btn_c1:
            if st.button("✅ Relevant", use_container_width=True, key=f"btn_rel_{selected_onion}"):
                save_review("relevant")
        with btn_c2:
            if st.button("❌ Irrelevant", use_container_width=True, key=f"btn_irrel_{selected_onion}"):
                save_review("irrelevant")
        with btn_c3:
            if st.button("🚨 Escalate", use_container_width=True, key=f"btn_esc_{selected_onion}"):
                save_review("escalate")


# --- Page 4: Threat Network Graph ---
elif page == "4. Threat Network Graph":
    st.header("🕸️ Cross-Web Threat Knowledge Graph")
    st.caption(
        "Interactive entity-relationship network mapping surface-web discovery sources and articles "
        "to discovered Tor v3 hidden service infrastructure."
    )

    cur = conn.cursor()

    # Controls & Filters
    ctrl_col1, ctrl_col2, ctrl_col3, ctrl_col4 = st.columns([2, 2, 2, 2])
    with ctrl_col1:
        graph_bands = st.multiselect(
            "Priority Bands",
            ["high", "medium", "low"],
            default=["high", "medium"],
            help="Filter leads by priority score band",
        )
    with ctrl_col2:
        graph_op = st.selectbox(
            "Operational Status",
            ["All", "Active", "Taken Down", "Seized"],
            index=0,
            help="Filter by Ahmia passive verification status",
        )
    with ctrl_col3:
        min_src = st.slider(
            "Min Corroborating Sources",
            min_value=1,
            max_value=3,
            value=1,
            help="Filter leads corroborated across at least N distinct OSINT pillars",
        )
    with ctrl_col4:
        max_nodes = st.slider(
            "Max Leads in Graph",
            min_value=5,
            max_value=50,
            value=25,
            help="Cap lead count to maintain visual clarity",
        )

    # Build Graph Data
    graph_res = build_graph_data(
        conn=conn,
        selected_bands=graph_bands,
        selected_op=graph_op,
        min_sources=min_src,
        max_leads=max_nodes,
        show_full_onion=show_full_onion,
        origin=origin_filter,
    )

    stats = graph_res["stats"]

    # Graph KPI Metrics
    stat_c1, stat_c2, stat_c3, stat_c4 = st.columns(4)
    stat_c1.metric("Onion Leads Graphed", stats["total_onions"])
    stat_c2.metric("Active Discovery Pillars", stats["total_sources"])
    stat_c3.metric("Cross-Web Evidence Links", stats["total_edges"])
    multi_rate = (stats["multi_source_count"] / max(1, stats["total_onions"])) * 100
    stat_c4.metric("Multi-Source Corroborated", f"{stats['multi_source_count']} ({multi_rate:.0f}%)")

    st.markdown("<br/>", unsafe_allow_html=True)

    if graph_res["nodes"]:
        # Render Interactive Force-Directed Network Graph
        html_graph = render_interactive_network_html(graph_res["nodes"], graph_res["edges"])
        components.html(html_graph, height=620, scrolling=False)

        st.markdown("---")

        # Corroboration Breakdown Section
        st.subheader("📊 Cross-Source Corroboration Breakdown")
        st.caption("Detailed view of which clearnet sources leaked or corroborated each graphed hidden service.")

        if graph_res["matrix_data"]:
            df_mat = pd.DataFrame(graph_res["matrix_data"])

            chart_matrix = (
                alt.Chart(df_mat)
                .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
                .encode(
                    x=alt.X("Lead:N", sort="-y", title="Target .onion Hidden Service"),
                    y=alt.Y("Documents:Q", title="Document Mentions"),
                    color=alt.Color(
                        "Source:N",
                        scale=alt.Scale(
                            domain=["AHMIA", "RSS", "GITHUB", "SEED", "WEB_SEARCH"],
                            range=["#38BDF8", "#818CF8", "#34D399", "#A78BFA", "#F472B6"],
                        ),
                        legend=alt.Legend(title="OSINT Pillar", orient="top"),
                    ),
                    tooltip=["Lead", "Source", "Documents", "Band", "Score"],
                )
                .properties(height=340)
            )
            st.altair_chart(style_chart(chart_matrix), use_container_width=True)

        # Graph Export Actions
        st.markdown("##### 📦 Export Graph Intelligence")
        g_exp1, g_exp2 = st.columns(2)
        with g_exp1:
            stix_graph = generate_stix_bundle(
                masked=not show_full_onion,
                min_band=graph_bands[0] if len(graph_bands) == 1 else "all",
                origin=origin_filter,
            )
            st.download_button(
                "🛡️ Export Graphed Leads as STIX 2.1 (JSON)",
                data=json.dumps(stix_graph, indent=2),
                file_name=f"surfacetrace_graph_stix_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                mime="application/json",
                use_container_width=True,
            )
        with g_exp2:
            df_export_graph = pd.DataFrame([
                {
                    "Onion Address": n["label"],
                    "Threat Score": n["score"],
                    "Band": n["band"].upper(),
                    "Status": format_op_status(n["status"]),
                    "Sources": n["sources"],
                    "Documents": n["doc_count"],
                    "Review Status": n["review_status"].upper(),
                }
                for n in graph_res["nodes"]
                if n["type"] == "onion"
            ])
            csv_graph = df_export_graph.to_csv(index=False)
            st.download_button(
                "📥 Export Graphed Leads (CSV)",
                data=csv_graph,
                file_name=f"surfacetrace_graphed_leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
                use_container_width=True,
            )
    else:
        st.info("No threat leads found matching the graph filter criteria.")


# --- Page 5: Volatility & Decay ---
elif page == "5. Volatility & Decay":
    st.header("📉 Infrastructure Volatility & Decay Tracker")
    st.caption(
        "Longitudinal survival analysis of discovered `.onion` infrastructure across days and "
        "run-over-run status checks (Active vs. Taken Down vs. Seized)."
    )

    ensure_history_populated(conn=conn)
    vol = compute_volatility_metrics(conn, origin_filter=origin_filter)
    summary = vol["current_summary"]
    timeline = vol["timeline"]
    delta = vol["run_delta"]
    band_decay = vol["band_decay"]
    ttl_stats = vol.get("ttl_stats", {})

    st.info(
        f"🔒 **24h Ephemeral Live Retention Active:** Currently holding **{ttl_stats.get('live_docs_active', 0)}** live doc(s) & "
        f"**{ttl_stats.get('live_leads_active', 0)}** live lead(s) within the 24-hour window. "
        f"**{ttl_stats.get('purged_docs_total', 0)}** expired live doc(s) & **{ttl_stats.get('purged_leads_total', 0)}** expired live lead(s) "
        f"have been safely auto-purged while preserving anonymous aggregate statistics in the charts below."
    )

    def _build_timeline_chart(tl_rows: list[dict]) -> alt.Chart:
        melted = []
        for t in tl_rows:
            melted.append({"Day": t["day_label"], "DayOrder": t["run_id"], "Status": "Active %", "Percentage": t["active_pct"], "Count": t["active"]})
            melted.append({"Day": t["day_label"], "DayOrder": t["run_id"], "Status": "Taken Down %", "Percentage": t["taken_down_pct"], "Count": t["taken_down"]})
            melted.append({"Day": t["day_label"], "DayOrder": t["run_id"], "Status": "Seized %", "Percentage": t["seized_pct"], "Count": t["seized"]})
        df_melt = pd.DataFrame(melted)
        return (
            alt.Chart(df_melt)
            .mark_line(point=True, strokeWidth=3)
            .encode(
                x=alt.X("Day:N", sort=alt.SortField(field="DayOrder", order="ascending"), title="Monitoring Timeline"),
                y=alt.Y("Percentage:Q", scale=alt.Scale(domain=[0, 100]), title="Share of Links (%)"),
                color=alt.Color(
                    "Status:N",
                    scale=alt.Scale(
                        domain=["Active %", "Taken Down %", "Seized %"],
                        range=["#10B981", "#EF4444", "#F59E0B"],
                    ),
                    legend=alt.Legend(title="Status", orient="bottom"),
                ),
                tooltip=["Day", "Status", "Percentage", "Count"],
            )
            .properties(height=340)
        )

    def _build_timeline_table(tl_rows: list[dict]) -> pd.DataFrame:
        return pd.DataFrame([
            {
                "Run #": t["run_id"],
                "Timeline": t["day_label"],
                "Timestamp": t["date_str"],
                "Total Links": t["total"],
                "Active (#)": t["active"],
                "Active (%)": f"{t['active_pct']:.1f}%",
                "Taken Down (#)": t["taken_down"],
                "Taken Down (%)": f"{t['taken_down_pct']:.1f}%",
                "Seized (#)": t["seized"],
                "Seized (%)": f"{t['seized_pct']:.1f}%",
            }
            for t in tl_rows
        ])

    if summary["total"] == 0:
        if origin_filter == "live":
            st.warning("No live `.onion` leads are active in the current 24h window. Switch Data Scope to `All (Baseline + Live)` or wait for the next 30-minute cycle.")
            if timeline:
                st.subheader("📈 Historical Live Telemetry (Purged Leads Retained Anonymously)")
                st.altair_chart(style_chart(_build_timeline_chart(timeline)), use_container_width=True)
                st.markdown("##### 🗂️ Run-by-Run Anonymous Live Figures")
                st.dataframe(_build_timeline_table(timeline), use_container_width=True)
        else:
            st.info("No leads discovered yet. Run the pipeline or seed demo data to track infrastructure volatility.")
    else:
        # 1. Current Overall Active vs Taken Down Figures & Percentages
        v_c1, v_c2, v_c3, v_c4 = st.columns(4)
        v_c1.metric("Total Tracked Links", f"{summary['total']}")
        v_c2.metric(
            "🟢 Active Now",
            f"{summary['active']} ({summary['active_pct']:.1f}%)",
            help="Discovered links currently active on Ahmia clearnet index",
        )
        v_c3.metric(
            "🔴 Taken Down",
            f"{summary['taken_down']} ({summary['taken_down_pct']:.1f}%)",
            help="Discovered links now offline or taken down",
        )
        v_c4.metric(
            "⚖️ Law Enforcement Seized",
            f"{summary['seized']} ({summary['seized_pct']:.1f}%)",
            help="Discovered links seized by authorities",
        )

        st.markdown("---")

        # 2. Last Run vs Current Run Check
        st.subheader("🔄 Last Run vs. Current Run Check (Are Last Run's Links Active Now?)")
        if delta["has_comparison"]:
            st.caption(
                f"Comparing **Run #{delta['prev_run_id']}** ({delta['prev_time'][:19].replace('T', ' ')} UTC) "
                f"against **Latest Run #{delta['curr_run_id']}** ({delta['curr_time'][:19].replace('T', ' ')} UTC)."
            )

            d_c1, d_c2, d_c3, d_c4 = st.columns(4)
            d_c1.metric(
                "Active in Last Run",
                f"{delta['prev_active_count']}",
                help=f"Links that were active during Run #{delta['prev_run_id']}",
            )
            d_c2.metric(
                "Still Active Now",
                f"{delta['still_active_count']} / {delta['prev_active_count']}",
                delta=f"{delta['still_active_pct']:.1f}% retained",
                help="Share of links active in the previous run that remain active now",
            )
            newly_down_total = len(delta["newly_taken_down"]) + len(delta["newly_seized"])
            d_c3.metric(
                "Newly Down / Seized",
                f"{newly_down_total}",
                delta=f"-{newly_down_total} offline" if newly_down_total > 0 else "0 offline",
                delta_color="inverse",
                help="Links active in the last run that have since gone down or been seized",
            )
            revived_cnt = len(delta["revived"])
            d_c4.metric(
                "Revived / Re-emerged",
                f"{revived_cnt}",
                delta=f"+{revived_cnt} back online" if revived_cnt > 0 else "0 revived",
                help="Links that were offline in the last run and returned active",
            )

            # Filterable Last-Run Link Status Table
            last_links = delta["last_run_links"]
            if last_links:
                filter_mode = st.radio(
                    "Filter Last-Run Links",
                    ["Changed Status Only", "All Last-Run Links", "Still Active", "Newly Down / Seized", "Revived"],
                    horizontal=True,
                    key="volatility_run_filter",
                )

                filtered_links = []
                for item in last_links:
                    if filter_mode == "Changed Status Only" and item["change_label"] == "Unchanged":
                        continue
                    if filter_mode == "Still Active" and not item["is_active_now"]:
                        continue
                    if filter_mode == "Newly Down / Seized" and item["change_label"] not in ("Newly Taken Down", "Newly Seized"):
                        continue
                    if filter_mode == "Revived" and item["change_label"] != "Revived":
                        continue
                    filtered_links.append(item)

                if filtered_links:
                    df_last_run = pd.DataFrame([
                        {
                            "Onion Address": format_address(item["onion"], show_full_onion),
                            "Score": item["score"],
                            "Band": item["band"].upper(),
                            f"Run #{delta['prev_run_id']} Status": format_op_status(item["prev_status"]),
                            f"Current (Run #{delta['curr_run_id']})": format_op_status(item["curr_status"]),
                            "Active Now?": "✅ Yes" if item["is_active_now"] else "❌ No",
                            "Transition": item["change_label"],
                        }
                        for item in filtered_links
                    ])
                    st.dataframe(df_last_run, use_container_width=True)
                else:
                    st.info(f"No links match the '{filter_mode}' filter for the latest run comparison.")
        else:
            st.info("At least two recorded runs are needed to compute run-over-run status changes.")

        st.markdown("---")

        # 3. Longitudinal Multi-Day Survival & Comparison (e.g., Day 0 vs Day 5)
        st.subheader("📅 Multi-Day Survival & Decay Comparison (Day 0 → Day N)")
        st.caption(
            "Tracks how many discovered `.onion` services stay active vs. get taken down over consecutive days."
        )

        if timeline:
            baseline = timeline[0]
            day_options = [t["day_label"] for t in timeline]
            # Default comparison to Day 5 if available, otherwise latest checkpoint
            default_day_idx = day_options.index("Day 5") if "Day 5" in day_options else len(day_options) - 1

            comp_col1, comp_col2 = st.columns([2, 3])
            with comp_col1:
                selected_day_label = st.selectbox(
                    "Compare Discovery Baseline (Day 0) Against:",
                    day_options,
                    index=default_day_idx,
                    key="volatility_day_compare",
                )
            selected_cp = next(t for t in timeline if t["day_label"] == selected_day_label)

            with comp_col2:
                retention_vs_base = (selected_cp["active"] / max(1, baseline["active"])) * 100.0
                attrition_count = max(0, baseline["active"] - selected_cp["active"])
                st.info(
                    f"**Cohort Comparison ({baseline['day_label']} vs. {selected_cp['day_label']}):** "
                    f"Started with **{baseline['active']}** active links ({baseline['active_pct']:.1f}%) → "
                    f"**{selected_cp['active']}** active on **{selected_cp['day_label']}** "
                    f"(**{retention_vs_base:.1f}%** survival rate, **{attrition_count}** taken down/seized)."
                )

            # Survival & Decay Multi-Line Chart
            chart_col1, chart_col2 = st.columns([3, 2])
            with chart_col1:
                st.markdown("##### 📈 Active vs. Taken Down Percentage Over Time")
                st.altair_chart(style_chart(_build_timeline_chart(timeline)), use_container_width=True)

            with chart_col2:
                st.markdown("##### 📊 Survival vs. Decay by Priority Band")
                band_rows = []
                for b in band_decay:
                    band_rows.append({"Band": b["band"], "State": "Active", "Count": b["active"], "Pct": b["active_pct"]})
                    band_rows.append({"Band": b["band"], "State": "Down / Seized", "Count": b["taken_down"] + b["seized"], "Pct": b["down_pct"]})

                df_band_decay = pd.DataFrame(band_rows)
                band_decay_chart = (
                    alt.Chart(df_band_decay)
                    .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                    .encode(
                        x=alt.X("Band:N", sort=["High", "Medium", "Low"], title="Threat Priority Band"),
                        y=alt.Y("Pct:Q", scale=alt.Scale(domain=[0, 100]), title="Share (%)"),
                        color=alt.Color(
                            "State:N",
                            scale=alt.Scale(
                                domain=["Active", "Down / Seized"],
                                range=["#10B981", "#EF4444"],
                            ),
                            legend=alt.Legend(title="Current State", orient="bottom"),
                        ),
                        tooltip=["Band", "State", "Count", "Pct"],
                    )
                    .properties(height=340)
                )
                st.altair_chart(style_chart(band_decay_chart), use_container_width=True)

            # Full Day-by-Day Snapshot Table
            st.markdown("##### 🗂️ Day-by-Day Infrastructure Reachability Figures")
            st.dataframe(_build_timeline_table(timeline), use_container_width=True)

conn.close()
