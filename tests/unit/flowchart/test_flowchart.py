"""Nominal tests for the flowchart public API: models and renderers."""

import sys
import types
from dataclasses import FrozenInstanceError

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dalil.exceptions import FlowchartError
from dalil.flowchart import (
    Edge,
    FlowGraph,
    Node,
    build_flowgraph,
    to_dot,
    to_mermaid,
    to_svg,
)
from tests import samples


def _sample_graph() -> FlowGraph:
    return FlowGraph(
        nodes=[
            Node(id="n0", label="demo", kind="entry"),
            Node(id="n1", label="x > 0", kind="decision"),
            Node(id="n2", label="return -x", kind="return"),
            Node(id="n3", label="exit", kind="exit"),
        ],
        edges=[
            Edge(source="n0", target="n1"),
            Edge(source="n1", target="n2", label="yes"),
            Edge(source="n1", target="n3", label="no"),
        ],
    )


def test_node_creation_and_equality() -> None:
    first = Node(id="n1", label="return x", kind="exit")
    second = Node(id="n1", label="return x", kind="exit")
    assert first == second
    assert first.id == "n1"
    assert first.label == "return x"
    assert first.kind == "exit"


def test_node_default_kind_is_statement() -> None:
    assert Node(id="n1", label="x = 1").kind == "statement"


def test_node_is_frozen() -> None:
    node = Node(id="n1", label="x = 1")
    with pytest.raises(FrozenInstanceError):
        node.label = "y = 2"  # type: ignore[misc]


def test_edge_creation_and_equality() -> None:
    first = Edge(source="n1", target="n2", label="yes")
    second = Edge(source="n1", target="n2", label="yes")
    assert first == second
    assert first.label == "yes"


def test_edge_default_label_is_empty() -> None:
    assert Edge(source="n1", target="n2").label == ""


def test_edge_is_frozen() -> None:
    edge = Edge(source="n1", target="n2")
    with pytest.raises(FrozenInstanceError):
        edge.source = "n9"  # type: ignore[misc]


def test_flow_graph_starts_empty() -> None:
    graph = FlowGraph()
    assert graph.nodes == []
    assert graph.edges == []


def test_flow_graph_instances_do_not_share_lists() -> None:
    first = FlowGraph()
    second = FlowGraph()
    first.nodes.append(Node(id="n1", label="entry", kind="entry"))
    assert second.nodes == []


def test_flow_graph_collects_nodes_and_edges() -> None:
    node = Node(id="n1", label="entry", kind="entry")
    graph = FlowGraph(nodes=[node], edges=[Edge(source="n1", target="n2", label="yes")])
    assert graph.nodes == [node]
    assert graph.edges[0].label == "yes"


def test_build_flowgraph_returns_graph() -> None:
    graph = build_flowgraph(samples.fibonacci)
    assert isinstance(graph, FlowGraph)
    assert graph.nodes


def test_to_dot_renders_nodes_and_edges() -> None:
    expected = "\n".join(
        [
            "digraph flowchart {",
            "  rankdir=TB;",
            '  "n0" [label="demo", shape=oval];',
            '  "n1" [label="x > 0", shape=diamond];',
            '  "n2" [label="return -x", shape=box];',
            '  "n3" [label="exit", shape=oval];',
            '  "n0" -> "n1";',
            '  "n1" -> "n2" [label="yes"];',
            '  "n1" -> "n3" [label="no"];',
            "}",
            "",
        ]
    )
    assert to_dot(_sample_graph()) == expected


def test_to_mermaid_renders_nodes_and_edges() -> None:
    expected = "\n".join(
        [
            "flowchart TD",
            '  n0(["demo"])',
            '  n1{"x > 0"}',
            '  n2["return -x"]',
            '  n3(["exit"])',
            "  n0 --> n1",
            "  n1 -->|yes| n2",
            "  n1 -->|no| n3",
            "",
        ]
    )
    assert to_mermaid(_sample_graph()) == expected


def test_to_dot_empty_graph_is_valid() -> None:
    assert to_dot(FlowGraph()) == "digraph flowchart {\n  rankdir=TB;\n}\n"


def test_to_mermaid_empty_graph_is_valid() -> None:
    assert to_mermaid(FlowGraph()) == "flowchart TD\n"


def test_to_svg_without_graphviz_raises_flowchart_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "graphviz", None)
    with pytest.raises(FlowchartError, match="graphviz"):
        to_svg(_sample_graph())


def test_to_svg_returns_svg_from_graphviz(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, str]] = []

    class FakeSource:
        def __init__(self, source: str) -> None:
            calls.append({"source": source})

        def pipe(self, format: str, encoding: str) -> str:
            calls[-1]["format"] = format
            calls[-1]["encoding"] = encoding
            return "<svg>demo</svg>"

    fake_module = types.ModuleType("graphviz")
    setattr(fake_module, "Source", FakeSource)  # noqa: B010
    monkeypatch.setitem(sys.modules, "graphviz", fake_module)

    graph = _sample_graph()
    assert to_svg(graph) == "<svg>demo</svg>"
    assert calls == [{"source": to_dot(graph), "format": "svg", "encoding": "utf-8"}]


def test_to_svg_render_failure_raises_flowchart_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenSource:
        def __init__(self, source: str) -> None:
            self.source = source

        def pipe(self, format: str, encoding: str) -> str:
            raise RuntimeError("ExecutableNotFound: dot")

    fake_module = types.ModuleType("graphviz")
    setattr(fake_module, "Source", BrokenSource)  # noqa: B010
    monkeypatch.setitem(sys.modules, "graphviz", fake_module)

    with pytest.raises(FlowchartError, match="SVG rendering failed") as excinfo:
        to_svg(_sample_graph())
    assert isinstance(excinfo.value.cause, RuntimeError)


@given(st.integers(min_value=0, max_value=100), st.text(max_size=20))
def test_node_roundtrips_through_equality(node_id: int, label: str) -> None:
    node = Node(id=f"n{node_id}", label=label)
    assert Node(id=f"n{node_id}", label=label) == node


def test_build_flowgraph_has_entry_and_exit() -> None:
    graph = build_flowgraph(samples.fibonacci)
    kinds = {node.kind for node in graph.nodes}
    assert "entry" in kinds
    assert "exit" in kinds


def test_build_flowgraph_links_decision_branches() -> None:
    graph = build_flowgraph(samples.fibonacci)
    labels = {edge.label for edge in graph.edges}
    assert {"yes", "no"} <= labels


def test_to_dot_emits_digraph() -> None:
    assert to_dot(build_flowgraph(samples.fibonacci)).startswith("digraph")


def test_to_mermaid_emits_flowchart() -> None:
    assert to_mermaid(build_flowgraph(samples.fibonacci)).startswith("flowchart")
