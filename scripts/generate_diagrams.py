"""Generate LangGraph workflow diagrams from the actual compiled graph.

Outputs:
  - docs/agent-flow.mmd  (exact Mermaid exported from drawable.draw_mermaid())
  - docs/agent-flow.png  (via drawable.draw_mermaid_png() when available)
  - docs/agent-flow.svg  (clean pure-Python SVG fallback parsed from real nodes/edges)
"""

from __future__ import annotations

import html
import sys
from collections import deque
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
DOCS_DIR = PROJECT_ROOT / "docs"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_drawable_graph() -> Any:
    """Import the real compiled LangGraph graph and return its drawable Graph."""
    from app.graph.workflow import get_workflow_graph

    graph_obj = get_workflow_graph()
    if hasattr(graph_obj, "get_graph"):
        return graph_obj.get_graph()
    return graph_obj


def _node_palette(node_id: str) -> tuple[str, str, str]:
    """Return (fill, stroke, text_color) for each LangGraph node type."""
    lower = node_id.lower()
    if lower in ("__start__", "start", "__end__", "end"):
        return "#0f172a", "#0f172a", "#ffffff"
    if "interrupt" in lower or "human_review" in lower:
        return "#fef3c7", "#d97706", "#78350f"
    if "safety" in lower:
        return "#fee2e2", "#dc2626", "#7f1d1d"
    if "rag" in lower:
        return "#ede9fe", "#7c3aed", "#4c1d95"
    if "persist" in lower or "schedule" in lower:
        return "#dcfce7", "#16a34a", "#14532d"
    return "#e0f2fe", "#0284c7", "#0c4a6e"


def _render_svg_from_graph(drawable: Any, output_path: Path) -> None:
    """Render a deterministic layered SVG directly from real drawable.nodes and edges."""
    raw_nodes = list(drawable.nodes.keys()) if isinstance(drawable.nodes, dict) else [str(n) for n in drawable.nodes]
    raw_edges = list(drawable.edges)

    adjacency: dict[str, list[str]] = {n: [] for n in raw_nodes}
    for edge in raw_edges:
        src = str(edge.source)
        dst = str(edge.target)
        if src in adjacency:
            adjacency[src].append(dst)

    # BFS layer assignment starting from __start__ (or first node)
    start_node = "__start__" if "__start__" in raw_nodes else (raw_nodes[0] if raw_nodes else "")
    layers: dict[str, int] = {}
    if start_node:
        layers[start_node] = 0
        queue: deque[str] = deque([start_node])
        while queue:
            current = queue.popleft()
            for nxt in adjacency.get(current, []):
                if nxt not in layers:
                    layers[nxt] = layers[current] + 1
                    queue.append(nxt)

    max_layer = max(layers.values(), default=0)
    for node_id in raw_nodes:
        if node_id not in layers:
            max_layer += 1
            layers[node_id] = max_layer
        elif node_id == "__end__":
            layers[node_id] = max(layers.values()) + 1 if layers[node_id] == 0 else layers[node_id]

    # Group nodes by layer
    layer_groups: dict[int, list[str]] = {}
    for node_id in raw_nodes:
        layer_groups.setdefault(layers[node_id], []).append(node_id)

    sorted_layer_indices = sorted(layer_groups.keys())
    box_w = 210
    box_h = 46
    h_gap = 42
    v_gap = 78
    margin_x = 60
    margin_y = 70

    max_cols = max((len(v) for v in layer_groups.values()), default=1)
    canvas_w = max(920, margin_x * 2 + max_cols * box_w + max(0, max_cols - 1) * h_gap)
    canvas_h = margin_y * 2 + len(sorted_layer_indices) * box_h + max(0, len(sorted_layer_indices) - 1) * v_gap + 40

    positions: dict[str, tuple[float, float]] = {}
    for row_idx, layer_idx in enumerate(sorted_layer_indices):
        group = layer_groups[layer_idx]
        total_row_w = len(group) * box_w + max(0, len(group) - 1) * h_gap
        start_x = (canvas_w - total_row_w) / 2.0
        y = margin_y + row_idx * (box_h + v_gap)
        for col_idx, node_id in enumerate(group):
            x = start_x + col_idx * (box_w + h_gap)
            positions[node_id] = (x, y)

    svg_parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas_w}" height="{canvas_h}" '
        f'viewBox="0 0 {canvas_w} {canvas_h}" font-family="Segoe UI, Arial, sans-serif">',
        "<defs>",
        '  <marker id="arrow" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">',
        '    <polygon points="0 0, 10 3.5, 0 7" fill="#475569" />',
        "  </marker>",
        '  <marker id="arrow-cond" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">',
        '    <polygon points="0 0, 10 3.5, 0 7" fill="#0284c7" />',
        "  </marker>",
        "</defs>",
        f'<rect width="{canvas_w}" height="{canvas_h}" fill="#f8fafc" />',
        f'<text x="{canvas_w / 2}" y="34" text-anchor="middle" font-size="18" font-weight="700" fill="#0f172a">'
        "Shramii VoiceOps — Compiled LangGraph Agent Flow</text>",
        f'<text x="{canvas_w / 2}" y="54" text-anchor="middle" font-size="11" fill="#64748b">'
        f"Exported directly from get_workflow_graph() ({len(raw_nodes)} nodes, {len(raw_edges)} edges)</text>",
    ]

    # Draw edges beneath nodes
    for edge in raw_edges:
        src = str(edge.source)
        dst = str(edge.target)
        if src not in positions or dst not in positions:
            continue
        sx, sy = positions[src]
        dx, dy = positions[dst]
        conditional = bool(getattr(edge, "conditional", False))
        label = getattr(edge, "data", None)

        x1 = sx + box_w / 2.0
        y1 = sy + box_h
        x2 = dx + box_w / 2.0
        y2 = dy
        if dy <= sy:
            # Back-edge or same-layer edge: curve smoothly along the side
            x1 = sx + box_w
            y1 = sy + box_h / 2.0
            x2 = dx + box_w
            y2 = dy + box_h / 2.0
            cx = max(x1, x2) + 48
            cy1, cy2 = y1, y2
        else:
            cx = None
            cy1 = y1 + (y2 - y1) * 0.45
            cy2 = y2 - (y2 - y1) * 0.45

        stroke = "#0284c7" if conditional else "#475569"
        dash = ' stroke-dasharray="6,4"' if conditional else ""
        marker = "url(#arrow-cond)" if conditional else "url(#arrow)"

        if cx is not None:
            path_d = f"M {x1:.1f} {y1:.1f} C {cx:.1f} {cy1:.1f}, {cx:.1f} {cy2:.1f}, {x2:.1f} {y2:.1f}"
            lx, ly = cx - 4, (y1 + y2) / 2.0
        else:
            path_d = f"M {x1:.1f} {y1:.1f} C {x1:.1f} {cy1:.1f}, {x2:.1f} {cy2:.1f}, {x2:.1f} {y2:.1f}"
            lx, ly = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 4

        svg_parts.append(
            f'<path d="{path_d}" fill="none" stroke="{stroke}" stroke-width="1.6"{dash} marker-end="{marker}" />'
        )
        if label:
            escaped_label = html.escape(str(label))
            svg_parts.append(
                f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="9.5" fill="#334155">'
                f"{escaped_label}</text>"
            )

    # Draw nodes
    for node_id in raw_nodes:
        x, y = positions[node_id]
        fill, stroke, text_color = _node_palette(node_id)
        rx = 23 if node_id in ("__start__", "__end__") else 10
        display = html.escape(node_id.replace("__start__", "START").replace("__end__", "END"))
        svg_parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{box_w}" height="{box_h}" rx="{rx}" ry="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="2" />'
        )
        svg_parts.append(
            f'<text x="{x + box_w / 2.0:.1f}" y="{y + box_h / 2.0 + 4.5:.1f}" '
            f'text-anchor="middle" font-size="12" font-weight="600" fill="{text_color}">{display}</text>'
        )

    svg_parts.append("</svg>")
    output_path.write_text("\n".join(svg_parts), encoding="utf-8")


def main() -> int:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    mmd_path = DOCS_DIR / "agent-flow.mmd"
    png_path = DOCS_DIR / "agent-flow.png"
    svg_path = DOCS_DIR / "agent-flow.svg"

    try:
        drawable = _load_drawable_graph()
    except Exception as exc:
        print(f"[ERROR] Failed to import compiled LangGraph workflow: {type(exc).__name__}: {exc}")
        return 1

    mermaid_text = drawable.draw_mermaid()
    mmd_path.write_text(mermaid_text, encoding="utf-8")
    node_count = len(drawable.nodes)
    edge_count = len(drawable.edges)
    print(f"[OK] Wrote Mermaid definition: {mmd_path} ({node_count} nodes, {edge_count} edges)")

    png_written = False
    try:
        png_bytes = drawable.draw_mermaid_png()
        if png_bytes:
            png_path.write_bytes(png_bytes)
            png_written = True
            print(f"[OK] Wrote rendered PNG: {png_path} ({len(png_bytes)} bytes)")
    except Exception as exc:
        print(f"[INFO] draw_mermaid_png() unavailable ({type(exc).__name__}: {exc}); using SVG fallback.")

    if not png_written:
        _render_svg_from_graph(drawable, svg_path)
        print(f"[OK] Wrote fallback SVG from real graph: {svg_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
