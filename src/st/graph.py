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
    origin: str | None = None,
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

    if origin in ("demo", "live"):
        query += " AND origin = ?"
        params.append(origin)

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
    background-color: #0B1120;
    background-image: radial-gradient(rgba(148, 163, 184, 0.16) 1px, transparent 1px);
    background-size: 24px 24px;
    border-radius: 10px;
    overflow: hidden;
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
    <div class="legend-item"><span class="legend-dot" style="background:#38BDF8;"></span>Clearnet Collector Hub (Hexagon)</div>
    <div style="margin-top: 6px; font-size: 10px; color: #94A3B8;">Hover to spotlight • Drag nodes • Scroll to zoom</div>
  </div>
  <div class="controls-overlay">
    <button class="ctrl-btn" id="btn-toggle-labels">🏷️ Labels: Smart</button>
    <button class="ctrl-btn" id="btn-toggle-sim">⏸ Pause</button>
    <button class="ctrl-btn" id="btn-reset-view">⟲ Fit View</button>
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

let width = 800, height = 600;
function resize() {{
  width = container.clientWidth || 800;
  height = container.clientHeight || 600;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}}
resize();
window.addEventListener("resize", resize);

// Build adjacency lookup for hover spotlight & barycenter placement
const nodeMap = new Map();
const adjMap = new Map();
nodes.forEach(n => {{
  nodeMap.set(n.id, n);
  adjMap.set(n.id, new Set());
}});
edges.forEach(e => {{
  if (adjMap.has(e.source)) adjMap.get(e.source).add(e.target);
  if (adjMap.has(e.target)) adjMap.get(e.target).add(e.source);
}});

// Identify top 5 onion nodes by score for Smart Label visibility
const topOnionIds = new Set(
  nodes
    .filter(n => n.type === "onion")
    .sort((a, b) => (b.score || 0) - (a.score || 0))
    .slice(0, 5)
    .map(n => n.id)
);

// Place source hubs cleanly on a wide ring, then cluster onions around their connected hubs
const sourceNodes = nodes.filter(n => n.type === "source");
const onionNodes = nodes.filter(n => n.type === "onion");

sourceNodes.forEach((n, idx) => {{
  const angle = (idx / Math.max(1, sourceNodes.length)) * 2 * Math.PI - Math.PI / 2;
  const radius = Math.min(width, height) * 0.36;
  n.x = width / 2 + Math.cos(angle) * radius;
  n.y = height / 2 + Math.sin(angle) * radius;
  n.vx = 0;
  n.vy = 0;
}});

onionNodes.forEach((n, idx) => {{
  const neighbors = Array.from(adjMap.get(n.id) || []).map(id => nodeMap.get(id)).filter(Boolean);
  let bx = width / 2, by = height / 2;
  if (neighbors.length > 0) {{
    bx = neighbors.reduce((acc, s) => acc + s.x, 0) / neighbors.length;
    by = neighbors.reduce((acc, s) => acc + s.y, 0) / neighbors.length;
  }}
  const angle = (idx / Math.max(1, onionNodes.length)) * 2 * Math.PI;
  // Multi-source nodes sit closer to center; single-source nodes fan cleanly outward
  const spread = neighbors.length > 1 ? 75 + (idx % 3) * 35 : 130 + (idx % 4) * 35;
  const dirX = bx - width / 2;
  const dirY = by - height / 2;
  const dirLen = Math.sqrt(dirX * dirX + dirY * dirY) || 1;
  const outwardX = neighbors.length === 1 ? (dirX / dirLen) * 90 : 0;
  const outwardY = neighbors.length === 1 ? (dirY / dirLen) * 90 : 0;
  n.x = bx + outwardX + Math.cos(angle) * spread;
  n.y = by + outwardY + Math.sin(angle) * spread;
  n.vx = 0;
  n.vy = 0;
}});

let panX = 0, panY = 0, zoom = 1.0;
let isPanning = false, startPanX = 0, startPanY = 0;
let draggedNode = null;
let hoveredNode = null;
let simRunning = true;
let showAllLabels = false;

// Anti-Clutter Force Simulation Parameters
const REPULSION = 4800;
const SOURCE_REPULSION = 34000;
const SPRING_LENGTH = 195;
const SPRING_K = 0.03;
const DAMPING = 0.80;
const CENTER_PULL = 0.002;

function stepSimulation() {{
  // 1. Repulsion & minimum collision spacing between all nodes
  for (let i = 0; i < nodes.length; i++) {{
    for (let j = i + 1; j < nodes.length; j++) {{
      const n1 = nodes[i];
      const n2 = nodes[j];
      const dx = n2.x - n1.x;
      const dy = n2.y - n1.y;
      const distSq = dx * dx + dy * dy + 80;
      const dist = Math.sqrt(distSq);

      const bothSources = (n1.type === "source" && n2.type === "source");
      const rep = bothSources ? SOURCE_REPULSION : REPULSION;
      let force = rep / distSq;

      // Hard collision push to stop overlapping nodes/labels
      const minDist = bothSources ? (n1.size + n2.size + 130) : (n1.size + n2.size + 48);
      if (dist < minDist) {{
        force += (minDist - dist) * 0.16;
      }}

      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      if (n1 !== draggedNode) {{ n1.vx -= fx; n1.vy -= fy; }}
      if (n2 !== draggedNode) {{ n2.vx += fx; n2.vy += fy; }}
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
    if (source !== draggedNode) {{ source.vx += fx; source.vy += fy; }}
    if (target !== draggedNode) {{ target.vx -= fx; target.vy -= fy; }}
  }});

  // 3. Gentle center pull & velocity damping
  const cx = width / 2;
  const cy = height / 2;
  nodes.forEach(n => {{
    if (n === draggedNode) return;
    n.vx += (cx - n.x) * CENTER_PULL;
    n.vy += (cy - n.y) * CENTER_PULL;
    n.vx *= DAMPING;
    n.vy *= DAMPING;
    // Clamp max velocity per tick to prevent jitter
    n.vx = Math.max(-14, Math.min(14, n.vx));
    n.vy = Math.max(-14, Math.min(14, n.vy));
    n.x += n.vx;
    n.y += n.vy;
  }});
}}

function autoFit() {{
  if (nodes.length === 0) return;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  nodes.forEach(n => {{
    minX = Math.min(minX, n.x - n.size - 40);
    maxX = Math.max(maxX, n.x + n.size + 40);
    minY = Math.min(minY, n.y - n.size - 25);
    maxY = Math.max(maxY, n.y + n.size + 35);
  }});
  const graphW = Math.max(200, maxX - minX);
  const graphH = Math.max(200, maxY - minY);
  // Leave comfortable padding around legend (left) & controls (top-right)
  const availW = Math.max(200, width - 160);
  const availH = Math.max(200, height - 70);
  zoom = Math.max(0.45, Math.min(1.15, Math.min(availW / graphW, availH / graphH)));
  const centerX = (minX + maxX) / 2;
  const centerY = (minY + maxY) / 2;
  panX = (width / 2 + 55) - centerX * zoom;
  panY = (height / 2 + 10) - centerY * zoom;
}}

// Pre-settle physics layout silently so graph opens clean & uncluttered
for (let step = 0; step < 90; step++) {{
  stepSimulation();
}}
autoFit();

function drawHexagon(x, y, r) {{
  ctx.beginPath();
  for (let i = 0; i < 6; i++) {{
    const a = (Math.PI / 3) * i - Math.PI / 6;
    const px = x + r * Math.cos(a);
    const py = y + r * Math.sin(a);
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }}
  ctx.closePath();
}}

function drawLabelPill(text, x, y, bold, highlight) {{
  ctx.font = bold ? "bold 11px -apple-system, sans-serif" : "600 10px -apple-system, sans-serif";
  const metrics = ctx.measureText(text);
  const padX = 6, padY = 3;
  const w = metrics.width + padX * 2;
  const h = 15;
  ctx.fillStyle = highlight ? "rgba(15, 23, 42, 0.94)" : "rgba(15, 23, 42, 0.78)";
  ctx.beginPath();
  ctx.roundRect(x - w / 2, y - h / 2, w, h, 4);
  ctx.fill();
  ctx.strokeStyle = highlight ? "rgba(56, 189, 248, 0.7)" : "rgba(148, 163, 184, 0.25)";
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.fillStyle = "#F8FAFC";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, x, y + 0.5);
}}

function render() {{
  ctx.clearRect(0, 0, width, height);

  ctx.save();
  ctx.translate(panX, panY);
  ctx.scale(zoom, zoom);

  const hoverNeighbors = hoveredNode ? adjMap.get(hoveredNode.id) : null;

  // 1. Draw subtle quadratic curved Edges
  edges.forEach((e, idx) => {{
    const s = nodeMap.get(e.source);
    const t = nodeMap.get(e.target);
    if (!s || !t) return;

    const isHighlighted = hoveredNode && (hoveredNode.id === s.id || hoveredNode.id === t.id);
    const dimmed = hoveredNode && !isHighlighted;

    const mx = (s.x + t.x) / 2;
    const my = (s.y + t.y) / 2;
    const dx = t.x - s.x;
    const dy = t.y - s.y;
    const curveSign = (idx % 2 === 0 ? 1 : -1);
    const cx = mx - dy * 0.08 * curveSign;
    const cy = my + dx * 0.08 * curveSign;

    ctx.beginPath();
    ctx.moveTo(s.x, s.y);
    ctx.quadraticCurveTo(cx, cy, t.x, t.y);
    if (isHighlighted) {{
      ctx.strokeStyle = e.color || "#38BDF8";
      ctx.globalAlpha = 0.92;
      ctx.lineWidth = 2.4;
    }} else if (dimmed) {{
      ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
      ctx.globalAlpha = 0.4;
      ctx.lineWidth = 0.8;
    }} else {{
      ctx.strokeStyle = e.color || "rgba(148, 163, 184, 0.35)";
      ctx.globalAlpha = 0.28;
      ctx.lineWidth = 1.15;
    }}
    ctx.stroke();
    ctx.globalAlpha = 1.0;
  }});

  // 2. Draw Nodes (draw dimmed/regular onions first, then sources & hovered on top)
  const orderedNodes = [...nodes].sort((a, b) => {{
    if (a === hoveredNode) return 1;
    if (b === hoveredNode) return -1;
    if (a.type === "source" && b.type !== "source") return 1;
    if (a.type !== "source" && b.type === "source") return -1;
    return 0;
  }});

  orderedNodes.forEach(n => {{
    const isHovered = hoveredNode === n;
    const isNeighbor = hoverNeighbors && hoverNeighbors.has(n.id);
    const dimmed = hoveredNode && !isHovered && !isNeighbor;

    ctx.globalAlpha = dimmed ? 0.18 : 1.0;

    const r = n.size + (isHovered ? 4 : 0);
    if (n.type === "source") {{
      drawHexagon(n.x, n.y, r + 2);
    }} else {{
      ctx.beginPath();
      ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
    }}

    ctx.fillStyle = n.color;
    ctx.shadowColor = n.color;
    ctx.shadowBlur = isHovered ? 18 : (n.type === "source" ? 10 : 4);
    ctx.fill();
    ctx.shadowBlur = 0;

    ctx.lineWidth = isHovered ? 3 : (n.type === "source" ? 2.2 : 1.4);
    ctx.strokeStyle = isHovered ? "#FFFFFF" : "rgba(255, 255, 255, 0.75)";
    ctx.stroke();

    ctx.globalAlpha = 1.0;
  }});

  // 3. Draw Label Pills in a separate top pass so nodes never obscure labels
  orderedNodes.forEach(n => {{
    const isHovered = hoveredNode === n;
    const isNeighbor = hoverNeighbors && hoverNeighbors.has(n.id);
    const dimmed = hoveredNode && !isHovered && !isNeighbor;
    const r = n.size + (isHovered ? 4 : 0);
    const shouldShowLabel = (
      showAllLabels ||
      n.type === "source" ||
      isHovered ||
      isNeighbor ||
      (!hoveredNode && topOnionIds.has(n.id)) ||
      zoom >= 1.35
    );
    if (shouldShowLabel && !dimmed) {{
      drawLabelPill(n.label, n.x, n.y + r + 14, n.type === "source", isHovered || isNeighbor);
    }}
  }});

  ctx.restore();
}}

function loop() {{
  if (simRunning) stepSimulation();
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
    if (Math.sqrt(dx * dx + dy * dy) <= n.size + 7) {{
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
      tooltip.style.left = Math.min(width - 290, pos.screenX + 15) + "px";
      tooltip.style.top = Math.min(height - 130, pos.screenY + 15) + "px";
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
        const connectedCount = (adjMap.get(node.id) || new Set()).size;
        tooltip.innerHTML = `
          <strong style="color:${{node.color}};">${{node.label}}</strong><br/>
          Clearnet Collector Pillar (${{connectedCount}} linked leads)<br/>
          Hover or drag to inspect connected hidden services.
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
document.getElementById("btn-toggle-labels").addEventListener("click", () => {{
  showAllLabels = !showAllLabels;
  document.getElementById("btn-toggle-labels").innerText = showAllLabels ? "🏷️ Labels: All" : "🏷️ Labels: Smart";
}});

document.getElementById("btn-toggle-sim").addEventListener("click", () => {{
  simRunning = !simRunning;
  document.getElementById("btn-toggle-sim").innerText = simRunning ? "⏸ Pause" : "▶ Resume";
}});

document.getElementById("btn-reset-view").addEventListener("click", () => {{
  autoFit();
}});
</script>
</body>
</html>
"""
