"""Cross-Web Threat Knowledge Graph module for SurfaceTrace-IN.

Constructs bipartite and entity-relationship graph data linking surface-web
discovery sources (Ahmia, RSS, GitHub, Web Search) and documents to
cryptographically verified Tor v3 hidden service infrastructure.
Renders self-contained interactive HTML5/Canvas network visualizations for Streamlit.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from st.export import mask_onion

SOURCE_COLORS = {
    "ahmia": "#38BDF8",     # Sky blue
    "rss": "#818CF8",       # Indigo
    "github": "#34D399",    # Mint green
    "seed": "#A78BFA",      # Purple
    "web_search": "#F472B6", # Pink
}

BAND_COLORS = {
    "high": "#EF4444",      # Crimson red
    "medium": "#F59E0B",    # Amber
    "low": "#10B981",       # Emerald green
}


def build_graph_data(
    conn: sqlite3.Connection,
    selected_bands: list[str],
    selected_op: str = "All",
    min_sources: int = 1,
    max_leads: int = 25,
    show_full_onion: bool = False,
) -> dict[str, Any]:
    """Extract node-link graph data and cross-corroboration matrix from SQLite.

    Returns:
        Dictionary containing nodes, edges, matrix_data, and graph summary stats.
    """
    cur = conn.cursor()

    # 1. Filter leads
    band_filter = selected_bands or ["high", "medium", "low"]
    placeholders = ",".join("?" for _ in band_filter)
    query = (
        "SELECT onion, score, band, operational_status, doc_count, source_count, review_status "
        f"FROM leads WHERE band IN ({placeholders}) AND source_count >= ?"  # nosec B608
    )
    params: list[Any] = list(band_filter) + [min_sources]

    if selected_op.lower() != "all":
        query += " AND operational_status = ?"
        params.append(selected_op.lower())

    query += " ORDER BY score DESC LIMIT ?"
    params.append(max_leads)

    cur.execute(query, params)
    lead_rows = cur.fetchall()

    if not lead_rows:
        return {
            "nodes": [],
            "edges": [],
            "matrix_data": [],
            "stats": {"total_onions": 0, "total_sources": 0, "total_edges": 0, "multi_source_count": 0},
        }

    onion_set = [r["onion"] for r in lead_rows]
    onion_placeholders = ",".join("?" for _ in onion_set)

    # 2. Query mention sources and document counts per onion
    mention_query = (
        "SELECT om.onion, d.source, COUNT(DISTINCT d.id) as doc_cnt "
        "FROM onion_mentions om JOIN documents d ON om.doc_id = d.id "
        f"WHERE om.onion IN ({onion_placeholders}) GROUP BY om.onion, d.source"  # nosec B608
    )
    cur.execute(mention_query, onion_set)
    mention_rows = cur.fetchall()

    # Group mentions by onion
    onion_sources: dict[str, dict[str, int]] = {}
    distinct_sources: set[str] = set()
    for row in mention_rows:
        o = row["onion"]
        s = row["source"] or "web_search"
        cnt = row["doc_cnt"]
        distinct_sources.add(s)
        if o not in onion_sources:
            onion_sources[o] = {}
        onion_sources[o][s] = cnt

    # 3. Build Nodes
    nodes: list[dict[str, Any]] = []

    # Source Hub Nodes
    for src in sorted(distinct_sources):
        nodes.append({
            "id": f"src_{src}",
            "label": f"SOURCE: {src.upper()}",
            "type": "source",
            "color": SOURCE_COLORS.get(src, "#64748B"),
            "size": 22,
            "source_name": src,
        })

    # Onion Lead Nodes
    matrix_data: list[dict[str, Any]] = []
    multi_source_count = 0

    for r in lead_rows:
        onion = r["onion"]
        display_label = onion if show_full_onion else mask_onion(onion)
        score = r["score"]
        band = r["band"]
        op_status = r["operational_status"] or "active"
        source_count = r["source_count"]

        if source_count > 1:
            multi_source_count += 1

        src_dict = onion_sources.get(onion, {})
        src_names = ", ".join(sorted(src_dict.keys())) if src_dict else "unknown"

        nodes.append({
            "id": onion,
            "label": display_label,
            "type": "onion",
            "score": score,
            "band": band,
            "status": op_status,
            "color": BAND_COLORS.get(band, "#38BDF8"),
            "size": max(10, min(24, int(10 + (score / 100) * 14))),
            "sources": src_names,
            "doc_count": r["doc_count"],
            "source_count": source_count,
            "review_status": r["review_status"],
        })

        # Build matrix records for Altair
        for s, doc_cnt in src_dict.items():
            matrix_data.append({
                "Lead": display_label,
                "Source": s.upper(),
                "Documents": doc_cnt,
                "Band": band.capitalize(),
                "Score": score,
            })

    # 4. Build Edges
    edges: list[dict[str, Any]] = []
    for onion, src_map in onion_sources.items():
        for s, doc_cnt in src_map.items():
            edges.append({
                "source": f"src_{s}",
                "target": onion,
                "weight": doc_cnt,
                "color": SOURCE_COLORS.get(s, "#64748B"),
            })

    stats = {
        "total_onions": len(lead_rows),
        "total_sources": len(distinct_sources),
        "total_edges": len(edges),
        "multi_source_count": multi_source_count,
    }

    return {
        "nodes": nodes,
        "edges": edges,
        "matrix_data": matrix_data,
        "stats": stats,
    }


def render_interactive_network_html(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
    """Generate self-contained interactive HTML5/Canvas force-directed network graph."""
    nodes_json = json.dumps(nodes)
    edges_json = json.dumps(edges)

    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<style>
  body {{
    margin: 0;
    padding: 0;
    background-color: #0E1117;
    color: #F8FAFC;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    overflow: hidden;
    user-select: none;
  }}
  #graph-container {{
    position: relative;
    width: 100vw;
    height: 100vh;
  }}
  canvas {{
    display: block;
    width: 100%;
    height: 100%;
    cursor: grab;
  }}
  canvas:active {{
    cursor: grabbing;
  }}
  .ui-overlay {{
    position: absolute;
    top: 12px;
    left: 12px;
    background: rgba(15, 23, 42, 0.85);
    backdrop-filter: blur(8px);
    border: 1px solid rgba(148, 163, 184, 0.2);
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 12px;
    pointer-events: none;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4);
  }}
  .legend-item {{
    display: flex;
    align-items: center;
    margin: 3px 0;
  }}
  .legend-dot {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    margin-right: 8px;
    display: inline-block;
  }}
  .controls-overlay {{
    position: absolute;
    top: 12px;
    right: 12px;
    display: flex;
    gap: 8px;
  }}
  .ctrl-btn {{
    background: #1E293B;
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 0.3);
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.2s;
  }}
  .ctrl-btn:hover {{
    background: #334155;
    border-color: #38BDF8;
  }}
  #tooltip {{
    position: absolute;
    display: none;
    background: rgba(15, 23, 42, 0.95);
    border: 1px solid #38BDF8;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 11px;
    line-height: 1.4;
    color: #F1F5F9;
    pointer-events: none;
    box-shadow: 0 4px 16px rgba(0,0,0,0.6);
    max-width: 280px;
    z-index: 100;
  }}
</style>
</head>
<body>
<div id="graph-container">
  <canvas id="canvas"></canvas>
  <div class="ui-overlay">
    <div style="font-weight: 700; margin-bottom: 6px; color: #38BDF8;">Threat Network Legend</div>
    <div class="legend-item"><span class="legend-dot" style="background:#EF4444;"></span>High Priority Lead (Score ≥60)</div>
    <div class="legend-item"><span class="legend-dot" style="background:#F59E0B;"></span>Medium Priority Lead (30-59)</div>
    <div class="legend-item"><span class="legend-dot" style="background:#10B981;"></span>Low Priority Lead (&lt;30)</div>
    <div class="legend-item"><span class="legend-dot" style="background:#38BDF8;"></span>Clearnet Collector Source</div>
    <div style="margin-top: 6px; font-size: 10px; color: #94A3B8;">Drag nodes • Scroll to zoom • Drag space to pan</div>
  </div>
  <div class="controls-overlay">
    <button class="ctrl-btn" id="btn-toggle-sim">⏸ Pause</button>
    <button class="ctrl-btn" id="btn-reset-view">⟲ Reset View</button>
  </div>
  <div id="tooltip"></div>
</div>

<script>
const nodes = {nodes_json};
const edges = {edges_json};

const canvas = document.getElementById("canvas");
const ctx = canvas.getContext("2d");
const container = document.getElementById("graph-container");
const tooltip = document.getElementById("tooltip");

let width, height;
function resize() {{
  width = container.clientWidth;
  height = container.clientHeight;
  canvas.width = width * window.devicePixelRatio;
  canvas.height = height * window.devicePixelRatio;
  ctx.scale(window.devicePixelRatio, window.devicePixelRatio);
}}
resize();
window.addEventListener("resize", resize);

// Position nodes initially in circles
const nodeMap = new Map();
nodes.forEach((n, idx) => {{
  const angle = (idx / nodes.length) * 2 * Math.PI;
  const radius = n.type === "source" ? 120 : 220 + (idx % 3) * 35;
  n.x = width / 2 + Math.cos(angle) * radius + (Math.random() - 0.5) * 30;
  n.y = height / 2 + Math.sin(angle) * radius + (Math.random() - 0.5) * 30;
  n.vx = 0;
  n.vy = 0;
  nodeMap.set(n.id, n);
}});

let panX = 0, panY = 0, zoom = 1.0;
let isPanning = false, startPanX = 0, startPanY = 0;
let draggedNode = null;
let hoveredNode = null;
let simRunning = true;

// Force Simulation Parameters
const REPULSION = 1400;
const SPRING_LENGTH = 120;
const SPRING_K = 0.04;
const DAMPING = 0.84;
const CENTER_PULL = 0.015;

function stepSimulation() {{
  if (!simRunning) return;

  // 1. Repulsion between all nodes
  for (let i = 0; i < nodes.length; i++) {{
    for (let j = i + 1; j < nodes.length; j++) {{
      const n1 = nodes[i];
      const n2 = nodes[j];
      const dx = n2.x - n1.x;
      const dy = n2.y - n1.y;
      const distSq = dx * dx + dy * dy + 100;
      const dist = Math.sqrt(distSq);
      const force = REPULSION / distSq;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      n1.vx -= fx;
      n1.vy -= fy;
      n2.vx += fx;
      n2.vy += fy;
    }}
  }}

  // 2. Spring attraction along edges
  edges.forEach(e => {{
    const source = nodeMap.get(e.source);
    const target = nodeMap.get(e.target);
    if (!source || !target) return;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const force = (dist - SPRING_LENGTH) * SPRING_K;
    const fx = (dx / dist) * force;
    const fy = (dy / dist) * force;
    source.vx += fx;
    source.vy += fy;
    target.vx -= fx;
    target.vy -= fy;
  }});

  // 3. Center gravity & update position
  const cx = width / 2;
  const cy = height / 2;
  nodes.forEach(n => {{
    if (n === draggedNode) return;
    n.vx += (cx - n.x) * CENTER_PULL;
    n.vy += (cy - n.y) * CENTER_PULL;
    n.vx *= DAMPING;
    n.vy *= DAMPING;
    n.x += n.vx;
    n.y += n.vy;
  }});
}}

function render() {{
  ctx.clearRect(0, 0, width, height);

  ctx.save();
  ctx.translate(panX, panY);
  ctx.scale(zoom, zoom);

  // Draw Edges
  edges.forEach(e => {{
    const s = nodeMap.get(e.source);
    const t = nodeMap.get(e.target);
    if (!s || !t) return;

    ctx.beginPath();
    ctx.moveTo(s.x, s.y);
    ctx.lineTo(t.x, t.y);
    ctx.strokeStyle = (hoveredNode && (hoveredNode.id === s.id || hoveredNode.id === t.id))
      ? "#38BDF8"
      : "rgba(148, 163, 184, 0.25)";
    ctx.lineWidth = (hoveredNode && (hoveredNode.id === s.id || hoveredNode.id === t.id)) ? 2.5 : 1.2;
    ctx.stroke();
  }});

  // Draw Nodes
  nodes.forEach(n => {{
    const isHovered = hoveredNode === n;
    ctx.beginPath();
    ctx.arc(n.x, n.y, n.size + (isHovered ? 4 : 0), 0, Math.PI * 2);
    ctx.fillStyle = n.color;
    ctx.shadowColor = n.color;
    ctx.shadowBlur = isHovered ? 16 : (n.type === "source" ? 8 : 4);
    ctx.fill();
    ctx.shadowBlur = 0;

    // Node border
    ctx.lineWidth = isHovered ? 3 : 1.5;
    ctx.strokeStyle = isHovered ? "#FFFFFF" : "rgba(255, 255, 255, 0.6)";
    ctx.stroke();

    // Node text label
    ctx.fillStyle = "#F8FAFC";
    ctx.font = n.type === "source" ? "bold 11px sans-serif" : "10px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(n.label, n.x, n.y + n.size + 13);
  }});

  ctx.restore();
}}

function loop() {{
  stepSimulation();
  render();
  requestAnimationFrame(loop);
}}
loop();

// Mouse Event Handlers
function getMousePos(evt) {{
  const rect = canvas.getBoundingClientRect();
  const screenX = evt.clientX - rect.left;
  const screenY = evt.clientY - rect.top;
  const worldX = (screenX - panX) / zoom;
  const worldY = (screenY - panY) / zoom;
  return {{ screenX, screenY, worldX, worldY }};
}}

function findNodeAt(worldX, worldY) {{
  for (let i = nodes.length - 1; i >= 0; i--) {{
    const n = nodes[i];
    const dx = n.x - worldX;
    const dy = n.y - worldY;
    if (Math.sqrt(dx * dx + dy * dy) <= n.size + 5) {{
      return n;
    }}
  }}
  return null;
}}

canvas.addEventListener("mousedown", evt => {{
  const pos = getMousePos(evt);
  const node = findNodeAt(pos.worldX, pos.worldY);
  if (node) {{
    draggedNode = node;
  }} else {{
    isPanning = true;
    startPanX = evt.clientX - panX;
    startPanY = evt.clientY - panY;
  }}
}});

window.addEventListener("mousemove", evt => {{
  const pos = getMousePos(evt);
  if (draggedNode) {{
    draggedNode.x = pos.worldX;
    draggedNode.y = pos.worldY;
    draggedNode.vx = 0;
    draggedNode.vy = 0;
  }} else if (isPanning) {{
    panX = evt.clientX - startPanX;
    panY = evt.clientY - startPanY;
  }} else {{
    const node = findNodeAt(pos.worldX, pos.worldY);
    hoveredNode = node;
    if (node) {{
      tooltip.style.display = "block";
      tooltip.style.left = (pos.screenX + 15) + "px";
      tooltip.style.top = (pos.screenY + 15) + "px";
      if (node.type === "onion") {{
        tooltip.innerHTML = `
          <strong style="color:${{node.color}};">${{node.label}}</strong><br/>
          • Threat Score: <b>${{node.score}}/100</b> (${{node.band.toUpperCase()}})<br/>
          • Status: <b>${{node.status}}</b><br/>
          • Review: <b>${{node.review_status}}</b><br/>
          • Sources: ${{node.sources}}<br/>
          • Documents: ${{node.doc_count}}
        `;
      }} else {{
        tooltip.innerHTML = `
          <strong style="color:${{node.color}};">${{node.label}}</strong><br/>
          Clearnet Collector Pillar<br/>
          Click/drag to inspect connected hidden service leads.
        `;
      }}
    }} else {{
      tooltip.style.display = "none";
    }}
  }}
}});

window.addEventListener("mouseup", () => {{
  draggedNode = null;
  isPanning = false;
}});

canvas.addEventListener("wheel", evt => {{
  evt.preventDefault();
  const zoomFactor = evt.deltaY < 0 ? 1.1 : 0.9;
  const newZoom = Math.max(0.3, Math.min(3.0, zoom * zoomFactor));
  const pos = getMousePos(evt);
  panX = pos.screenX - (pos.screenX - panX) * (newZoom / zoom);
  panY = pos.screenY - (pos.screenY - panY) * (newZoom / zoom);
  zoom = newZoom;
}}, {{ passive: false }});

// Control Buttons
document.getElementById("btn-toggle-sim").addEventListener("click", () => {{
  simRunning = !simRunning;
  document.getElementById("btn-toggle-sim").innerText = simRunning ? "⏸ Pause" : "▶ Resume";
}});

document.getElementById("btn-reset-view").addEventListener("click", () => {{
  panX = 0;
  panY = 0;
  zoom = 1.0;
}});
</script>
</body>
</html>
"""
