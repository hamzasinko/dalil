"""Nominal tests for the standalone HTML report layer."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given
from hypothesis import strategies as st

import dalil
from dalil.complexity import ComplexityResult, estimate
from dalil.flowchart import Edge, FlowGraph, Node
from dalil.report import (
    _latex_blocks,
    _make_environment,
    default_template_dir,
    generate_report,
)
from dalil.tracer import ExecutionHistory, LineEvent
from tests import samples


def _sample_models() -> tuple[ExecutionHistory, FlowGraph, ComplexityResult]:
    history = ExecutionHistory(
        function="fibonacci",
        events=[
            LineEvent(lineno=2, event="call", locals_snapshot={"n": 3}, timestamp=10.0),
            LineEvent(
                lineno=3, event="line", locals_snapshot={"n": 3}, timestamp=10.002
            ),
            LineEvent(
                lineno=4, event="return", locals_snapshot={"n": 1}, timestamp=10.005
            ),
        ],
    )
    graph = FlowGraph(
        nodes=[
            Node(id="n0", label="fibonacci", kind="entry"),
            Node(id="n1", label="n < 2", kind="decision"),
            Node(id="n2", label="return n", kind="return"),
        ],
        edges=[
            Edge(source="n0", target="n1"),
            Edge(source="n1", target="n2", label="yes"),
            Edge(source="n1", target="n0", label="no"),
        ],
    )
    complexity = ComplexityResult(
        time="O(2^n)", space="O(n)", explanation="Naive recursion on n."
    )
    return history, graph, complexity


def test_default_template_dir_points_next_to_module() -> None:
    assert default_template_dir == Path(__file__).parents[3] / (
        "src/dalil/report/templates"
    )


def test_bundled_template_exists() -> None:
    assert (default_template_dir / "report.html.j2").is_file()


def test_bundled_template_renders_with_sample_models() -> None:
    env = _make_environment()
    template = env.get_template("report.html.j2")
    history, graph, complexity = _sample_models()

    html = template.render(history=history, graph=graph, complexity=complexity)

    assert html.startswith("<!DOCTYPE html>")
    assert "fibonacci" in html
    assert "O(2^n)" in html
    assert "return n" in html
    assert "n" in html and "3" in html


def test_generate_report_writes_the_file(tmp_path: Path) -> None:
    path = tmp_path / "report.html"
    result = generate_report(
        ExecutionHistory(function="f"),
        FlowGraph(),
        ComplexityResult(),
        str(path),
    )
    assert result == str(path)
    assert path.is_file()
    assert "f" in path.read_text(encoding="utf-8")


def test_generate_report_uses_the_bundled_template(tmp_path: Path) -> None:
    path = tmp_path / "report.html"
    generate_report(
        ExecutionHistory(function="fibonacci"),
        FlowGraph(),
        ComplexityResult(),
        str(path),
    )
    html = path.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert "Dalil report" in html


def test_generate_report_creates_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "deeper" / "report.html"
    result = generate_report(
        ExecutionHistory(function="nested"),
        FlowGraph(),
        ComplexityResult(),
        str(target),
    )
    assert result == str(target)
    assert target.is_file()


def test_generate_report_is_standalone_without_external_resources(
    tmp_path: Path,
) -> None:
    path = tmp_path / "standalone.html"
    generate_report(*_sample_models(), str(path))
    html = path.read_text(encoding="utf-8")

    assert "<style>" in html and "</style>" in html
    assert "<svg" in html and "</svg>" in html
    assert "Content-Security-Policy" in html
    for forbidden in (
        "<link",
        "<script",
        "<img",
        "<iframe",
        ' src="',
        " href=",
        "http://",
        "https://",
        "url(",
        "@import",
        "<!--",
    ):
        assert forbidden not in html


def test_generate_report_renders_trace_graph_and_complexity_together(
    tmp_path: Path,
) -> None:
    @dalil.trace
    def search(items: list[int], target: int) -> int:
        for index, value in enumerate(items):
            if value == target:
                return index
        return -1

    assert search([10, 20, 30], 20) == 1
    assert search([10, 20, 30], 99) == -1

    path = tmp_path / "search.html"
    assert search.report(str(path)) == str(path)
    html = path.read_text(encoding="utf-8")

    assert search.history.events
    assert f"{len(search.history.events)} event(s)" in html
    complexity = estimate(search)
    assert complexity.time in html
    assert complexity.space in html
    assert "flowchart-svg" in html
    assert "decision" in html
    assert "Execution history" in html
    assert "event-return" in html
    assert "event-line" in html or "event-call" in html
    assert ">target</code>" in html
    assert ">items</code>" in html
    assert "digraph flowchart {" in html


def test_generate_report_assembles_models_from_layers(tmp_path: Path) -> None:
    history, graph, complexity = _sample_models()
    path = tmp_path / "manual.html"
    result = generate_report(history, graph, complexity, str(path))
    assert result == str(path)
    html = path.read_text(encoding="utf-8")
    assert "Naive recursion on n." in html
    assert "O(2^n)" in html
    assert "O(n)" in html
    assert "n &lt; 2" in html
    assert "5.0 ms span" in html
    assert 'd="M ' in html


def test_generate_report_does_not_mutate_models(tmp_path: Path) -> None:
    history, graph, complexity = _sample_models()
    nodes_before = list(graph.nodes)
    edges_before = list(graph.edges)
    events_before = list(history.events)
    generate_report(history, graph, complexity, str(tmp_path / "r.html"))
    assert graph.nodes == nodes_before
    assert graph.edges == edges_before
    assert history.events == events_before
    assert samples.fibonacci(5) == 5


@pytest.mark.parametrize(
    ("seed", "escaped"),
    [
        ("<script>alert(1)</script>", "&lt;script&gt;"),
        ("'; & \" <b>bold</b>", "&lt;b&gt;bold&lt;/b&gt;"),
    ],
)
def test_report_template_explicit_escape_works_without_autoescape(
    tmp_path: Path, seed: str, escaped: str
) -> None:
    # Even if someone renders the bundled template without autoescape, |e holds.
    env = _make_environment()
    env.autoescape = False
    template = env.get_template("report.html.j2")
    html = template.render(
        history=ExecutionHistory(
            function=seed,
            events=[
                LineEvent(
                    lineno=1,
                    event="line",
                    locals_snapshot={seed: seed},
                )
            ],
        ),
        graph=FlowGraph(nodes=[Node(id=seed, label=seed, kind="statement")]),
        complexity=ComplexityResult(explanation=seed),
    )
    assert "<script>" not in html
    assert "<b>bold</b>" not in html
    assert escaped in html


def test_latex_blocks_builds_ready_to_paste_source_and_document() -> None:
    assert _latex_blocks(None) == []
    assert _latex_blocks({}) == []
    assert _latex_blocks({"unknown": r"\begin{algorithm}\end{algorithm}"}) == []

    blocks = _latex_blocks(
        {
            "algorithm2e": r"\begin{algorithm}\Return{1}\end{algorithm}",
            "algorithmicx": r"\begin{algorithmic}\State x\End{algorithmic}",
        }
    )
    assert [block["key"] for block in blocks] == ["algorithm2e", "algorithmicx"]
    for block in blocks:
        assert block["preamble"] in block["document"]
        assert block["source"] in block["document"]
        assert r"\documentclass{article}" in block["document"]
        assert r"\begin{document}" in block["document"]
        assert r"\end{document}" in block["document"]
    assert "algorithm2e" in blocks[0]["preamble"]
    assert "algpseudocode" in blocks[1]["preamble"]


def test_generate_report_includes_latex_when_provided(tmp_path: Path) -> None:
    history, graph, complexity = _sample_models()
    path = tmp_path / "with_latex.html"
    generate_report(
        history,
        graph,
        complexity,
        str(path),
        latex={
            "algorithm2e": r"\begin{algorithm}\Return{1}\end{algorithm}",
            "algorithmicx": "",
        },
    )
    html = path.read_text(encoding="utf-8")
    assert 'id="latex"' in html
    assert 'data-style="algorithm2e"' in html
    assert 'data-style="algorithmicx"' not in html
    assert r"\Return{1}" in html


@given(payload=st.text())
def test_report_never_emits_script_tags_for_any_text(payload: str) -> None:
    with TemporaryDirectory() as tmp_dir:
        path = Path(tmp_dir) / "prop.html"
        generate_report(
            ExecutionHistory(
                function=payload,
                events=[
                    LineEvent(
                        lineno=1, event="line", locals_snapshot={payload: payload}
                    )
                ],
            ),
            FlowGraph(
                nodes=[Node(id=payload, label=payload, kind="statement")],
                edges=[Edge(source=payload, target=payload, label=payload)],
            ),
            ComplexityResult(explanation=payload),
            str(path),
        )
        html = path.read_text(encoding="utf-8")
    assert "<script" not in html.lower()
