"""SurfaceTrace-IN Review Dashboard.

Owned by Devanshi.
Run with: streamlit run app.py
Features 3 interactive pages:
  1. Overview: stats, interactive Altair graphs (Active vs. Taken Down, Priority Bands, Sources).
  2. Leads: filterable, sortable list with multi-parameter search (Band, Review, Operational Status).
  3. Lead Detail: score breakdown, context snippets, review & operational status update buttons.
Addresses are masked by default (first 8 chars + ...) with a toggle for team review.
"""
from __future__ import annotations

import io
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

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
    ["1. Overview", "2. Leads", "3. Lead Detail"],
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
        total_inf = max(1, df_donut["Count"].sum())
        df_donut["Percentage"] = (df_donut["Count"] / total_inf * 100).round(1).astype(str) + "%"

        donut_chart = (
            alt.Chart(df_donut)
            .mark_arc(innerRadius=65, stroke="#0F172A", strokeWidth=2)
            .encode(
                theta=alt.Theta(field="Count", type="quantitative"),
                color=alt.Color(
                    field="Status",
                    type="nominal",
                    scale=alt.Scale(
                        domain=["Active", "Taken Down", "Seized"],
                        range=["#10B981", "#EF4444", "#F59E0B"],
                    ),
                    legend=alt.Legend(title="Status", orient="bottom"),
                ),
                tooltip=["Status", "Count", "Percentage"],
            )
            .properties(height=320)
        )
        st.altair_chart(donut_chart, use_container_width=True)

    with g_col2:
        st.markdown("##### 📊 Status Across Threat Priority Bands")
        try:
            cur.execute("SELECT band, operational_status, COUNT(*) as cnt FROM leads GROUP BY band, operational_status")
            band_op_rows = cur.fetchall()
            band_op_data = []
            for r in band_op_rows:
                st_label = {
                    "active": "Active",
                    "taken_down": "Taken Down",
                    "seized": "Seized",
                }.get(r["operational_status"], "Active")
                band_op_data.append({
                    "Band": r["band"].capitalize(),
                    "Status": st_label,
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

    st.subheader("Review Progress by Status")
    cur.execute("SELECT review_status, COUNT(*) as cnt FROM leads GROUP BY review_status")
    status_data = cur.fetchall()
    if status_data:
        df_status = pd.DataFrame(status_data, columns=["Review Status", "Count"])
        st.dataframe(df_status, use_container_width=True)


# --- Page 2: Leads ---
elif page == "2. Leads":
    st.header("📋 Discovered Leads Catalog")

    col_f1, col_f2, col_f3, col_f4 = st.columns(4)
    with col_f1:
        band_disp = st.selectbox("Filter by Band", ["All", "High", "Medium", "Low"], key="p2_band")
        band_filter = band_disp.lower()
    with col_f2:
        status_disp = st.selectbox("Filter by Review Status", ["All", "New", "Relevant", "Irrelevant", "Escalate"], key="p2_status")
        status_filter = status_disp.lower()
    with col_f3:
        op_disp = st.selectbox("Filter by Operational Status", ["All", "Active", "Taken Down", "Seized"], key="p2_op_status")
        op_filter_map = {"all": "all", "active": "active", "taken down": "taken_down", "seized": "seized"}
        op_filter = op_filter_map.get(op_disp.lower(), "all")
    with col_f4:
        search_query = st.text_input("Search (Address / Note)", "", key="p2_search")

    query = (
        "SELECT onion, score, band, operational_status, doc_count, source_count, "
        "review_status, reviewer, note, updated_at FROM leads WHERE 1=1"
    )
    params = []

    if band_filter != "all":
        query += " AND band = ?"
        params.append(band_filter)
    if status_filter != "all":
        query += " AND review_status = ?"
        params.append(status_filter)
    if op_filter != "all":
        query += " AND operational_status = ?"
        params.append(op_filter)
    if search_query:
        query += " AND (onion LIKE ? OR note LIKE ?)"
        params.extend([f"%{search_query}%", f"%{search_query}%"])

    query += " ORDER BY score DESC, doc_count DESC"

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

        # Export Masked CSV button
        csv_buffer = io.StringIO()
        export_df = df_leads.copy()
        export_df["Onion Address"] = export_df["Raw Onion"].apply(mask_onion)
        export_df.drop(columns=["Raw Onion"]).to_csv(csv_buffer, index=False)

        st.download_button(
            label="📥 Export Masked CSV",
            data=csv_buffer.getvalue(),
            file_name=f"surfacetrace_leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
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

    if filter_choice == "Unreviewed (new) Only":
        cur.execute("SELECT onion, score, band, review_status, operational_status FROM leads WHERE review_status = 'new' ORDER BY score DESC")
    elif filter_choice == "High Band Only":
        cur.execute("SELECT onion, score, band, review_status, operational_status FROM leads WHERE band = 'high' ORDER BY score DESC")
    else:
        cur.execute("SELECT onion, score, band, review_status, operational_status FROM leads ORDER BY score DESC")

    all_leads = cur.fetchall()

    if not all_leads:
        st.info(f"No leads matching triage filter '{filter_choice}'.")
    else:
        lead_options = [r["onion"] for r in all_leads]

        prev_onion = st.session_state.get("current_lead_onion")
        default_index = 0
        if prev_onion and prev_onion in lead_options:
            default_index = lead_options.index(prev_onion)

        selected_idx = st.selectbox(
            "Select Lead to Review",
            range(len(lead_options)),
            index=default_index,
            format_func=lambda idx: (
                f"{format_address(all_leads[idx]['onion'], show_full_onion)} | "
                f"Score: {all_leads[idx]['score']} | "
                f"{format_op_status(all_leads[idx]['operational_status'])} | "
                f"[{all_leads[idx]['review_status'].upper()}]"
            ),
            key="lead_detail_selector",
        )

        selected_onion = lead_options[selected_idx]
        st.session_state["current_lead_onion"] = selected_onion

        cur.execute("SELECT * FROM leads WHERE onion = ?", (selected_onion,))
        lead = cur.fetchone()

        st.subheader(f"Address: `{format_address(selected_onion, show_full_onion)}`")

        col_m1, col_m2, col_m3, col_m4, col_m5 = st.columns(5)
        col_m1.metric("Threat Score", lead["score"])
        col_m2.metric("Band", lead["band"].upper())
        col_m3.metric("Operational Status", format_op_status(lead["operational_status"]))
        col_m4.metric("Doc Count", lead["doc_count"])
        col_m5.metric("Source Count", lead["source_count"])

        st.markdown("### Context Mentions & Source Pages")
        cur.execute(
            """
            SELECT om.context, d.url, d.title, d.source
            FROM onion_mentions om
            JOIN documents d ON om.doc_id = d.id
            WHERE om.onion = ?
            """,
            (selected_onion,),
        )
        mentions = cur.fetchall()

        if mentions:
            for i, m in enumerate(mentions, 1):
                with st.expander(f"Mention #{i} — Source: {m['source']} | Page: {m['title'] or m['url']}"):
                    st.markdown(f"**Source URL:** `{m['url']}`")
                    st.markdown("**Context Snippet (max 300 chars):**")
                    st.code(m["context"], language="text")
        else:
            st.info("No mentions found for this address.")

        st.markdown("---")
        st.subheader("Human Review & Status Annotation")

        status_badge_map = {
            "relevant": "🟢 **RELEVANT**",
            "irrelevant": "🔴 **IRRELEVANT**",
            "escalate": "🚨 **ESCALATE (RULE 4 STOP)**",
            "new": "🟡 **NEW (UNREVIEWED)**",
        }
        badge = status_badge_map.get(lead["review_status"], lead["review_status"].upper())
        st.markdown(f"Current Review Status: {badge}")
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

conn.close()
