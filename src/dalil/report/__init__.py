"""HTML report layer.

This layer assembles the execution history, the flowchart graph, the
complexity estimate and ready-to-paste LaTeX algorithm sources into the
Jinja2 template bundled in the ``templates/`` directory, then writes a
self-contained HTML document to disk. Styling is inlined in ``<style>``,
the flowchart is drawn as inline SVG (no Graphviz binary or network
resource needed), and every user value is HTML-escaped.

Attributes:
    default_template_dir: Directory holding the bundled templates.
    generate_report: Render a standalone HTML report from Dalil models.
"""

from __future__ import annotations

import html
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from textwrap import wrap

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError
from markupsafe import Markup

from dalil.complexity import ComplexityResult
from dalil.exceptions import ReportError
from dalil.flowchart import FlowGraph, to_dot
from dalil.tracer import ExecutionHistory

__all__ = ["generate_report", "default_template_dir"]

default_template_dir = Path(__file__).parent / "templates"
"""Directory holding the bundled templates."""

_TEMPLATE_NAME = "report.html.j2"
_MAX_REPR_CHARS = 300
_NODE_W = 190.0
_NODE_H = 46.0
_DECISION_W = 224.0
_DECISION_H = 58.0
_COL_GAP = 84.0
_ROW_GAP = 104.0
_TOP_BAND = 80.0
_TRACK_STEP = 16.0
_TRACK_CLEAR = 20.0
_CHANNEL_GAP = 26.0
_CHANNEL_BASE = 96.0
_CORNER_R = 7.0
_PAD_X = 36.0
_PAD_TOP = 20.0
_PAD_BOTTOM = 24.0
_MIN_SVG_W = 680.0

# (style key, display title, preamble required by the algorithm body)
_LATEX_STYLES: tuple[tuple[str, str, str], ...] = (
    ("algorithm2e", "algorithm2e", r"\usepackage[ruled,vlined]{algorithm2e}"),
    (
        "algorithmicx",
        "algorithmicx",
        "\\usepackage{algorithm}\n\\usepackage{algpseudocode}",
    ),
)


@dataclass(frozen=True)
class _PlannedEdge:
    """One routed edge with polyline waypoints and label placement.

    Attributes:
        points: Simplified polyline vertices from source to arrow tip.
        label: Truncated display label (may be empty).
        label_x: Label baseline x coordinate.
        label_y: Label baseline y coordinate.
    """

    points: tuple[tuple[float, float], ...]
    label: str
    label_x: float
    label_y: float


@dataclass(frozen=True)
class _PlannedGraph:
    """Pure-Python flowchart layout and routing plan.

    Attributes:
        pos: Mapping of node index to ``(cx, cy)`` center coordinates.
        kinds: Mapping of node index to node kind.
        labels: Mapping of node index to raw node label.
        count: Number of deduplicated nodes.
        planned_edges: Routed edges in input edge order.
        width: SVG viewBox width.
        height: SVG viewBox height.
    """

    pos: dict[int, tuple[float, float]]
    kinds: dict[int, str]
    labels: dict[int, object]
    count: int
    planned_edges: tuple[_PlannedEdge, ...]
    width: float
    height: float


def _clean_text(text: str) -> str:
    """Replace newlines and control characters with plain spaces.

    Args:
        text: Raw text coming from a user value or label.

    Returns:
        Single-line text free of ASCII control characters.
    """
    return "".join(" " if ord(char) < 32 or ord(char) == 127 else char for char in text)


def _safe_str(value: object) -> str:
    """Convert ``value`` to single-line text without raising.

    Args:
        value: Arbitrary object (potentially with a broken ``__str__``).

    Returns:
        Safe string representation for display or escaping.
    """
    try:
        text = str(value)
    except Exception:
        text = f"<unprintable {type(value).__name__}>"
    return _clean_text(text)


def _safe_repr(value: object, max_chars: int = _MAX_REPR_CHARS) -> str:
    """Return a bounded, single-line ``repr`` of ``value``.

    Args:
        value: Local variable value recorded by the tracer.
        max_chars: Maximum number of characters kept in the output.

    Returns:
        Truncated representation; never raises even if ``__repr__`` fails.
    """
    try:
        text = repr(value)
    except Exception:
        text = f"<unrepresentable {type(value).__name__}>"
    text = _clean_text(text)
    if len(text) > max_chars:
        text = text[: max_chars - 3] + "..."
    return text


def _format_locals(snapshot: dict[str, object]) -> list[tuple[str, str]]:
    """Format a locals snapshot as sorted ``(name, repr)`` string pairs.

    Args:
        snapshot: Local variables mapping from a ``LineEvent``.

    Returns:
        Pairs sorted by variable name, ready for HTML escaping.
    """
    pairs = list(snapshot.items())
    pairs.sort(key=lambda item: _safe_str(item[0]))
    return [(_safe_str(key), _safe_repr(val)) for key, val in pairs]


def _event_class(event_name: object) -> str:
    """Map an event name to a fixed CSS class name.

    Args:
        event_name: Raw ``LineEvent.event`` value.

    Returns:
        A CSS class token from a closed set (no user text injected).
    """
    name = _safe_str(event_name)
    slug = name if name in ("call", "line", "return", "exception") else "other"
    return f"event-{slug}"


def _duration_ms(history: ExecutionHistory) -> float | None:
    """Compute the elapsed milliseconds spanned by ``history``.

    Args:
        history: Recorded execution history.

    Returns:
        Non-negative duration in milliseconds, or ``None`` when fewer
        than two events exist or timestamps are unusable.
    """
    events = history.events
    if len(events) < 2:
        return None
    try:
        delta = (events[-1].timestamp - events[0].timestamp) * 1000.0
    except (TypeError, ValueError):
        return None
    if not math.isfinite(delta):
        return None
    return max(0.0, delta)


def _xml_escape(value: object) -> str:
    """Escape ``value`` for XML/SVG element content.

    Args:
        value: Text or label to place inside an SVG element.

    Returns:
        Escaped string safe inside ``<text>`` or ``<title>``.
    """
    return html.escape(_safe_str(value), quote=True)


def _wrap_label(label: object, max_chars: int = 26, max_lines: int = 2) -> list[str]:
    """Wrap a node label into at most ``max_lines`` short lines.

    Args:
        label: Raw node label.
        max_chars: Maximum characters per line.
        max_lines: Maximum number of lines drawn in a node.

    Returns:
        Non-empty list of label lines (possibly truncated with ``...``).
    """
    collapsed = " ".join(_safe_str(label).split())
    if not collapsed:
        return [""]
    lines = wrap(
        collapsed,
        width=max_chars,
        break_long_words=True,
        break_on_hyphens=False,
    )
    if len(lines) > max_lines:
        kept = lines[:max_lines]
        kept[-1] = kept[-1][: max(1, max_chars - 3)] + "..."
        return kept
    return lines


def _node_half_sizes(kind: object) -> tuple[float, float]:
    """Return half width and half height for a node kind.

    Args:
        kind: Flowchart node kind.

    Returns:
        ``(half_width, half_height)`` in SVG units.
    """
    if _safe_str(kind) == "decision":
        return _DECISION_W / 2.0, _DECISION_H / 2.0
    return _NODE_W / 2.0, _NODE_H / 2.0


def _arrow_polygon(tip_x: float, tip_y: float, dir_x: float, dir_y: float) -> str:
    """Build an arrowhead ``points`` string at ``(tip_x, tip_y)``.

    Args:
        tip_x: Arrow tip x coordinate.
        tip_y: Arrow tip y coordinate.
        dir_x: Direction vector x component (towards the tip).
        dir_y: Direction vector y component (towards the tip).

    Returns:
        Three ``x,y`` pairs for an SVG ``<polygon>``.
    """
    length = math.hypot(dir_x, dir_y)
    if length == 0.0:
        dir_x, dir_y, length = 1.0, 0.0, 1.0
    ux, uy = dir_x / length, dir_y / length
    px, py = -uy, ux
    size = 10.0
    base_x = tip_x - ux * size
    base_y = tip_y - uy * size
    x2 = base_x + px * 4.5
    y2 = base_y + py * 4.5
    x3 = base_x - px * 4.5
    y3 = base_y - py * 4.5
    return f"{tip_x:.1f},{tip_y:.1f} {x2:.1f},{y2:.1f} {x3:.1f},{y3:.1f}"


def _back_edge_indices(count: int, edges: list[tuple[int, int, str]]) -> set[int]:
    """Find DFS back-edge indices (cycle-closing edges) in a directed graph.

    Uses an iterative depth-first search so deep graphs cannot hit Python's
    recursion limit, and never loops on cycles or self-loops.

    Args:
        count: Number of nodes (indexed ``0..count-1``).
        edges: Edges as ``(source, target, label)`` triples.

    Returns:
        Set of indices into ``edges`` corresponding to non-tree back edges.
    """
    adj: list[list[tuple[int, int]]] = [[] for _ in range(count)]
    incoming = [0] * count
    for k, (u, v, _label) in enumerate(edges):
        if u != v:
            adj[u].append((v, k))
            incoming[v] += 1

    back: set[int] = set()
    visited: set[int] = set()
    on_stack: set[int] = set()
    roots = [i for i in range(count) if incoming[i] == 0] + list(range(count))
    for root in roots:
        if root in visited:
            continue
        visited.add(root)
        on_stack.add(root)
        stack: list[tuple[int, int]] = [(root, 0)]
        while stack:
            node, cursor = stack[-1]
            if cursor >= len(adj[node]):
                stack.pop()
                on_stack.discard(node)
                continue
            stack[-1] = (node, cursor + 1)
            nxt, edge_idx = adj[node][cursor]
            if nxt in on_stack:
                back.add(edge_idx)
            elif nxt not in visited:
                visited.add(nxt)
                on_stack.add(nxt)
                stack.append((nxt, 0))
    return back


def _order_rows(
    rows: list[list[int]],
    edges: Sequence[tuple[int, int, str]],
    layer: Mapping[int, int],
    back: set[int],
) -> list[list[int]]:
    """Order nodes within layers to reduce crossings on adjacent layers.

    Applies deterministic barycenter passes (downward then upward) using
    only adjacent-layer forward edges; node identity order breaks ties.

    Args:
        rows: Nodes grouped per layer.
        edges: Edges as ``(source, target, label)`` triples.
        layer: Mapping of node index to its layer index.
        back: Indices of back edges excluded from ordering constraints.

    Returns:
        Reordered ``rows`` (same node membership per layer).
    """
    preds: dict[int, list[int]] = {i: [] for row in rows for i in row}
    succs: dict[int, list[int]] = {i: [] for row in rows for i in row}
    for k, (u, v, _label) in enumerate(edges):
        if u != v and k not in back and layer[v] == layer[u] + 1:
            preds[v].append(u)
            succs[u].append(v)

    ordered = [list(row) for row in rows]
    for pass_idx in range(3):
        indices = (
            range(1, len(ordered))
            if pass_idx % 2 == 0
            else range(len(ordered) - 2, -1, -1)
        )
        for r in indices:
            neighbor_map = preds if pass_idx % 2 == 0 else succs
            ref_row = ordered[r - 1] if pass_idx % 2 == 0 else ordered[r + 1]
            ref_pos = {n: c for c, n in enumerate(ref_row)}
            pos_in_row = {node: col for col, node in enumerate(ordered[r])}
            keys: dict[int, tuple[float, int]] = {}
            for node in ordered[r]:
                ns = neighbor_map[node]
                cols = [ref_pos[n] for n in ns if n in ref_pos]
                score = sum(cols) / len(cols) if cols else float(pos_in_row[node])
                keys[node] = (score, pos_in_row[node])
            ordered[r].sort(key=keys.__getitem__)
    return ordered


def _align_x(
    rows: Sequence[Sequence[int]],
    edges: Sequence[tuple[int, int, str]],
    layer: Mapping[int, int],
    back: set[int],
    kinds: Mapping[int, str],
) -> dict[int, float]:
    """Align node x coordinates so straight chains flow vertically.

    Starts from packed rows and relaxes positions toward neighbor barycenters
    while enforcing minimum horizontal separation between row peers, then
    snaps near-aligned single-chain neighbors to identical x coordinates.

    Args:
        rows: Nodes grouped per layer (already ordered).
        edges: Edges as ``(source, target, label)`` triples.
        layer: Mapping of node index to its layer index.
        back: Indices of back edges excluded from alignment constraints.
        kinds: Mapping of node index to node kind.

    Returns:
        Mapping of node index to relative center x coordinate.
    """
    half_w = {n: _node_half_sizes(kinds[n])[0] for row in rows for n in row}
    xs: dict[int, float] = {}
    for row in rows:
        cursor = 0.0
        for n in row:
            xs[n] = cursor + half_w[n]
            cursor += 2.0 * half_w[n] + _COL_GAP

    neighbors: dict[int, list[tuple[int, float]]] = {n: [] for row in rows for n in row}
    for k, (u, v, _label) in enumerate(edges):
        if u == v or k in back or layer[u] == layer[v]:
            continue
        weight = 1.0 if abs(layer[v] - layer[u]) == 1 else 0.4
        neighbors[u].append((v, weight))
        neighbors[v].append((u, weight))

    for pass_idx in range(10):
        row_order = (
            range(1, len(rows)) if pass_idx % 2 == 0 else range(len(rows) - 2, -1, -1)
        )
        for r in row_order:
            row = rows[r]
            blended: dict[int, float] = {}
            for n in row:
                ns = neighbors[n]
                total_w = sum(w for _m, w in ns)
                avg = (
                    sum(xs[m] * w for m, w in ns) / total_w if total_w > 0.0 else xs[n]
                )
                blended[n] = round(0.45 * xs[n] + 0.55 * avg, 4)
            placed = 0.0
            prev: int | None = None
            for n in row:
                if prev is not None:
                    min_sep = half_w[prev] + half_w[n] + _COL_GAP
                    blended[n] = max(blended[n], placed + min_sep)
                placed = blended[n]
                prev = n
            xs.update(blended)

    # Snap near-aligned neighbors to the exact same x so straight chains have
    # perfectly vertical connectors without creating node overlaps.
    for row in rows:
        for n in row:
            for m, _w in neighbors[n]:
                if abs(xs[n] - xs[m]) < 3.0 and xs[n] != xs[m]:
                    candidate = xs[m]
                    ok = True
                    for peer in row:
                        if peer != n and (
                            abs(candidate - xs[peer])
                            < half_w[n] + half_w[peer] + _COL_GAP - 0.5
                        ):
                            ok = False
                            break
                    if ok:
                        xs[n] = candidate
                        break
    return {n: round(x, 2) for n, x in xs.items()}


def _simplify_points(
    points: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Remove duplicate and collinear intermediate polyline vertices.

    Args:
        points: Raw waypoint sequence (may contain zero-length segments).

    Returns:
        Simplified list of vertices preserving non-degenerate corners.
    """
    deduped: list[tuple[float, float]] = []
    for p in points:
        q = (round(p[0], 2), round(p[1], 2))
        if (
            not deduped
            or math.hypot(q[0] - deduped[-1][0], q[1] - deduped[-1][1]) > 0.2
        ):
            deduped.append(q)
    simplified: list[tuple[float, float]] = []
    for i, p in enumerate(deduped):
        if 0 < i < len(deduped) - 1:
            ax, ay = deduped[i - 1]
            bx, by = p
            cx, cy = deduped[i + 1]
            cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
            dot = (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
            if abs(cross) < 1e-6 and dot >= 0.0:
                continue
        simplified.append(p)
    return simplified


def _rounded_path_d(points: Sequence[tuple[float, float]]) -> str:
    """Build an SVG path string with rounded orthogonal corners.

    Args:
        points: Simplified polyline vertices (at least two points).

    Returns:
        SVG path ``d`` attribute string using ``M``, ``L`` and ``Q``.
    """
    x0, y0 = points[0]
    parts = [f"M {x0:.1f} {y0:.1f}"]
    for i in range(1, len(points) - 1):
        px, py = points[i - 1]
        cx, cy = points[i]
        nx, ny = points[i + 1]
        l0 = math.hypot(px - cx, py - cy)
        l1 = math.hypot(nx - cx, ny - cy)
        r = min(_CORNER_R, l0 * 0.45, l1 * 0.45)
        if r < 0.5 or l0 == 0.0 or l1 == 0.0:
            parts.append(f"L {cx:.1f} {cy:.1f}")
            continue
        ax, ay = cx + (px - cx) / l0 * r, cy + (py - cy) / l0 * r
        bx, by = cx + (nx - cx) / l1 * r, cy + (ny - cy) / l1 * r
        parts.append(f"L {ax:.1f} {ay:.1f} Q {cx:.1f} {cy:.1f} {bx:.1f} {by:.1f}")
    ex, ey = points[-1]
    parts.append(f"L {ex:.1f} {ey:.1f}")
    return " ".join(parts)


def _port_offsets(count: int, half_w: float) -> list[float]:
    """Compute distinct horizontal port offsets for a node side.

    Args:
        count: Number of ports needed on that side.
        half_w: Half width of the node.

    Returns:
        List of ``count`` x offsets symmetric around 0.
    """
    if count <= 0:
        return []
    if count == 1:
        return [0.0]
    span = min(0.62 * half_w, (count - 1) * 17.0)
    step = (2.0 * span) / (count - 1)
    return [round((i - (count - 1) / 2.0) * step, 2) for i in range(count)]


def _port_point(
    kind: str, cx: float, cy: float, side: str, offset: float
) -> tuple[float, float]:
    """Return a point on the exact boundary of a node for a port.

    Args:
        kind: Node kind (``decision`` shapes lie on sloped edges).
        cx: Node center x.
        cy: Node center y.
        side: One of ``top``, ``bottom``, ``left``, ``right``.
        offset: Horizontal offset (``top``/``bottom``) or vertical offset
            (``left``/``right``) from the center along that side.

    Returns:
        ``(x, y)`` boundary point where straight outgoing/incoming segments
        along the corresponding normal direction never enter the node.
    """
    hw, hh = _node_half_sizes(kind)
    if kind == "decision":
        if side == "top":
            return (cx + offset, cy - hh * (1.0 - abs(offset) / hw))
        if side == "bottom":
            return (cx + offset, cy + hh * (1.0 - abs(offset) / hw))
        x_edge = hw * (1.0 - abs(offset) / hh)
        sign = -1.0 if side == "left" else 1.0
        return (cx + sign * x_edge, cy + offset)

    rx = hh if kind in ("entry", "exit") else 6.0
    if side == "top":
        return (cx + offset, cy - hh)
    if side == "bottom":
        return (cx + offset, cy + hh)
    # Left/right side of a rounded rectangle (or pill with rx = hh).
    ay = abs(offset)
    half_flat = hh - rx
    if ay <= half_flat:
        x_local = hw
    else:
        dy_circle = ay - half_flat
        x_local = (hw - rx) + math.sqrt(max(0.0, rx * rx - dy_circle * dy_circle))
    sign = -1.0 if side == "left" else 1.0
    return (cx + sign * x_local, cy + offset)


_SEG = tuple[tuple[float, float], tuple[float, float]]


def _segs_conflict(a: _SEG, b: _SEG) -> bool:
    """Return ``True`` if two orthogonal segments cross or overlap visibly.

    Parallel segments must stay at least ``3`` units apart when their spans
    overlap by more than ``1`` unit. Perpendicular segments conflict when they
    meet at least ``3`` units away from each segment's endpoints (which also
    protects rounded corners from grazing).

    Args:
        a: First segment ``((x1, y1), (x2, y2))``.
        b: Second segment ``((x1, y1), (x2, y2))``.

    Returns:
        ``True`` when the two segments conflict geometrically.
    """
    a_horiz = abs(a[0][1] - a[1][1]) < 1e-6
    b_horiz = abs(b[0][1] - b[1][1]) < 1e-6
    if a_horiz and b_horiz:
        if abs(a[0][1] - b[0][1]) >= 3.0:
            return False
        lo = max(min(a[0][0], a[1][0]), min(b[0][0], b[1][0]))
        hi = min(max(a[0][0], a[1][0]), max(b[0][0], b[1][0]))
        return hi - lo > 1.0
    if not a_horiz and not b_horiz:
        if abs(a[0][0] - b[0][0]) >= 3.0:
            return False
        lo = max(min(a[0][1], a[1][1]), min(b[0][1], b[1][1]))
        hi = min(max(a[0][1], a[1][1]), max(b[0][1], b[1][1]))
        return hi - lo > 1.0
    if a_horiz:
        hy = a[0][1]
        hx0, hx1 = min(a[0][0], a[1][0]), max(a[0][0], a[1][0])
        vx = b[0][0]
        vy0, vy1 = min(b[0][1], b[1][1]), max(b[0][1], b[1][1])
    else:
        hy = b[0][1]
        hx0, hx1 = min(b[0][0], b[1][0]), max(b[0][0], b[1][0])
        vx = a[0][0]
        vy0, vy1 = min(a[0][1], a[1][1]), max(a[0][1], a[1][1])
    return (hx0 + 3.0 < vx < hx1 - 3.0) and (vy0 + 3.0 < hy < vy1 - 3.0)


def _polyline_segs(pts: Sequence[tuple[float, float]]) -> list[_SEG]:
    """Convert a polyline vertex sequence into its list of segments.

    Args:
        pts: Polyline vertices.

    Returns:
        List of ``(start, end)`` segment tuples with nonzero length.
    """
    return [
        (p1, p2)
        for p1, p2 in zip(pts, pts[1:])
        if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-6
    ]


def _solve_gap_tracks(
    builders: Sequence[Callable[[float], list[tuple[float, float]]]],
    fixed_segs: Sequence[_SEG],
    band_lo: float,
    band_hi: float,
    prefers: Sequence[float],
) -> dict[int, float] | None:
    """Assign non-conflicting track ``y`` values to horizontal runs in one gap.

    Uses exact per-candidate segment geometry with minimum-remaining-values
    (MRV) backtracking. Candidate tracks only need to avoid ``fixed_segs`` and
    already chosen runs; tracks may be shared by runs whose segments do not
    conflict.

    Args:
        builders: Callables mapping a candidate ``yt`` to the simplified
            polyline vertices of one horizontal run inside the gap.
        fixed_segs: Pre-existing segments passing through this gap (side
            channel vertical trunks) that no run may cross or overlap.
        band_lo: Smallest allowed track ``y`` coordinate.
        band_hi: Largest allowed track ``y`` coordinate.
        prefers: Preferred ``y`` coordinate per builder (tie-break hint).

    Returns:
        Mapping of builder index to chosen ``yt``, or ``None`` if the band is
        too small to route every run without conflicts.
    """
    if band_hi < band_lo:
        return None
    n_items = len(builders)
    if n_items == 0:
        return {}
    slots = max(1, int((band_hi - band_lo) // _TRACK_STEP) + 1)
    candidates = [
        round(band_lo + i * _TRACK_STEP, 2)
        for i in range(slots)
        if band_lo + i * _TRACK_STEP <= band_hi + 1e-6
    ]
    if not candidates:
        return None

    options: list[list[float]] = []
    segs_by_opt: list[list[list[_SEG]]] = []
    for i in range(n_items):
        pref = prefers[i] if i < len(prefers) else (band_lo + band_hi) / 2.0
        ordered_y = sorted(candidates, key=lambda y: (abs(y - pref), y))
        ys: list[float] = []
        opts_segs: list[list[_SEG]] = []
        for y in ordered_y:
            segs = _polyline_segs(builders[i](y))
            if any(_segs_conflict(s, f) for s in segs for f in fixed_segs):
                continue
            ys.append(y)
            opts_segs.append(segs)
        if not ys:
            return None
        options.append(ys)
        segs_by_opt.append(opts_segs)

    # Precompute pairwise option compatibility as bitmasks so backtracking
    # never repeats segment geometry checks.
    compat: dict[tuple[int, int], list[int]] = {}
    for i in range(n_items):
        for j in range(i + 1, n_items):
            masks = []
            for segs_i in segs_by_opt[i]:
                mask = 0
                for b, segs_j in enumerate(segs_by_opt[j]):
                    if not any(
                        _segs_conflict(si, sj) for si in segs_i for sj in segs_j
                    ):
                        mask |= 1 << b
                masks.append(mask)
            compat[(i, j)] = masks

    def compatible(i: int, a: int, j: int, b: int) -> bool:
        lo, hi = (i, j) if i < j else (j, i)
        ai, bj = (a, b) if i < j else (b, a)
        return bool((compat[(lo, hi)][ai] >> bj) & 1)

    budget = max(6000, min(30000, 1500 * n_items))

    def search(
        remaining: tuple[int, ...],
        chosen: dict[int, int],
    ) -> bool:
        nonlocal budget
        if not remaining:
            return True
        budget -= 1
        if budget <= 0:
            return False

        best_i = -1
        best_valid: list[int] = []
        for idx in remaining:
            valid = [
                a
                for a in range(len(options[idx]))
                if all(compatible(idx, a, j, b) for j, b in chosen.items())
            ]
            if not valid:
                return False
            if best_i < 0 or len(valid) < len(best_valid):
                best_i = idx
                best_valid = valid

        next_remaining = tuple(idx for idx in remaining if idx != best_i)
        for a in best_valid:
            chosen[best_i] = a
            if search(next_remaining, chosen):
                return True
            del chosen[best_i]
        return False

    choice: dict[int, int] = {}
    if search(tuple(range(n_items)), choice):
        return {i: options[i][a] for i, a in choice.items()}

    # Greedy fallback: keep the best non-conflicting option per fragment.
    greedy: dict[int, int] = {}
    for idx in sorted(range(n_items), key=lambda i: len(options[i])):
        valid = [
            a
            for a in range(len(options[idx]))
            if all(compatible(idx, a, j, b) for j, b in greedy.items())
        ]
        greedy[idx] = valid[0] if valid else 0
    greedy_tracks = {i: options[i][a] for i, a in greedy.items()}
    # Only accept fallback when it is actually conflict-free.
    seg_lists = [segs_by_opt[i][greedy[i]] for i in range(n_items)]
    conflict = False
    for i in range(n_items):
        for j in range(i + 1, n_items):
            if not compatible(i, greedy[i], j, greedy[j]):
                conflict = True
                break
        if conflict:
            break
    if not conflict and not any(
        _segs_conflict(si, sf) for segs in seg_lists for si in segs for sf in fixed_segs
    ):
        return greedy_tracks
    return None


def _band_height(g: int, num_rows: int, gap_extra: Mapping[int, float]) -> float:
    """Return the corridor band height for a gap index.

    Args:
        g: Gap index (``-1`` above row 0, ``0..num_rows-2`` between rows,
            ``num_rows-1`` bottom corridor below the last row).
        num_rows: Number of layers / rows.
        gap_extra: Extra height added to specific gaps during refinement.

    Returns:
        Corridor band height in SVG units.
    """
    extra = gap_extra.get(g, 0.0)
    if g == -1:
        return _TOP_BAND + extra
    return _ROW_GAP + extra


def _band_limits(
    g: int,
    row_top: list[float],
    row_bottom: list[float],
    num_rows: int,
    gap_extra: Mapping[int, float],
) -> tuple[float, float]:
    """Return the ``(upper_y, lower_y)`` limits of a gap's corridor band.

    Args:
        g: Gap index (``-1..num_rows-1``).
        row_top: Top y coordinate of each row.
        row_bottom: Bottom y coordinate of each row.
        num_rows: Number of rows.
        gap_extra: Extra height per gap.

    Returns:
        Pair ``(upper_y, lower_y)`` bounding the empty corridor band.
    """
    if g == -1:
        lower = row_top[0]
        return lower - _band_height(g, num_rows, gap_extra), lower
    if g == num_rows - 1:
        upper = row_bottom[num_rows - 1]
        return upper, upper + _band_height(g, num_rows, gap_extra)
    return row_bottom[g], row_top[g + 1]


def _boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    margin: float = 0.0,
) -> bool:
    """Return ``True`` if two axis-aligned boxes overlap with a margin.

    Args:
        a: First box ``(x0, y0, x1, y1)``.
        b: Second box ``(x0, y0, x1, y1)``.
        margin: Extra clearance required around both boxes.

    Returns:
        ``True`` when boxes overlap (expanded by ``margin``).
    """
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def _segment_hits_box(
    p1: tuple[float, float],
    p2: tuple[float, float],
    box: tuple[float, float, float, float],
) -> bool:
    """Return ``True`` if a line segment intersects or touches a box.

    Args:
        p1: Segment start point.
        p2: Segment end point.
        box: Axis-aligned box ``(x0, y0, x1, y1)``.

    Returns:
        ``True`` when any point of the segment lies inside ``box``.
    """
    x0, y0, x1, y1 = box
    if max(p1[0], p2[0]) < x0 or min(p1[0], p2[0]) > x1:
        return False
    if max(p1[1], p2[1]) < y0 or min(p1[1], p2[1]) > y1:
        return False
    # All routing segments are axis-aligned; check overlap on the other axis.
    if abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6:
        return x0 <= p1[0] <= x1 and y0 <= p1[1] <= y1
    if abs(p1[0] - p2[0]) < 1e-6:
        return x0 <= p1[0] <= x1
    if abs(p1[1] - p2[1]) < 1e-6:
        return y0 <= p1[1] <= y1
    # Diagonal fallback via Liang-Barsky clipping.
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, p1[0] - x0),
        (dx, x1 - p1[0]),
        (-dy, p1[1] - y0),
        (dy, y1 - p1[1]),
    ):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return False
            t0 = max(t0, r)
        else:
            if r < t0:
                return False
            t1 = min(t1, r)
    return t0 <= t1


def _pick_label_position(
    points: Sequence[tuple[float, float]],
    text: str,
    node_boxes: list[tuple[float, float, float, float]],
    label_boxes: list[tuple[float, float, float, float]],
    other_polylines: list[tuple[tuple[float, float], ...]],
    width: float,
    height: float,
) -> tuple[float, float]:
    """Choose a readable label position beside an edge.

    Tries positions near source segments first and avoids node boxes,
    previously placed labels, existing edge segments and the viewBox border.

    Args:
        points: This edge's polyline vertices.
        text: Label text (non-empty).
        node_boxes: Bounding boxes of all flowchart nodes.
        label_boxes: Bounding boxes of labels already placed.
        other_polylines: Polylines of all other edges (already routed).
        width: SVG viewBox width.
        height: SVG viewBox height.

    Returns:
        ``(x, y)`` coordinates for a middle-anchored ``<text>`` baseline.
    """
    tw = len(text) * 6.4 + 4.0
    th_box = 15.0

    candidates: list[tuple[float, float]] = []
    for p1, p2 in zip(points, points[1:]):
        mx, my = (p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0
        seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if abs(p1[0] - p2[0]) < 1e-6:
            off = tw / 2.0 + 8.0
            candidates.extend([(mx + off, my + 4.0), (mx - off, my + 4.0)])
            candidates.append((mx + off, my - seg_len * 0.25 + 4.0))
        else:
            candidates.extend([(mx, my - 8.0), (mx, my + 20.0)])

    def fits(x: float, y: float) -> bool:
        box = (x - tw / 2.0, y - 12.0, x + tw / 2.0, y + 3.0)
        if (
            box[0] < 6.0
            or box[1] < 6.0
            or box[2] > width - 6.0
            or box[3] > height - 6.0
        ):
            return False
        if any(_boxes_overlap(box, nb, 3.0) for nb in node_boxes):
            return False
        if any(_boxes_overlap(box, lb, 3.0) for lb in label_boxes):
            return False
        inner = (box[0] + 2.0, box[1] + 2.0, box[2] - 2.0, box[3] - 2.0)
        for poly in other_polylines:
            for a, b in zip(poly, poly[1:]):
                if _segment_hits_box(a, b, inner):
                    return False
        return True

    for cx, cy in candidates:
        if fits(cx, cy):
            return (round(cx, 1), round(cy, 1))

    mx, my = points[0]
    fallback_x = min(max(tw / 2.0 + 6.0, mx + tw / 2.0 + 8.0), width - tw / 2.0 - 6.0)
    fallback_y = min(max(my, 18.0), height - 8.0)
    _ = th_box
    return (round(fallback_x, 1), round(fallback_y, 1))


def _assign_channel_lanes(intervals: Sequence[tuple[int, int, int]]) -> dict[int, int]:
    """Assign side-channel lane indices to trunk gap-span intervals.

    Shorter (inner) intervals are processed first and claim the smallest
    available lane; intervals whose gap spans overlap must use different
    lanes, so containing outer loops always land on larger (more outer) lane
    indices while disjoint loops reuse inner lanes.

    Args:
        intervals: Triples of ``(edge_index, lo_gap, hi_gap)`` with
            ``lo_gap <= hi_gap``.

    Returns:
        Mapping of edge index to lane index (``0`` innermost).
    """
    ordered = sorted(intervals, key=lambda it: (it[2] - it[1], it[1], it[0]))
    lane_spans: list[list[tuple[int, int]]] = []
    lanes: dict[int, int] = {}
    for k, lo, hi in ordered:
        assigned: int | None = None
        for lane_no, spans in enumerate(lane_spans):
            if all(hi2 < lo or hi < lo2 for lo2, hi2 in spans):
                assigned = lane_no
                spans.append((lo, hi))
                break
        if assigned is None:
            assigned = len(lane_spans)
            lane_spans.append([(lo, hi)])
        lanes[k] = assigned
    return lanes


def _count_route_conflicts(
    polylines: Sequence[Sequence[tuple[float, float]]],
) -> int:
    """Count conflicting segment pairs between distinct edge polylines.

    Args:
        polylines: Simplified polyline vertices for each edge.

    Returns:
        Number of crossing or visibly overlapping segment pairs belonging
        to two different edges.
    """
    segs_per_edge = [_polyline_segs(pts) for pts in polylines]
    total = 0
    for i, segs_i in enumerate(segs_per_edge):
        for j in range(i + 1, len(segs_per_edge)):
            for sa in segs_i:
                for sb in segs_per_edge[j]:
                    if _segs_conflict(sa, sb):
                        total += 1
    return total


def _side_port_order(
    members: Sequence[tuple[int, str]],
    mode: Mapping[int, str],
    lane_of: Mapping[int, int],
    cx_rel: Mapping[int, float],
    edges: Sequence[tuple[int, int, str]],
) -> list[tuple[int, str]]:
    """Order entries sharing one node side from left to right.

    Left-channel arrivals/departures take the leftmost ports (inner lanes
    first), local edges follow ordered by peer x, and right-channel entries
    take the rightmost ports (inner lanes first).

    Args:
        members: ``(edge_index, role)`` entries (``src`` or ``dst``).
        mode: Routing mode per edge index.
        lane_of: Side-channel lane index per side-routed edge.
        cx_rel: Relative center x coordinate per node index.
        edges: ``(source, target, label)`` index triples.

    Returns:
        Ordered list of ``(edge_index, role)`` entries.
    """

    def key(item: tuple[int, str]) -> tuple[int, int, float, int, str]:
        k, role = item
        u_e, v_e, _ = edges[k]
        m = mode[k]
        if m == "back":
            return (0, lane_of[k], cx_rel[u_e], k, role)
        if m == "fwd_long":
            return (2, lane_of[k], cx_rel[u_e], k, role)
        hint = cx_rel[v_e] if role == "src" else cx_rel[u_e]
        return (1, 0, hint, k, role)

    return sorted(members, key=key)


def _assign_same_src_offsets(
    same_edges: Sequence[int],
    src_dx: dict[int, float],
    dst_dx: Mapping[int, float],
    top_taken: Mapping[int, list[float]],
    cx_rel: Mapping[int, float],
    half_w: Mapping[int, float],
    edges: Sequence[tuple[int, int, str]],
) -> None:
    """Pick collision-free top port offsets for same-layer edge sources.

    Same-layer edges use top ports at both ends and arc through the gap
    above their row, so source and target ports must stay well separated.

    Args:
        same_edges: Edge indices with ``same`` routing mode.
        src_dx: Source port offset mapping updated in place.
        dst_dx: Destination port offset mapping (already assigned).
        top_taken: Per node list of x offsets already used on its top side.
        cx_rel: Relative center x coordinate per node index.
        half_w: Half width per node index.
        edges: ``(source, target, label)`` index triples.
    """
    for k in sorted(same_edges):
        u, v, _ = edges[k]
        ex = cx_rel[v] + dst_dx[k]
        span = 0.62 * half_w[u]
        steps = max(6, int((2.0 * span) // 11.0))
        cand = [-span + 2.0 * span * i / steps for i in range(steps + 1)]
        taken = top_taken.get(u, [])
        best_off = src_dx[k]
        best_cost = -1.0
        for off in cand:
            x_val = cx_rel[u] + off
            if abs(x_val - ex) < 20.0:
                continue
            clear = all(abs(x_val - (cx_rel[u] + t)) >= 11.0 for t in taken)
            cost = (1000.0 if clear else 0.0) - abs(off - src_dx[k])
            if cost > best_cost:
                best_cost = cost
                best_off = off
        src_dx[k] = round(best_off, 2)
        top_taken[u].append(src_dx[k])


def _fragment_polyline(
    k: int,
    slot: int,
    yt: float,
    mode: Mapping[int, str],
    edges: Sequence[tuple[int, int, str]],
    src_pt: Mapping[int, tuple[float, float]],
    dst_pt: Mapping[int, tuple[float, float]],
    mx_of: Mapping[int, float],
    band_min: float,
    band_max: float,
) -> list[tuple[float, float]]:
    """Build the exact polyline segment chain of one run inside a gap.

    Args:
        k: Edge index.
        slot: ``0`` for local/departure run or ``1`` for side arrival run.
        yt: Chosen horizontal track y coordinate inside the gap.
        mode: Routing mode per edge index.
        edges: ``(source, target, label)`` index triples.
        src_pt: Source boundary port point per edge index.
        dst_pt: Target boundary port point per edge index.
        mx_of: Side-channel vertical trunk x coordinate per side edge.
        band_min: Top y limit of the gap corridor band.
        band_max: Bottom y limit of the gap corridor band.

    Returns:
        Simplified polyline vertices representing this fragment.
    """
    m = mode[k]
    sx, sy = src_pt[k]
    ex, ey = dst_pt[k]
    mx = mx_of.get(k, sx)
    if m in ("adj", "back_adj", "same"):
        return _simplify_points([(sx, sy), (sx, yt), (ex, yt), (ex, ey)])
    if m == "back" and slot == 0:
        return _simplify_points([(sx, sy), (sx, yt), (mx, yt), (mx, band_min)])
    if m == "back" and slot == 1:
        return _simplify_points([(mx, band_max), (mx, yt), (ex, yt), (ex, ey)])
    if m == "fwd_long" and slot == 0:
        return _simplify_points([(sx, sy), (sx, yt), (mx, yt), (mx, band_max)])
    return _simplify_points([(mx, band_min), (mx, yt), (ex, yt), (ex, ey)])


def _plan_routes(graph: FlowGraph) -> _PlannedGraph:
    """Plan node positions and non-crossing orthogonal edge routes.

    Uses cycle-aware layered layout (DFS back edges excluded from layer
    assignment) with barycenter row ordering and neighbor x-alignment.
    Adjacent-row forward and backward edges are routed locally inside the gap
    between their two rows; long back edges travel up dedicated left side
    channels and long forward skip edges travel down dedicated right side
    channels. Every corridor gap is then solved with MRV backtracking over
    exact polyline fragments so horizontal tracks never cross other runs or
    vertical trunks. A bounded local search over within-row node orders
    minimizes the remaining edge crossings.

    Args:
        graph: Flowchart graph model.

    Returns:
        Complete layout and routing plan (with ``count == 0`` when empty).
    """
    node_ids: list[str] = []
    seen: set[str] = set()
    kinds: dict[int, str] = {}
    labels: dict[int, object] = {}
    for node in graph.nodes:
        nid = _safe_str(node.id)
        if nid in seen:
            continue
        seen.add(nid)
        idx = len(node_ids)
        node_ids.append(nid)
        kinds[idx] = _safe_str(node.kind)
        labels[idx] = node.label

    if not node_ids:
        return _PlannedGraph({}, {}, {}, 0, (), 0.0, 0.0)

    count = len(node_ids)
    index_of = {nid: i for i, nid in enumerate(node_ids)}
    edges: list[tuple[int, int, str]] = []
    for edge in graph.edges:
        u = index_of.get(_safe_str(edge.source))
        v = index_of.get(_safe_str(edge.target))
        if u is not None and v is not None:
            edges.append((u, v, _safe_str(edge.label) if edge.label else ""))

    back = _back_edge_indices(count, edges)
    layer: dict[int, int] = {i: 0 for i in range(count)}
    for _ in range(max(1, count)):
        changed = False
        for k, (u, v, _label) in enumerate(edges):
            if u != v and k not in back and layer[v] < layer[u] + 1:
                layer[v] = layer[u] + 1
                changed = True
        if not changed:
            break

    by_layer: dict[int, list[int]] = {}
    for i in range(count):
        by_layer.setdefault(layer[i], []).append(i)
    initial = _order_rows(
        [by_layer[key] for key in sorted(by_layer)], edges, layer, back
    )
    return _search_row_orders(kinds, labels, edges, back, layer, initial)


def _row_variants(row: Sequence[int]) -> list[list[int]]:
    """Generate small reorderings of one row (reversal, swaps, rotations).

    Args:
        row: Ordered node indices in a single row.

    Returns:
        List of distinct alternative orderings of ``row``.
    """
    base = list(row)
    if len(base) < 2:
        return []
    variants: list[list[int]] = [list(reversed(base))]
    for i in range(len(base) - 1):
        swapped = list(base)
        swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
        variants.append(swapped)
    for shift in range(1, len(base)):
        variants.append(base[shift:] + base[:shift])
    return variants


def _candidate_row_orders(
    rows: Sequence[Sequence[int]], limit: int = 60
) -> list[list[list[int]]]:
    """Generate bounded within-row permutation variants of a layered layout.

    Includes single-row variants and combinations of variants in two distinct
    rows, which lets an outer row and the row below it adjust together.

    Args:
        rows: Initial ordered layers of node indices.
        limit: Maximum number of candidate layouts to produce (including the
            unchanged input).

    Returns:
        List of candidate row orderings, starting with the input layout.
    """
    candidates: list[list[list[int]]] = [[list(row) for row in rows]]
    seen: set[tuple[tuple[int, ...], ...]] = {
        tuple(tuple(row) for row in candidates[0])
    }

    def add(candidate: list[list[int]]) -> None:
        key = tuple(tuple(row) for row in candidate)
        if key not in seen and len(candidates) < limit:
            seen.add(key)
            candidates.append(candidate)

    singles: list[list[list[int]]] = []
    for r, row in enumerate(rows):
        for variant in _row_variants(row):
            candidate = [list(other) for other in rows]
            candidate[r] = variant
            singles.append(candidate)
            add(candidate)
    for base in singles:
        if len(candidates) >= limit:
            break
        for r, row in enumerate(base):
            for variant in _row_variants(row):
                candidate = [list(other) for other in base]
                candidate[r] = variant
                add(candidate)
                if len(candidates) >= limit:
                    break
            if len(candidates) >= limit:
                break
    return candidates


def _search_row_orders(
    kinds: Mapping[int, str],
    labels: Mapping[int, object],
    edges: Sequence[tuple[int, int, str]],
    back: set[int],
    layer: Mapping[int, int],
    initial: Sequence[Sequence[int]],
) -> _PlannedGraph:
    """Pick the row order with the fewest edge crossings and smallest canvas.

    Args:
        kinds: Node kind per node index.
        labels: Raw node label per node index.
        edges: ``(source, target, label)`` index triples.
        back: Indices of DFS back edges.
        layer: Longest-path layer index per node.
        initial: Initial barycenter-ordered rows.

    Returns:
        Best planned graph found among the candidate row orders.
    """
    best: _PlannedGraph | None = None
    best_key: tuple[int, float, float] | None = None
    for rows in _candidate_row_orders(initial):
        plan = _plan_with_rows(kinds, labels, edges, back, layer, rows)
        conflicts = _count_route_conflicts([e.points for e in plan.planned_edges])
        key = (conflicts, round(plan.height, 1), round(plan.width, 1))
        if best_key is None or key < best_key:
            best, best_key = plan, key
            if conflicts == 0:
                break
    assert best is not None
    return best


def _plan_with_rows(
    kinds: Mapping[int, str],
    labels: Mapping[int, object],
    edges: Sequence[tuple[int, int, str]],
    back: set[int],
    layer: Mapping[int, int],
    rows: Sequence[Sequence[int]],
) -> _PlannedGraph:
    """Plan positions and orthogonal edge routes for fixed row ordering.

    Args:
        kinds: Node kind per node index.
        labels: Raw node label per node index.
        edges: ``(source, target, label)`` index triples.
        back: Indices of DFS back edges.
        layer: Longest-path layer index per node.
        rows: Ordered node indices for each row.

    Returns:
        Complete immutable layout and routing plan.
    """
    count = len(kinds)
    num_rows = len(rows)
    row_of = {n: r for r, row in enumerate(rows) for n in row}
    half_w = {n: _node_half_sizes(kinds[n])[0] for n in range(count)}
    half_h = {n: _node_half_sizes(kinds[n])[1] for n in range(count)}
    row_half_h = [max(half_h[n] for n in row) for row in rows]
    cx_rel = _align_x(rows, edges, layer, back, kinds)
    min_node_left_rel = min(cx_rel[n] - half_w[n] for n in range(count))
    max_node_right_rel = max(cx_rel[n] + half_w[n] for n in range(count))

    mode: dict[int, str] = {}
    for k, (u, v, _label) in enumerate(edges):
        if u == v:
            mode[k] = "self"
        elif row_of[v] == row_of[u] + 1 and k not in back:
            mode[k] = "adj"
        elif row_of[v] == row_of[u] - 1:
            mode[k] = "back_adj"
        elif row_of[v] > row_of[u]:
            mode[k] = "fwd_long"
        elif row_of[v] < row_of[u]:
            mode[k] = "back"
        else:
            mode[k] = "same"

    self_indices: dict[int, list[int]] = {}
    for k, m in mode.items():
        if m == "self":
            self_indices.setdefault(edges[k][0], []).append(k)

    lane_items: dict[str, list[tuple[int, int, int]]] = {"back": [], "fwd_long": []}
    for k, m in mode.items():
        if m in lane_items:
            g1, g2 = row_of[edges[k][0]], row_of[edges[k][1]] - 1
            lane_items[m].append((k, min(g1, g2), max(g1, g2)))
    lanes_left = _assign_channel_lanes(lane_items["back"])
    lanes_right = _assign_channel_lanes(lane_items["fwd_long"])
    lane_of = {**lanes_left, **lanes_right}

    gap_indices = list(range(-1, num_rows))
    gap_extra: dict[int, float] = {g: 0.0 for g in gap_indices}
    best_result: tuple[int, float, _PlannedGraph] | None = None
    stalled = 0

    for _round in range(6):
        row_top: list[float] = []
        row_bottom: list[float] = []
        cy_list: list[float] = []
        cursor_top = _PAD_TOP + _band_height(-1, num_rows, gap_extra)
        for r in range(num_rows):
            row_top.append(cursor_top)
            cy = cursor_top + row_half_h[r]
            cy_list.append(cy)
            rb = cy + row_half_h[r]
            row_bottom.append(rb)
            cursor_top = rb + _band_height(r, num_rows, gap_extra)

        pos_rel = {n: (cx_rel[n], cy_list[r]) for r in range(num_rows) for n in rows[r]}

        # Self-loop geometry (also reserves right-side channel clearance).
        self_pts: dict[int, list[tuple[float, float]]] = {}
        max_loop_x = max_node_right_rel
        for u, loops in self_indices.items():
            m_cnt = len(loops)
            hh = half_h[u]
            cy = pos_rel[u][1]
            span = 0.72 * hh
            band = (2.0 * span) / m_cnt
            for j, k in enumerate(loops):
                y_a = cy - span + j * band
                y_b = y_a + band
                pad = min(3.0, band * 0.2)
                y1, y2 = y_a + pad, y_b - pad
                bx1 = _port_point(kinds[u], pos_rel[u][0], cy, "right", y1 - cy)[0]
                bx2 = _port_point(kinds[u], pos_rel[u][0], cy, "right", y2 - cy)[0]
                # Clear the full node extent (diamond tips extend beyond side
                # port points) before looping back to the right side.
                loop_x = max(bx1, bx2, pos_rel[u][0] + half_w[u]) + 22.0 + j * 16.0
                max_loop_x = max(max_loop_x, loop_x)
                self_pts[k] = _simplify_points(
                    [(bx1, y1), (loop_x, y1), (loop_x, y2), (bx2, y2)]
                )

        mx_of: dict[int, float] = {}
        for k, lane in lanes_left.items():
            mx_of[k] = min_node_left_rel - _CHANNEL_BASE - lane * _CHANNEL_GAP
        for k, lane in lanes_right.items():
            base_right = max(max_node_right_rel, max_loop_x)
            mx_of[k] = base_right + _CHANNEL_BASE + lane * _CHANNEL_GAP

        # Assign boundary ports from a single ordered pool per node side so
        # reciprocal edges on the same node side get distinct, parallel ports.
        bottom_entries: dict[int, list[tuple[int, str]]] = {n: [] for n in range(count)}
        top_entries: dict[int, list[tuple[int, str]]] = {n: [] for n in range(count)}
        for k, (u, v, _label) in enumerate(edges):
            m = mode[k]
            if m == "self":
                continue
            if m == "back_adj":
                top_entries[u].append((k, "src"))
                bottom_entries[v].append((k, "dst"))
            elif m == "same":
                top_entries[v].append((k, "dst"))
            else:
                bottom_entries[u].append((k, "src"))
                top_entries[v].append((k, "dst"))

        src_dx: dict[int, float] = {}
        dst_dx: dict[int, float] = {}
        for n in range(count):
            for entries in (bottom_entries[n], top_entries[n]):
                ordered_m = _side_port_order(entries, mode, lane_of, cx_rel, edges)
                for (k, role), off in zip(
                    ordered_m, _port_offsets(len(ordered_m), half_w[n])
                ):
                    if role == "src":
                        src_dx[k] = off
                    else:
                        dst_dx[k] = off

        top_taken: dict[int, list[float]] = {
            n: [dst_dx[k] for k, role in top_entries[n] if role == "dst"]
            for n in range(count)
        }

        same_edges = [k for k, m in mode.items() if m == "same"]
        for k in same_edges:
            u = edges[k][0]
            src_dx[k] = cx_rel[edges[k][1]] - cx_rel[u]
        _assign_same_src_offsets(
            same_edges, src_dx, dst_dx, top_taken, cx_rel, half_w, edges
        )

        src_pt: dict[int, tuple[float, float]] = {}
        dst_pt: dict[int, tuple[float, float]] = {}
        for k, (u, v, _label) in enumerate(edges):
            m = mode[k]
            if m == "self":
                continue
            if m == "same":
                src_side = "top"
            elif m == "back_adj":
                src_side = "top"
            else:
                src_side = "bottom"
            dst_side = "bottom" if m == "back_adj" else "top"
            src_pt[k] = _port_point(
                kinds[u], pos_rel[u][0], pos_rel[u][1], src_side, src_dx[k]
            )
            dst_pt[k] = _port_point(
                kinds[v], pos_rel[v][0], pos_rel[v][1], dst_side, dst_dx[k]
            )

        # Fixed vertical trunk obstacles passing through each gap interior.
        fixed_by_gap: dict[int, list[_SEG]] = {g: [] for g in gap_indices}
        band_bounds: dict[int, tuple[float, float]] = {}
        for g in gap_indices:
            y_min, y_max = _band_limits(g, row_top, row_bottom, num_rows, gap_extra)
            band_bounds[g] = (y_min, y_max)
        for k, m in mode.items():
            if m not in ("back", "fwd_long"):
                continue
            u, v, _ = edges[k]
            g1, g2 = row_of[u], row_of[v] - 1
            lo_g, hi_g = min(g1, g2), max(g1, g2)
            mx = mx_of[k]
            for g in range(lo_g + 1, hi_g):
                if g in band_bounds:
                    y_min, y_max = band_bounds[g]
                    fixed_by_gap[g].append(((mx, y_min - 90.0), (mx, y_max + 90.0)))

        gap_items: dict[int, list[tuple[int, int]]] = {g: [] for g in gap_indices}
        for k, m in mode.items():
            u, v, _ = edges[k]
            if m in ("adj", "back_adj"):
                gap_items[min(row_of[u], row_of[v])].append((k, 0))
            elif m == "same":
                gap_items[row_of[u] - 1].append((k, 0))
            elif m in ("back", "fwd_long"):
                gap_items[row_of[u]].append((k, 0))
                gap_items[row_of[v] - 1].append((k, 1))

        chosen_tracks: dict[tuple[int, int], float] = {}
        failed_gaps: list[int] = []
        for g in gap_indices:
            items = gap_items[g]
            if not items:
                continue
            y_min, y_max = band_bounds[g]
            band_lo = y_min + _TRACK_CLEAR
            band_hi = y_max - _TRACK_CLEAR
            builders = []
            prefers = []
            for k, slot in items:
                builders.append(
                    _make_frag_builder(
                        k, slot, mode, edges, src_pt, dst_pt, mx_of, y_min, y_max
                    )
                )
                prefers.append(_preferred_track(k, slot, mode, lane_of, y_min, y_max))
            solved = _solve_gap_tracks(
                builders, fixed_by_gap[g], band_lo, band_hi, prefers
            )
            if solved is None:
                failed_gaps.append(g)
                # Greedy best-effort fallback for this round's global check.
                for idx, (k, slot) in enumerate(items):
                    chosen_tracks[(k, slot)] = prefers[idx]
            else:
                for idx, (k, slot) in enumerate(items):
                    chosen_tracks[(k, slot)] = solved[idx]

        # Assemble full simplified polylines for every edge.
        polylines: list[list[tuple[float, float]]] = []
        for k, (_u, _v, _label) in enumerate(edges):
            m = mode[k]
            if m == "self":
                polylines.append(self_pts[k])
                continue
            sx, sy = src_pt[k]
            ex, ey = dst_pt[k]
            if m in ("adj", "back_adj", "same"):
                yt = chosen_tracks.get((k, 0), (sy + ey) / 2.0)
                polylines.append(
                    _simplify_points([(sx, sy), (sx, yt), (ex, yt), (ex, ey)])
                )
            else:
                mx = mx_of[k]
                yt1 = chosen_tracks.get((k, 0), sy + 20.0)
                yt2 = chosen_tracks.get((k, 1), ey - 20.0)
                polylines.append(
                    _simplify_points(
                        [(sx, sy), (sx, yt1), (mx, yt1), (mx, yt2), (ex, yt2), (ex, ey)]
                    )
                )

        plan_graph = _assemble_plan(
            polylines,
            pos_rel,
            kinds,
            labels,
            count,
            edges,
            row_bottom,
            num_rows,
            gap_extra,
        )
        conflicts = _count_route_conflicts([e.points for e in plan_graph.planned_edges])
        score = (conflicts, round(plan_graph.height, 1), plan_graph)
        if best_result is None or score[:2] < best_result[:2]:
            best_result = score
            stalled = 0
        else:
            stalled += 1
        if conflicts == 0 and not failed_gaps:
            break
        if stalled >= 2:
            break
        if failed_gaps:
            for g in failed_gaps:
                gap_extra[g] += 36.0
        else:
            for g in gap_indices:
                gap_extra[g] += 12.0

    assert best_result is not None
    return best_result[2]


def _make_frag_builder(
    k: int,
    slot: int,
    mode: Mapping[int, str],
    edges: Sequence[tuple[int, int, str]],
    src_pt: Mapping[int, tuple[float, float]],
    dst_pt: Mapping[int, tuple[float, float]],
    mx_of: Mapping[int, float],
    y_min: float,
    y_max: float,
) -> Callable[[float], list[tuple[float, float]]]:
    """Bind fragment arguments into a track-to-polyline builder closure.

    Args:
        k: Edge index.
        slot: Fragment slot (``0`` departure/local, ``1`` arrival).
        mode: Routing mode per edge index.
        edges: ``(source, target, label)`` index triples.
        src_pt: Source port points per edge index.
        dst_pt: Target port points per edge index.
        mx_of: Side-channel trunk x coordinates.
        y_min: Top limit of the gap corridor band.
        y_max: Bottom limit of the gap corridor band.

    Returns:
        Callable mapping ``yt`` to fragment polyline vertices.
    """

    def build(yt: float) -> list[tuple[float, float]]:
        return _fragment_polyline(
            k, slot, yt, mode, edges, src_pt, dst_pt, mx_of, y_min, y_max
        )

    return build


def _preferred_track(
    k: int,
    slot: int,
    mode: Mapping[int, str],
    lane_of: Mapping[int, int],
    y_min: float,
    y_max: float,
) -> float:
    """Compute the preferred concentric track ``y`` for one fragment.

    Outer lanes prefer tracks further from the nesting boundary so nested
    cups and caps wrap around inner ones without touching.

    Args:
        k: Edge index.
        slot: Fragment slot (``0`` departure/local, ``1`` arrival).
        mode: Routing mode per edge index.
        lane_of: Side-channel lane index per edge.
        y_min: Top limit of the gap corridor band.
        y_max: Bottom limit of the gap corridor band.

    Returns:
        Preferred ``yt`` coordinate (within the band when wide enough).
    """
    m = mode[k]
    lane = lane_of.get(k, 0)
    if m in ("adj", "back_adj"):
        return (y_min + y_max) / 2.0 + (k % 3 - 1) * 6.0
    if m == "same":
        return y_max - _TRACK_CLEAR - (k % 4) * _TRACK_STEP * 0.5
    if m == "back" and slot == 0:
        return y_min + _TRACK_CLEAR + lane * _TRACK_STEP
    if m == "back" and slot == 1:
        return y_max - _TRACK_CLEAR - lane * _TRACK_STEP
    if m == "fwd_long" and slot == 0:
        return y_max - _TRACK_CLEAR - lane * _TRACK_STEP
    return y_min + _TRACK_CLEAR + lane * _TRACK_STEP


def _assemble_plan(
    polylines: Sequence[Sequence[tuple[float, float]]],
    pos_rel: Mapping[int, tuple[float, float]],
    kinds: Mapping[int, str],
    labels: Mapping[int, object],
    count: int,
    edges: Sequence[tuple[int, int, str]],
    row_bottom: Sequence[float],
    num_rows: int,
    gap_extra: Mapping[int, float],
) -> _PlannedGraph:
    """Shift layout into positive viewBox coordinates and place labels.

    Args:
        polylines: Simplified polyline per edge in relative coordinates.
        pos_rel: Relative node centers per node index.
        kinds: Node kind per node index.
        labels: Raw node labels per node index.
        count: Number of nodes.
        edges: ``(source, target, label)`` index triples.
        row_bottom: Bottom y coordinate per row.
        num_rows: Number of rows.
        gap_extra: Extra corridor heights.

    Returns:
        Complete immutable planned graph ready for SVG rendering.
    """
    min_node_left_rel = min(
        pos_rel[n][0] - _node_half_sizes(kinds[n])[0] for n in range(count)
    )
    max_node_right_rel = max(
        pos_rel[n][0] + _node_half_sizes(kinds[n])[0] for n in range(count)
    )
    content_min_x = min([min_node_left_rel, *[p[0] for pts in polylines for p in pts]])
    content_max_x = max([max_node_right_rel, *[p[0] for pts in polylines for p in pts]])
    shift_x = _PAD_X - content_min_x
    total_width = max(_MIN_SVG_W, (content_max_x - content_min_x) + 2.0 * _PAD_X)
    total_height = max(
        160.0,
        row_bottom[-1] + _band_height(num_rows - 1, num_rows, gap_extra) + _PAD_BOTTOM,
    )

    pos = {n: (pos_rel[n][0] + shift_x, pos_rel[n][1]) for n in range(count)}
    final_pts = [
        [(round(x + shift_x, 2), round(y, 2)) for x, y in pts] for pts in polylines
    ]

    node_boxes: list[tuple[float, float, float, float]] = []
    for n in range(count):
        cx, cy = pos[n]
        hw, hh = _node_half_sizes(kinds[n])
        node_boxes.append((cx - hw, cy - hh, cx + hw, cy + hh))

    label_boxes: list[tuple[float, float, float, float]] = []
    planned: list[_PlannedEdge] = []
    index_polys = [tuple(pts) for pts in final_pts]
    for k, (_u, _v, label) in enumerate(edges):
        short = label if len(label) <= 24 else label[:21] + "..."
        others = [p for j, p in enumerate(index_polys) if j != k]
        if short:
            lx, ly = _pick_label_position(
                final_pts[k],
                short,
                node_boxes,
                label_boxes,
                others,
                total_width,
                total_height,
            )
            tw = len(short) * 6.4 + 4.0
            label_boxes.append((lx - tw / 2.0, ly - 12.0, lx + tw / 2.0, ly + 3.0))
        else:
            lx, ly = final_pts[k][0]
        planned.append(_PlannedEdge(tuple(final_pts[k]), short, lx, ly))

    return _PlannedGraph(
        pos=pos,
        kinds=dict(kinds),
        labels=dict(labels),
        count=count,
        planned_edges=tuple(planned),
        width=total_width,
        height=total_height,
    )


def _node_svg(index: int, label: object, kind: object, cx: float, cy: float) -> str:
    """Render one flowchart node (shape, label and tooltip) as SVG.

    Args:
        index: Sequential node index used for the SVG element ``id``.
        label: Raw node label (escaped before inclusion).
        kind: Raw node kind.
        cx: Center x coordinate.
        cy: Center y coordinate.

    Returns:
        An SVG ``<g>`` element string.
    """
    kind_str = _safe_str(kind)
    hw, hh = _node_half_sizes(kind_str)
    if kind_str in ("entry", "exit"):
        shape = (
            f'<rect x="{cx - hw:.1f}" y="{cy - hh:.1f}" width="{2 * hw:.1f}" '
            f'height="{2 * hh:.1f}" rx="{hh:.1f}" class="node node-terminal"/>'
        )
        css_kind = kind_str
    elif kind_str == "decision":
        points = (
            f"{cx:.1f},{cy - hh:.1f} {cx + hw:.1f},{cy:.1f} "
            f"{cx:.1f},{cy + hh:.1f} {cx - hw:.1f},{cy:.1f}"
        )
        shape = f'<polygon points="{points}" class="node node-decision"/>'
        css_kind = "decision"
    elif kind_str in ("return", "raise"):
        shape = (
            f'<rect x="{cx - hw:.1f}" y="{cy - hh:.1f}" width="{2 * hw:.1f}" '
            f'height="{2 * hh:.1f}" rx="6" class="node node-{kind_str}"/>'
        )
        css_kind = kind_str
    else:
        shape = (
            f'<rect x="{cx - hw:.1f}" y="{cy - hh:.1f}" width="{2 * hw:.1f}" '
            f'height="{2 * hh:.1f}" rx="6" class="node node-statement"/>'
        )
        css_kind = "statement"

    lines = _wrap_label(label)
    first_y = cy - (len(lines) - 1) * 7.0 + 4.0
    tspans: list[str] = []
    for line_no, line in enumerate(lines):
        dy_attr = "" if line_no == 0 else ' dy="14"'
        tspans.append(f'<tspan x="{cx:.1f}"{dy_attr}>{_xml_escape(line)}</tspan>')
    text = (
        f'<text x="{cx:.1f}" y="{first_y:.1f}" text-anchor="middle" '
        f'class="node-label">{"".join(tspans)}</text>'
    )
    title = f"<title>{_xml_escape(label)}</title>"
    return (
        f'<g class="flow-node kind-{css_kind}" id="dalil-node-{index}">'
        f"{title}{shape}{text}</g>"
    )


def _planned_edge_svg(edge: _PlannedEdge) -> list[str]:
    """Render one planned edge as SVG path, arrowhead and optional label.

    Args:
        edge: Planned edge with simplified polyline points.

    Returns:
        SVG element strings for the edge.
    """
    points = edge.points
    d = _rounded_path_d(points)
    p_prev, p_tip = points[-2], points[-1]
    elements = [f'<path class="edge" d="{d}" fill="none"/>']
    dir_x, dir_y = p_tip[0] - p_prev[0], p_tip[1] - p_prev[1]
    points_attr = _arrow_polygon(p_tip[0], p_tip[1], dir_x, dir_y)
    elements.append(f'<polygon class="arrow-head" points="{points_attr}"/>')
    if edge.label:
        elements.append(
            f'<text class="edge-label" x="{edge.label_x:.1f}" y="{edge.label_y:.1f}" '
            f'text-anchor="middle">{_xml_escape(edge.label)}</text>'
        )
    return elements


def _render_svg(graph: FlowGraph) -> str:
    """Render ``graph`` as a standalone inline SVG flowchart.

    Arrowheads are explicit polygons so the document needs no ``url(...)``
    references or external resources.

    Args:
        graph: Flowchart graph model.

    Returns:
        Inline SVG markup with all user labels escaped, or ``""`` when
        the graph has no nodes.
    """
    plan = _plan_routes(graph)
    if plan.count == 0:
        return ""

    parts: list[str] = [
        f'<svg viewBox="0 0 {plan.width:.0f} {plan.height:.0f}" width="100%" '
        f'role="img" aria-label="Flowchart diagram" class="flowchart-svg">'
    ]
    for edge in plan.planned_edges:
        parts.extend(_planned_edge_svg(edge))
    for i in range(plan.count):
        cx, cy = plan.pos[i]
        parts.append(_node_svg(i, plan.labels[i], plan.kinds[i], cx, cy))
    parts.append("</svg>")
    return "".join(parts)


def _latex_blocks(latex: Mapping[str, str] | None) -> list[dict[str, str]]:
    """Build ready-to-paste LaTeX snippets for the report template.

    Args:
        latex: Optional mapping of style name (``algorithm2e`` or
            ``algorithmicx``) to the LaTeX algorithm body source.

    Returns:
        List of template dictionaries with preamble, body and standalone
        document variants (empty when no LaTeX source was provided).
    """
    if not latex:
        return []
    blocks: list[dict[str, str]] = []
    for key, title, preamble in _LATEX_STYLES:
        source = latex.get(key, "")
        if not source or not _safe_str(source).strip():
            continue
        body_text = str(source).rstrip() + "\n"
        document = (
            "\\documentclass{article}\n"
            f"{preamble}\n"
            "\\begin{document}\n"
            f"{body_text}\\end{{document}}\n"
        )
        blocks.append(
            {
                "key": key,
                "title": title,
                "preamble": preamble,
                "source": str(source),
                "document": document,
            }
        )
    return blocks


def _make_environment() -> Environment:
    """Create the Jinja2 environment for the bundled report template.

    Autoescaping is always enabled and undefined variables raise, while
    explicit ``|e`` filters in the template provide defense in depth.

    Returns:
        Configured Jinja2 ``Environment``.
    """
    env = Environment(
        loader=FileSystemLoader(str(default_template_dir)),
        autoescape=True,
        undefined=StrictUndefined,
    )
    env.filters["locals_items"] = _format_locals
    env.filters["event_class"] = _event_class
    return env


def _render_html(
    history: ExecutionHistory,
    graph: FlowGraph,
    complexity: ComplexityResult,
    latex: Mapping[str, str] | None = None,
) -> str:
    """Render the bundled Jinja2 template into a complete HTML string.

    Args:
        history: Execution history of the traced call.
        graph: Flowchart graph of the traced function.
        complexity: Complexity estimate of the traced function.
        latex: Optional LaTeX algorithm sources keyed by style name.

    Returns:
        Rendered HTML document.

    Raises:
        TemplateError: If the template cannot be loaded or rendered.
    """
    env = _make_environment()
    template = env.get_template(_TEMPLATE_NAME)
    svg = _render_svg(graph)
    return template.render(
        history=history,
        graph=graph,
        complexity=complexity,
        graph_svg=Markup(svg) if svg else "",
        dot_source=to_dot(graph),
        duration_ms=_duration_ms(history),
        latex_blocks=_latex_blocks(latex),
    )


def generate_report(
    history: ExecutionHistory,
    graph: FlowGraph,
    complexity: ComplexityResult,
    path: str,
    *,
    latex: Mapping[str, str] | None = None,
) -> str:
    """Render a standalone HTML report and write it to ``path``.

    The generated file embeds all CSS in ``<style>``, renders the graph
    as inline SVG, escapes all user values, loads no external resources,
    and creates parent directories when needed. When ``latex`` is given
    (as ``TracedFunction.report`` does automatically), the report also
    includes ready-to-paste LaTeX algorithm blocks and preambles.

    Args:
        history: Execution history of the traced call.
        graph: Flowchart graph of the traced function.
        complexity: Complexity estimate of the traced function.
        path: Filesystem path where the HTML report is written.
        latex: Optional mapping of LaTeX style (``"algorithm2e"`` or
            ``"algorithmicx"``) to algorithm body LaTeX source.

    Returns:
        The path of the written report (``str(path)``).

    Raises:
        ReportError: If the template is missing or fails to render, or if
            the report cannot be written to ``path``.
    """
    target = Path(path)
    try:
        content = _render_html(history, graph, complexity, latex=latex)
    except TemplateError as exc:
        raise ReportError(
            "Failed to render the HTML report template.", cause=exc
        ) from exc
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        raise ReportError(
            f"Cannot write HTML report to {str(path)!r}.", cause=exc
        ) from exc
    return str(path)
