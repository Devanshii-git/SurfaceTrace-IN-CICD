"""Unit tests for Cross-Web Threat Knowledge Graph (st.graph).

Tests graph node-link extraction, cross-corroboration matrix building,
and HTML5/Canvas visualization generation.
"""
from __future__ import annotations

from pathlib import Path

from st.db import get_conn, init_db
from st.graph import build_graph_data, render_interactive_network_html
from tests.helpers import make_valid_v3


def test_build_graph_data(tmp_path: Path):
    db_file = tmp_path / "test_graph.db"
    init_db(db_file)

    addr_high = make_valid_v3()
    addr_med = make_valid_v3()

    conn = get_conn(db_file)
    with conn:
        conn.execute("INSERT INTO documents (id, url, source, status) VALUES (1, 'https://ahmia.fi/search?q=1', 'ahmia', 'done')")
        conn.execute("INSERT INTO documents (id, url, source, status) VALUES (2, 'https://github.com/threats', 'github', 'done')")

        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 1, 'ctx1')", (addr_high,))
        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 2, 'ctx2')", (addr_high,))
        conn.execute("INSERT INTO onion_mentions (onion, doc_id, context) VALUES (?, 1, 'ctx3')", (addr_med,))

        conn.execute(
            """
            INSERT INTO leads (onion, score, band, operational_status, doc_count, source_count, review_status)
            VALUES (?, 75, 'high', 'active', 2, 2, 'relevant'),
                   (?, 45, 'medium', 'taken_down', 1, 1, 'new')
            """,
            (addr_high, addr_med),
        )

    # 1. Test build with high band only
    graph_high = build_graph_data(conn, selected_bands=["high"], min_sources=1, max_leads=10)
    assert graph_high["stats"]["total_onions"] == 1
    assert graph_high["stats"]["total_sources"] == 2
    assert graph_high["stats"]["multi_source_count"] == 1

    nodes = graph_high["nodes"]
    source_nodes = [n for n in nodes if n["type"] == "source"]
    onion_nodes = [n for n in nodes if n["type"] == "onion"]

    assert len(source_nodes) == 2
    assert len(onion_nodes) == 1
    assert onion_nodes[0]["color"] == "#EF4444"  # Red for high band

    # 2. Test build with both bands
    graph_all = build_graph_data(conn, selected_bands=["high", "medium"], min_sources=1, max_leads=10)
    assert graph_all["stats"]["total_onions"] == 2
    assert len([n for n in graph_all["nodes"] if n["type"] == "onion"]) == 2

    # Matrix data check
    assert len(graph_all["matrix_data"]) >= 3

    # 3. Test HTML rendering
    html = render_interactive_network_html(graph_all["nodes"], graph_all["edges"])
    assert "<canvas id=\"canvas\"></canvas>" in html
    assert "Threat Network Legend" in html
    assert "const nodes =" in html
    assert "const edges =" in html

    conn.close()
