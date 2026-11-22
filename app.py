"""SurfaceTrace-IN Review Dashboard.

Owned by Devanshi.
Run with: streamlit run app.py
Features 4 interactive pages:
  1. Overview: stats, interactive Altair graphs (Active vs. Taken Down, Priority Bands, Sources, STIX Export).
  2. Leads: filterable, sortable list with multi-parameter search (Band, Review, Operational Status, STIX & CSV Export).
  3. Lead Detail: score breakdown, context snippets, review & operational status update buttons.
  4. Threat Network Graph: interactive cross-web entity-relationship knowledge graph (force-directed canvas).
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

from st.graph import build_graph_data, render_interactive_network_html  # noqa: E402
from st.stix import generate_stix_bundle  # noqa: E402

st.set_page_config(
    page_title="SurfaceTrace-IN Dashboard",
    page_icon="🛡️",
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
st.sidebar.title("SurfaceTrace-IN")
st.sidebar.caption("Surface-Web OSINT Discovery for Terrorism-related .onion Footprints")

reviewer_name = st.sidebar.text_input("Reviewer Name", value="Analyst")
show_full_onion = st.sidebar.toggle("Show Full .onion Addresses (Team Only)", value=False)

page = st.sidebar.radio(
    "Navigation",
    ["1. Overview", "2. Leads", "3. Lead Detail", "4. Threat Network Graph"],
)

st.sidebar.markdown("---")
st.sidebar.info(
    "⚠️ **Hard Rule:** This pipeline operates exclusively on surface-web data. "
    "Never connect to or visit any `.onion` service."
)

conn = get_connection()


# --- Page 1: Overview ---
if page == "1. Overview":
    st.header("📊 Pipeline & Infrastructure Overview")

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM documents")
    total_docs = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM onion_mentions")
    total_mentions = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM leads")
    total_leads = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM leads WHERE review_status IN ('relevant', 'irrelevant', 'escalate')")
    reviewed_leads = cur.fetchone()[0]

    # Operational status counts
    try:
        cur.execute("SELECT operational_status, COUNT(*) as cnt FROM leads GROUP BY operational_status")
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

    # Infrastructure Status KPIs (Ahmia Verification)
    st.subheader("🛡️ Infrastructure Status (Ahmia Passive Verification)")
    st.caption("Passively verified via Ahmia clearnet indexing — strictly zero-Tor connectivity.")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("🟢 Active Threat Sites", f"{active_cnt}", help="Currently active and indexed on Ahmia clearnet")
    m2.metric("🔴 Taken Down / Offline", f"{down_cnt}", help="Unreachable, offline, or purged from crawl snapshots")
    m3.metric("⚖️ Law Enforcement Seized", f"{seized_cnt}", help="Confirmed domain seizure by judicial authorities")
    active_rate = (active_cnt / max(1, total_leads)) * 100
    m4.metric("Active Availability Rate", f"{active_rate:.1f}%")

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

            donut_chart = (
                alt.Chart(df_donut)
                .mark_arc(innerRadius=65, stroke="#1E293B", strokeWidth=2)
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
            st.altair_chart(donut_chart, use_container_width=True)
        else:
            st.info("No leads available.")

    with g_col2:
        st.markdown("##### 📊 Operational Status by Priority Band")
        try:
            cur.execute("""
                SELECT band, operational_status, COUNT(*) as cnt
                FROM leads
                GROUP BY band, operational_status
            """)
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
            st.altair_chart(stacked_chart, use_container_width=True)
        else:
            st.info("No status data available.")

    st.markdown("---")

    # Interactive Graph Row 2: Score Bands & Sources
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Leads by Score Band")
        cur.execute("SELECT band, COUNT(*) as cnt FROM leads GROUP BY band ORDER BY cnt DESC")
        band_data = cur.fetchall()
        if band_data:
            df_band = pd.DataFrame(band_data, columns=["Band", "Count"])
            df_band["Band_Cap"] = df_band["Band"].str.capitalize()
            band_chart = (
                alt.Chart(df_band)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, color="#38BDF8")
                .encode(
                    x=alt.X("Band_Cap:N", sort=["High", "Medium", "Low"], title="Band"),
                    y=alt.Y("Count:Q", title="Lead Count"),
                    tooltip=["Band_Cap", "Count"],
                )
                .properties(height=280)
            )
            st.altair_chart(band_chart, use_container_width=True)
        else:
            st.info("No leads scored yet.")

    with col2:
        st.subheader("Documents by OSINT Pillar")
        cur.execute("SELECT source, COUNT(*) as cnt FROM documents GROUP BY source ORDER BY cnt DESC")
        source_data = cur.fetchall()
        if source_data:
            df_src = pd.DataFrame(source_data, columns=["Source", "Count"])
            src_chart = (
                alt.Chart(df_src)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, color="#818CF8")
                .encode(
                    x=alt.X("Source:N", sort="-y", title="Collector Source"),
                    y=alt.Y("Count:Q", title="Document Count"),
                    tooltip=["Source", "Count"],
                )
                .properties(height=280)
            )
            st.altair_chart(src_chart, use_container_width=True)
        else:
            st.info("No documents collected yet.")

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
            FROM leads ORDER BY score DESC
            """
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
    with exp_c2:
        stix_all = generate_stix_bundle(masked=not show_full_onion, min_band="all")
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
        WHERE 1=1
    """
    params = []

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
            stix_bundle = generate_stix_bundle(masked=not show_full_onion, min_band="all")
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

    triage_query = "SELECT onion, score, band, operational_status, review_status FROM leads"
    if filter_choice == "Unreviewed (new) Only":
        triage_query += " WHERE review_status = 'new'"
    elif filter_choice == "High Band Only":
        triage_query += " WHERE band = 'high'"
    triage_query += " ORDER BY score DESC"

    cur.execute(triage_query)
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
                   review_status, reviewer, note, updated_at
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
            with conn:
                conn.execute(
                    """
                    UPDATE leads
                    SET review_status = ?, reviewer = ?, note = ?, updated_at = ?, operational_status = ?
                    WHERE onion = ?
                    """,
                    (new_status, reviewer_name, typed_note, now_iso, selected_op_status, selected_onion),
                )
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
            st.altair_chart(chart_matrix, use_container_width=True)

        # Graph Export Actions
        st.markdown("##### 📦 Export Graph Intelligence")
        g_exp1, g_exp2 = st.columns(2)
        with g_exp1:
            stix_graph = generate_stix_bundle(
                masked=not show_full_onion,
                min_band=graph_bands[0] if len(graph_bands) == 1 else "all",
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

conn.close()
