"""Edge-case tests for standalone HTML report generation."""

from __future__ import annotations

import asyncio
import random
import re
import shutil
import subprocess
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

import pytest

import dalil
import dalil.report as report_mod
from dalil.complexity import ComplexityResult
from dalil.exceptions import DalilError, ReportError
from dalil.flowchart import Edge, FlowGraph, Node
from dalil.latex import to_latex
from dalil.report import generate_report
from dalil.tracer import ExecutionHistory, LineEvent
from tests import samples

_PAYLOADS = [
    "<script>alert('xss')</script>",
    "</script><script>alert(1)</script>",
    '<img src=x onerror="alert(1)">',
    '<svg onload="alert(1)"></svg>',
    '" autofocus onfocus="alert(1)" x="',
    "' onclick='alert(1)",
    '<a href="javascript:alert(1)">click</a>',
    '<iframe srcdoc="<script>alert(1)</script>"></iframe>',
    "<style>body{display:none}</style>",
    "<object data='evil.swf'></object>",
    "<math><mtext><img src=x onerror=alert(1)></mtext></math>",
    "<!-- <script>alert(1)</script> -->",
]

_FORBIDDEN_TAGS = {
    "script",
    "img",
    "a",
    "iframe",
    "frame",
    "frameset",
    "link",
    "object",
    "embed",
    "form",
    "input",
    "button",
    "select",
    "textarea",
    "video",
    "audio",
    "source",
    "base",
    "foreignobject",
    "use",
}


class _DomAuditor(HTMLParser):
    """Collect tags and attributes to verify no executable markup survives."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag.lower())
        for name, value in attrs:
            self.attrs.append((name.lower(), value))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _audit_html(markup: str) -> _DomAuditor:
    auditor = _DomAuditor()
    auditor.feed(markup)
    auditor.close()
    tag_set = set(auditor.tags)
    unexpected = tag_set & _FORBIDDEN_TAGS
    assert not unexpected, f"Unexpected tags: {unexpected}"
    for name, value in auditor.attrs:
        assert not name.startswith("on"), f"Event handler attribute: {name}"
        assert name not in {"src", "href", "xlink:href", "srcdoc", "data"}, name
        assert name != "style", "Inline style attribute found"
        if value is not None:
            assert not value.strip().lower().startswith("javascript:"), value
            assert "expression(" not in value.lower()
    return auditor


class _BrokenRepr:
    def __repr__(self) -> str:
        raise RuntimeError("boom repr")

    def __str__(self) -> str:
        raise RuntimeError("boom str")


class _HtmlRepr:
    def __repr__(self) -> str:
        return "'<script>window.pwned=1</script>&\"\\n'"


class _NewlineRepr:
    def __repr__(self) -> str:
        return "line1\nline2\rx"


def test_xss_payloads_escaped_in_every_user_field(tmp_path: Path) -> None:
    for i, payload in enumerate(_PAYLOADS):
        path = tmp_path / f"xss_{i}.html"
        generate_report(
            ExecutionHistory(
                function=f"fn_{payload}",
                events=[
                    LineEvent(
                        lineno=1,
                        event=cast(Any, payload),
                        locals_snapshot={payload: payload},
                    )
                ],
            ),
            FlowGraph(
                nodes=[
                    Node(id=payload, label=payload, kind=payload),
                    Node(id="ok", label="safe", kind="statement"),
                ],
                edges=[
                    Edge(
                        source=payload,
                        target="ok",
                        label=payload,
                    )
                ],
            ),
            ComplexityResult(
                time=cast(Any, payload),
                space=cast(Any, payload),
                explanation=payload,
            ),
            str(path),
        )
        raw = path.read_text(encoding="utf-8")
        auditor = _audit_html(raw)
        assert "<script" not in raw.lower()
        assert "<style>body{display:none}" not in raw
        # Escaped forms appear: payload was rendered as text, not dropped.
        assert "&lt;" in raw or "&#" in raw
        assert "flowchart-svg" in raw
        assert len(auditor.tags) > 20


def test_xss_via_locals_values_and_instance_repr(tmp_path: Path) -> None:
    class Box:
        def __repr__(self) -> str:
            return '<script>alert("box")</script>'

    history = ExecutionHistory(
        function="Box.<locals>.method",
        events=[
            LineEvent(
                lineno=5,
                event="line",
                locals_snapshot={
                    "box": Box(),
                    "html_repr": _HtmlRepr(),
                    "plain": ["<script>", {"k": "<img src=x onerror=1>"}],
                },
            )
        ],
    )
    path = tmp_path / "locals.html"
    generate_report(history, FlowGraph(), ComplexityResult(), str(path))
    raw = path.read_text(encoding="utf-8")
    _audit_html(raw)
    assert "<script" not in raw.lower()
    assert "&lt;script&gt;" in raw
    assert "window.pwned=1" in raw and "<script>window.pwned" not in raw


def test_locals_with_broken_repr_str_control_chars_and_truncation(
    tmp_path: Path,
) -> None:
    huge = "A" * 50_000
    history = ExecutionHistory(
        function="f",
        events=[
            LineEvent(
                lineno=1,
                event="line",
                locals_snapshot=cast(
                    dict[str, object],
                    {
                        123: "numeric-key",
                        _BrokenRepr(): _BrokenRepr(),
                        "raw_newline": _NewlineRepr(),
                        "huge": huge,
                        "multiline": "a\nb\rc",
                    },
                ),
            )
        ],
    )
    path = tmp_path / "locals_edge.html"
    generate_report(history, FlowGraph(), ComplexityResult(), str(path))
    raw = path.read_text(encoding="utf-8")
    assert "unrepresentable _BrokenRepr" in raw
    assert "numeric-key" in raw
    assert "line1 line2 x" in raw
    assert r"a\nb\rc" in raw
    assert "A" * 50_000 not in raw
    assert "..." in raw


def test_empty_history_and_empty_graph(tmp_path: Path) -> None:
    path = tmp_path / "empty.html"
    result = generate_report(
        ExecutionHistory(), FlowGraph(), ComplexityResult(), str(path)
    )
    assert result == str(path)
    raw = path.read_text(encoding="utf-8")
    assert "No execution events recorded." in raw
    assert "No flowchart nodes available." in raw
    assert "ms span" not in raw
    _audit_html(raw)


def test_duration_ms_handles_bad_or_unordered_timestamps(tmp_path: Path) -> None:
    hist = ExecutionHistory(
        function="t",
        events=[
            LineEvent(lineno=1, event="line", timestamp=10.0),
            LineEvent(lineno=2, event="return", timestamp=9.0),
        ],
    )
    path = tmp_path / "dur_rev.html"
    generate_report(hist, FlowGraph(), ComplexityResult(), str(path))
    assert "0.0 ms span" in path.read_text(encoding="utf-8")

    for index, (t0, t1) in enumerate(
        [(float("nan"), 12.0), (1.0, float("inf")), (cast(Any, "bad"), 2.0)]
    ):
        bad_hist = ExecutionHistory(
            function="t",
            events=[
                LineEvent(lineno=1, event="line", timestamp=t0),
                LineEvent(lineno=2, event="return", timestamp=t1),
            ],
        )
        bad_path = tmp_path / f"dur_bad_{index}.html"
        generate_report(bad_hist, FlowGraph(), ComplexityResult(), str(bad_path))
        assert "ms span" not in bad_path.read_text(encoding="utf-8")


def test_graph_cycles_self_loops_dangling_and_duplicate_ids(tmp_path: Path) -> None:
    nodes = [
        Node(id="a", label="start", kind="entry"),
        Node(id="b", label="x <= 10", kind="decision"),
        Node(id="b", label="duplicate id ignored", kind="statement"),
        Node(id="c", label="", kind="statement"),
        Node(id="d", label="line1\nline2 & <tag> " + "word " * 80, kind="exit"),
        Node(id='q" onload="alert(1)', label="weird kind", kind='x" onclick="evil()'),
    ]
    edges = [
        Edge(source="a", target="b"),
        Edge(source="b", target="b", label="self <loop>"),
        Edge(source="b", target="c", label="yes"),
        Edge(source="c", target="b", label="back"),
        Edge(source="c", target="d"),
        Edge(source="d", target="a"),
        Edge(source="missing1", target="missing2", label="dangling"),
        Edge(source="a", target="missing3", label="half dangling"),
    ]
    graph = FlowGraph(nodes=nodes, edges=edges)
    path = tmp_path / "graph_edge.html"
    generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
    raw = path.read_text(encoding="utf-8")
    auditor = _audit_html(raw)

    ids = re.findall(r'\bid="([^"]+)"', raw)
    assert len(ids) == len(set(ids)), "Duplicate DOM ids found"
    assert "dalil-node-0" in ids
    assert "dalil-node-4" in ids
    assert "dalil-node-5" not in ids
    assert "missing1" in raw  # shown in escaped edge table
    assert 'onclick="evil()"' not in raw
    assert 'onload="alert(1)"' not in raw
    assert "statement" in auditor.tags or "table" in auditor.tags


def test_missing_template_directory_raises_report_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_mod, "default_template_dir", tmp_path / "does-not-exist")
    out = tmp_path / "never.html"
    with pytest.raises(ReportError) as exc_info:
        generate_report(ExecutionHistory(), FlowGraph(), ComplexityResult(), str(out))
    assert isinstance(exc_info.value, DalilError)
    assert exc_info.value.cause is not None
    assert not out.exists()


def test_broken_template_syntax_raises_report_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template_dir = tmp_path / "templates"
    template_dir.mkdir()
    (template_dir / "report.html.j2").write_text(
        "{{ broken syntax {{", encoding="utf-8"
    )
    monkeypatch.setattr(report_mod, "default_template_dir", template_dir)
    with pytest.raises(ReportError) as exc_info:
        generate_report(
            ExecutionHistory(),
            FlowGraph(),
            ComplexityResult(),
            str(tmp_path / "broken.html"),
        )
    assert exc_info.value.cause is not None


def test_template_runtime_error_raises_report_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template_dir = tmp_path / "templates_rt"
    template_dir.mkdir()
    (template_dir / "report.html.j2").write_text(
        "{{ missing_var.attr }}", encoding="utf-8"
    )
    monkeypatch.setattr(report_mod, "default_template_dir", template_dir)
    with pytest.raises(ReportError):
        generate_report(
            ExecutionHistory(),
            FlowGraph(),
            ComplexityResult(),
            str(tmp_path / "rt.html"),
        )


def test_unwritable_paths_raise_report_error(tmp_path: Path) -> None:
    with pytest.raises(ReportError) as exc_dir:
        generate_report(
            ExecutionHistory(), FlowGraph(), ComplexityResult(), str(tmp_path)
        )
    assert isinstance(exc_dir.value.cause, OSError)

    blocker = tmp_path / "blocker.txt"
    blocker.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ReportError) as exc_file:
        generate_report(
            ExecutionHistory(),
            FlowGraph(),
            ComplexityResult(),
            str(blocker / "sub" / "report.html"),
        )
    assert isinstance(exc_file.value, DalilError)


def test_unicode_and_lone_surrogates_do_not_crash(tmp_path: Path) -> None:
    path = tmp_path / "unicode.html"
    generate_report(
        ExecutionHistory(
            function="café_λ_🚀",
            events=[
                LineEvent(
                    lineno=1,
                    event="line",
                    locals_snapshot={"name": "Zoë 🚀", "bad": "\ud800"},
                )
            ],
        ),
        FlowGraph(nodes=[Node(id="n0", label="λ ≤ 3 & α ≥ 1", kind="decision")]),
        ComplexityResult(time="O(n)", space="O(1)", explanation="λ 🚀"),
        str(path),
    )
    raw = path.read_text(encoding="utf-8")
    assert "café_λ_🚀" in raw
    assert "Zoë 🚀" in raw
    assert "λ ≤ 3 &amp; α ≥ 1" in raw


def test_traced_function_report_preserves_behavior_return_and_exceptions(
    tmp_path: Path,
) -> None:
    previous_trace = sys.gettrace()

    @dalil.trace
    def may_fail(x: int) -> int:
        if x < 0:
            raise ValueError(f"negative: {x} < 0")
        return x * 2

    assert may_fail(3) == 6
    ok_path = tmp_path / "ok.html"
    assert may_fail.report(str(ok_path)) == str(ok_path)
    assert "ok.html" in ok_path.name
    assert "return" in ok_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="negative: -5 < 0"):
        may_fail(-5)
    err_path = tmp_path / "err.html"
    may_fail.report(str(err_path))
    err_html = err_path.read_text(encoding="utf-8")
    _audit_html(err_html)
    assert "event-exception" in err_html
    assert ">exception</span>" in err_html
    assert ">x</code>" in err_html and "-5" in err_html

    # Before any call, report still works with empty history.
    @dalil.trace
    def never_called(x: int) -> int:
        return x + 1

    fresh = tmp_path / "fresh.html"
    never_called.report(str(fresh))
    assert "No execution events recorded." in fresh.read_text(encoding="utf-8")
    assert sys.gettrace() is previous_trace


def test_traced_generator_and_coroutine_reports(tmp_path: Path) -> None:
    @dalil.trace
    def gen(n: int) -> Any:
        yield from range(n)

    assert list(gen(4)) == [0, 1, 2, 3]
    gen_path = tmp_path / "gen.html"
    gen.report(str(gen_path))
    assert "yield" in gen_path.read_text(encoding="utf-8")

    @dalil.trace
    async def coro(x: int) -> int:
        return x + 10

    async def run() -> int:
        return await coro(5)

    assert asyncio.run(run()) == 15
    coro_path = tmp_path / "coro.html"
    coro.report(str(coro_path))
    assert "coro" in coro_path.read_text(encoding="utf-8")


def test_traced_method_locals_instance_is_escaped(tmp_path: Path) -> None:
    class Service:
        @dalil.trace
        def compute(self, value: int) -> int:
            return value + 1

    svc = Service()
    assert svc.compute(41) == 42
    path = tmp_path / "method.html"
    cast(Any, svc.compute).report(str(path))
    raw = path.read_text(encoding="utf-8")
    _audit_html(raw)
    assert "compute" in raw
    assert "self" in raw


def test_svg_shapes_same_layer_edges_and_long_edge_labels(tmp_path: Path) -> None:
    from dalil.report import _arrow_polygon

    graph = FlowGraph(
        nodes=[
            Node(id="e", label="fn", kind="entry"),
            Node(id="r", label="return value", kind="return"),
            Node(id="s", label="raise ValueError('bad')", kind="raise"),
        ],
        edges=[
            Edge(
                source="e",
                target="r",
                label="this is a very long edge label exceeding twenty-four chars",
            ),
            Edge(source="e", target="s", label="no"),
            Edge(source="r", target="s"),
            Edge(source="s", target="r"),
        ],
    )
    path = tmp_path / "shapes.html"
    generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
    raw = path.read_text(encoding="utf-8")
    assert "node-return" in raw
    assert "node-raise" in raw
    expected_label = graph.edges[0].label[:21] + "..."
    assert expected_label in raw
    assert _arrow_polygon(0.0, 0.0, 0.0, 0.0).count(",") == 3

    # Adjacent-row backward edge stays local to the gap between its rows.
    from dalil.report import _plan_routes, _planned_edge_svg, _PlannedEdge

    plan = _plan_routes(graph)
    r_idx = next(i for i in range(plan.count) if plan.labels[i] == "return value")
    s_idx = next(
        i for i in range(plan.count) if str(plan.labels[i]).startswith("raise ")
    )
    back_local = plan.planned_edges[3]
    assert all(
        y > plan.pos[r_idx][1] and y < plan.pos[s_idx][1]
        for _x, y in back_local.points[1:-1]
    )
    assert max(x for x, _y in back_local.points) < 200.0
    elems = _planned_edge_svg(
        _PlannedEdge(
            points=back_local.points,
            label="peer <edge>",
            label_x=back_local.label_x,
            label_y=back_local.label_y,
        )
    )
    joined = "".join(elems)
    assert "peer &lt;edge&gt;" in joined
    assert 'points="' in joined


def _sample_svg_path(d: str) -> list[tuple[float, float]]:
    tokens = re.findall(r"[MLQC]|-?\d+(?:\.\d+)?", d)
    points: list[tuple[float, float]] = []
    i = 0
    cur = (0.0, 0.0)
    while i < len(tokens):
        cmd = tokens[i]
        i += 1
        if cmd == "M":
            cur = (float(tokens[i]), float(tokens[i + 1]))
            i += 2
            points.append(cur)
        elif cmd == "L":
            nxt = (float(tokens[i]), float(tokens[i + 1]))
            i += 2
            for step in range(1, 21):
                t = step / 20.0
                points.append(
                    (cur[0] + (nxt[0] - cur[0]) * t, cur[1] + (nxt[1] - cur[1]) * t)
                )
            cur = nxt
        elif cmd == "Q":
            ctrl = (float(tokens[i]), float(tokens[i + 1]))
            nxt = (float(tokens[i + 2]), float(tokens[i + 3]))
            i += 4
            for step in range(1, 17):
                t = step / 16.0
                mt = 1.0 - t
                points.append(
                    (
                        mt**2 * cur[0] + 2 * mt * t * ctrl[0] + t**2 * nxt[0],
                        mt**2 * cur[1] + 2 * mt * t * ctrl[1] + t**2 * nxt[1],
                    )
                )
            cur = nxt
        elif cmd == "C":
            c1 = (float(tokens[i]), float(tokens[i + 1]))
            c2 = (float(tokens[i + 2]), float(tokens[i + 3]))
            nxt = (float(tokens[i + 4]), float(tokens[i + 5]))
            i += 6
            for step in range(1, 33):
                t = step / 32.0
                mt = 1.0 - t
                x = (
                    mt**3 * cur[0]
                    + 3 * mt**2 * t * c1[0]
                    + 3 * mt * t**2 * c2[0]
                    + t**3 * nxt[0]
                )
                y = (
                    mt**3 * cur[1]
                    + 3 * mt**2 * t * c1[1]
                    + 3 * mt * t**2 * c2[1]
                    + t**3 * nxt[1]
                )
                points.append((x, y))
            cur = nxt
        else:  # pragma: no cover - defensive
            raise AssertionError(f"Unexpected path command {cmd}")
    return points


def _point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _assert_edges_avoid_node_interiors(raw: str) -> None:
    import xml.etree.ElementTree as ET

    match = re.search(r"<svg\b.*?</svg>", raw, re.DOTALL)
    assert match is not None
    root = ET.fromstring(match.group(0))
    ns = ""  # no xmlns attribute, so tags have no namespace prefix
    shapes: list[tuple[str, object]] = []
    groups = [
        el for el in root.iter(f"{ns}g") if "flow-node" in el.attrib.get("class", "")
    ]
    assert groups
    for g in groups:
        shape = next(
            el
            for el in g
            if el.tag in ("rect", "polygon") and "node" in el.attrib.get("class", "")
        )
        if shape.tag == "rect":
            x = float(shape.attrib["x"]) + 1.5
            y = float(shape.attrib["y"]) + 1.5
            w = float(shape.attrib["width"]) - 3.0
            h = float(shape.attrib["height"]) - 3.0
            shapes.append(("rect", (x, y, x + w, y + h)))
        else:
            pts = []
            for pair in shape.attrib["points"].split():
                px, py = pair.split(",")
                pts.append((float(px), float(py)))
            # Shrink diamond slightly towards its centroid (margin ~2px).
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            shrunk = [(cx + (px - cx) * 0.94, cy + (py - cy) * 0.88) for px, py in pts]
            shapes.append(("poly", shrunk))

    paths = [el for el in root.iter(f"{ns}path") if el.attrib.get("class") == "edge"]
    assert paths
    for p in paths:
        for pt in _sample_svg_path(p.attrib["d"]):
            for kind, geom in shapes:
                if kind == "rect":
                    x0, y0, x1, y1 = cast(tuple[float, float, float, float], geom)
                    hit = x0 < pt[0] < x1 and y0 < pt[1] < y1
                else:
                    hit = _point_in_polygon(pt, cast(list[tuple[float, float]], geom))
                assert not hit, f"Edge {p.attrib['d']} crosses node interior at {pt}"


def test_loop_headers_stay_above_bodies_and_edges_avoid_nodes(
    tmp_path: Path,
) -> None:
    from dalil.flowchart import build_flowgraph

    @dalil.trace
    def binary_search(items: list[int], target: int) -> int:
        low, high = 0, len(items) - 1
        while low <= high:
            middle = (low + high) // 2
            if items[middle] == target:
                return middle
            if items[middle] < target:
                low = middle + 1
            else:
                high = middle - 1
        return -1

    graph = build_flowgraph(binary_search)
    path = tmp_path / "bs.html"
    generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
    _assert_edges_avoid_node_interiors(path.read_text(encoding="utf-8"))

    synthetic = FlowGraph(
        nodes=[
            Node(id="a", label="entry", kind="entry"),
            Node(id="b", label="cond", kind="decision"),
            Node(id="c", label="body 1", kind="statement"),
            Node(id="d", label="body 2", kind="statement"),
            Node(id="e", label="exit", kind="exit"),
            Node(id="f", label="other root", kind="statement"),
        ],
        edges=[
            Edge(source="a", target="b"),
            Edge(source="b", target="c", label="yes"),
            Edge(source="c", target="d"),
            Edge(source="d", target="b", label="loop"),
            Edge(source="b", target="e", label="no"),
            Edge(source="a", target="e", label="shortcut"),
            Edge(source="c", target="e", label="early"),
            Edge(source="f", target="d", label="join"),
            Edge(source="c", target="c", label="self"),
            Edge(source="d", target="c", label="same-ish"),
        ],
    )
    path2 = tmp_path / "synth.html"
    generate_report(ExecutionHistory(), synthetic, ComplexityResult(), str(path2))
    _assert_edges_avoid_node_interiors(path2.read_text(encoding="utf-8"))


def _structured_graphs() -> list[tuple[str, FlowGraph]]:
    """Build graphs covering cycles, diamonds, self-loops and malformed edges."""
    return [
        (
            "cycle",
            FlowGraph(
                nodes=[Node(id=str(i), label=f"n{i}") for i in range(4)],
                edges=[
                    Edge(source=str(i), target=str((i + 1) % 4), label="next")
                    for i in range(4)
                ],
            ),
        ),
        (
            "diamond",
            FlowGraph(
                nodes=[
                    Node(id="a", label="start", kind="entry"),
                    Node(id="b", label="left", kind="decision"),
                    Node(id="c", label="right", kind="decision"),
                    Node(id="d", label="join", kind="exit"),
                ],
                edges=[
                    Edge(source="a", target="b"),
                    Edge(source="a", target="c"),
                    Edge(source="b", target="d", label="yes"),
                    Edge(source="c", target="d", label="no"),
                    Edge(source="d", target="a", label="loop"),
                ],
            ),
        ),
        (
            "decision_self_loop",
            FlowGraph(
                nodes=[
                    Node(id="a", label="check", kind="decision"),
                    Node(id="b", label="body", kind="statement"),
                ],
                edges=[
                    Edge(source="a", target="a", label="again"),
                    Edge(source="a", target="b", label="yes"),
                    Edge(source="b", target="a", label="repeat"),
                ],
            ),
        ),
        (
            "duplicate_and_dangling",
            FlowGraph(
                nodes=[
                    Node(id="a", label="first"),
                    Node(id="a", label="duplicate"),
                    Node(id="b", label="second", kind="return"),
                ],
                edges=[
                    Edge(source="a", target="b"),
                    Edge(source="unknown", target="a"),
                    Edge(source="b", target="missing"),
                    Edge(source="a", target="a", label="self"),
                ],
            ),
        ),
    ]


@pytest.mark.parametrize(("name", "graph"), _structured_graphs())
def test_structured_graphs_route_without_overlap_or_node_hits(
    name: str, graph: FlowGraph, tmp_path: Path
) -> None:
    plan = report_mod._plan_routes(graph)
    assert (
        report_mod._count_route_conflicts([edge.points for edge in plan.planned_edges])
        == 0
    )
    path = tmp_path / f"{name}.html"
    generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
    _assert_edges_avoid_node_interiors(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "sample",
    [getattr(samples, name) for name in ("binary_search", "bubble_sort")],
)
def test_sample_functions_route_without_edge_overlaps(
    sample: object, tmp_path: Path
) -> None:
    from dalil.flowchart import build_flowgraph

    graph = build_flowgraph(sample)  # type: ignore[arg-type]
    plan = report_mod._plan_routes(graph)
    assert (
        report_mod._count_route_conflicts([edge.points for edge in plan.planned_edges])
        == 0
    )
    path = tmp_path / f"{getattr(sample, '__name__', 'sample')}.html"
    generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
    _assert_edges_avoid_node_interiors(path.read_text(encoding="utf-8"))


def test_random_graphs_never_route_through_node_interiors(tmp_path: Path) -> None:
    rng = random.Random(7)
    for trial in range(12):
        count = rng.randint(3, 6)
        nodes = [
            Node(
                id=f"n{i}",
                label=f"v{i}",
                kind="decision" if i % 3 == 0 else "statement",
            )
            for i in range(count)
        ]
        pairs = [(i, j) for i in range(count) for j in range(count)]
        chosen = rng.sample(pairs, rng.randint(count, min(10, len(pairs))))
        graph = FlowGraph(
            nodes=nodes,
            edges=[
                Edge(source=f"n{u}", target=f"n{v}", label=f"e{idx}")
                for idx, (u, v) in enumerate(chosen)
            ],
        )
        path = tmp_path / f"random{trial}.html"
        generate_report(ExecutionHistory(), graph, ComplexityResult(), str(path))
        _assert_edges_avoid_node_interiors(path.read_text(encoding="utf-8"))


def test_report_includes_ready_to_paste_latex_sources(tmp_path: Path) -> None:
    traced = dalil.trace(samples.fibonacci)
    assert traced(5) == 5
    path = tmp_path / "latex.html"
    traced.report(str(path))
    raw = path.read_text(encoding="utf-8")
    _audit_html(raw)
    assert 'id="latex"' in raw
    assert 'data-style="algorithm2e"' in raw
    assert 'data-style="algorithmicx"' in raw
    assert r"\usepackage[ruled,vlined]{algorithm2e}" in raw
    assert r"\usepackage{algpseudocode}" in raw
    for style in ("algorithm2e", "algorithmicx"):
        assert to_latex(samples.fibonacci, style=style) in unescape(raw)
    documents = re.findall(
        r'<pre class="latex-source latex-document"><code>(.*?)</code></pre>',
        raw,
        re.DOTALL,
    )
    assert len(documents) == 2
    if shutil.which("pdflatex") is not None:
        for idx, document in enumerate(documents):
            (tmp_path / f"report{idx}.tex").write_text(
                unescape(document), encoding="utf-8"
            )
            completed = subprocess.run(
                [
                    "pdflatex",
                    "-interaction=nonstopmode",
                    "--disable-installer",
                    f"report{idx}.tex",
                ],
                cwd=tmp_path,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert completed.returncode == 0, completed.stdout[-1500:]
            assert (tmp_path / f"report{idx}.pdf").is_file()


def test_report_escapes_latex_source_and_omits_failed_styles(tmp_path: Path) -> None:
    payload = "</pre><script>alert(1)</script>"
    path = tmp_path / "xss_latex.html"
    generate_report(
        ExecutionHistory(function="f"),
        FlowGraph(nodes=[Node(id="n0", label="n", kind="statement")]),
        ComplexityResult(),
        str(path),
        latex={"algorithm2e": payload, "algorithmicx": ""},
    )
    raw = path.read_text(encoding="utf-8")
    _audit_html(raw)
    assert 'data-style="algorithm2e"' in raw
    assert 'data-style="algorithmicx"' not in raw
    assert "&lt;/pre&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in raw
    assert "<script" not in raw.lower()
