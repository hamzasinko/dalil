"""Edge-case tests for flowchart graph construction and rendering."""

from __future__ import annotations

import shutil

import pytest
from hypothesis import given, settings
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


def _empty() -> None:
    return None


def _only_pass() -> None:
    pass


def _docstring_only() -> None:
    """Only a docstring."""


def _if_else(x: int) -> int:
    if x > 0:
        return 1
    else:
        return -1


def _if_no_else(x: int) -> int:
    if x > 0:
        return 1
    return 0


def _while_loop(n: int) -> int:
    i = 0
    while i < n:
        i += 1
    return i


def _for_loop(items: list[int]) -> int:
    total = 0
    for item in items:
        total += item
    return total


def _try_except() -> int:
    try:
        return 1
    except ValueError:
        return 0


def _try_except_finally() -> int:
    try:
        value = 1
    except ValueError:
        value = 0
    finally:
        value = value + 0
    return value


def _nested() -> int:
    def inner(x: int) -> int:
        if x:
            return x
        return 0

    return inner(1)


async def _async_fn(x: int) -> int:
    if x:
        return x
    return 0


def _with_break(items: list[int]) -> int:
    last = -1
    for i in items:
        if i == 2:
            break
        if i == 0:
            continue
        last = i
    return last


def _while_else() -> int:
    i = 0
    while i < 2:
        i += 1
    else:
        i = i + 10
    return i


def _with_stmt(path: str) -> int:
    with open(path):
        return 1


def _raise_err() -> None:
    raise ValueError("boom")


def _try_else() -> int:
    try:
        value = 1
    except ValueError:
        value = 2
    else:
        value = value + 1
    return value


def _for_else_break(items: list[int]) -> int:
    for item in items:
        if item == 1:
            break
    else:
        return 0
    return 1


def _while_break() -> int:
    i = 0
    while i < 10:
        break
    return i


def _assert_invariants(graph: FlowGraph) -> None:
    node_ids = [node.id for node in graph.nodes]
    assert len(node_ids) == len(set(node_ids))
    assert sum(node.kind == "entry" for node in graph.nodes) == 1
    assert sum(node.kind == "exit" for node in graph.nodes) == 1
    known = set(node_ids)
    for edge in graph.edges:
        assert edge.source in known
        assert edge.target in known


def test_empty_function_has_entry_and_exit() -> None:
    graph = build_flowgraph(_empty)
    _assert_invariants(graph)
    assert sum(node.kind == "entry" for node in graph.nodes) == 1
    assert sum(node.kind == "exit" for node in graph.nodes) == 1


def test_pass_function_builds_graph() -> None:
    graph = build_flowgraph(_only_pass)
    _assert_invariants(graph)
    assert any(node.label == "pass" for node in graph.nodes)


def test_docstring_only_function_builds_graph() -> None:
    graph = build_flowgraph(_docstring_only)
    _assert_invariants(graph)
    assert len(graph.nodes) == 2


def test_if_else_has_yes_and_no_edges() -> None:
    graph = build_flowgraph(_if_else)
    _assert_invariants(graph)
    assert {"yes", "no"} <= {edge.label for edge in graph.edges}


def test_if_no_else_has_yes_and_no_edges() -> None:
    graph = build_flowgraph(_if_no_else)
    _assert_invariants(graph)
    assert {"yes", "no"} <= {edge.label for edge in graph.edges}


def test_while_loop_has_back_edge() -> None:
    graph = build_flowgraph(_while_loop)
    _assert_invariants(graph)
    decision_ids = {node.id for node in graph.nodes if node.kind == "decision"}
    assert any(edge.target in decision_ids for edge in graph.edges)


def test_for_loop_produces_decision_node() -> None:
    graph = build_flowgraph(_for_loop)
    _assert_invariants(graph)
    assert any(node.kind == "decision" for node in graph.nodes)


def test_try_except_builds_error_path() -> None:
    graph = build_flowgraph(_try_except)
    _assert_invariants(graph)
    assert "error" in {edge.label for edge in graph.edges}


def test_try_except_finally_builds_graph() -> None:
    graph = build_flowgraph(_try_except_finally)
    _assert_invariants(graph)
    assert any(node.label == "finally" for node in graph.nodes)


def test_nested_function_builds_inner_graph() -> None:
    graph = build_flowgraph(_nested)
    _assert_invariants(graph)


def test_async_function_builds_graph() -> None:
    graph = build_flowgraph(_async_fn)
    _assert_invariants(graph)


def test_lambda_builds_minimal_graph() -> None:
    graph = build_flowgraph(lambda x: x + 1)
    _assert_invariants(graph)


def test_break_and_continue_build_graph() -> None:
    graph = build_flowgraph(_with_break)
    _assert_invariants(graph)
    labels = [node.label for node in graph.nodes]
    assert "break" in labels
    assert "continue" in labels


def test_while_else_builds_graph() -> None:
    graph = build_flowgraph(_while_else)
    _assert_invariants(graph)


def test_with_statement_builds_graph() -> None:
    graph = build_flowgraph(_with_stmt)
    _assert_invariants(graph)
    assert any("with" in node.label for node in graph.nodes)


def test_raise_builds_graph() -> None:
    graph = build_flowgraph(_raise_err)
    _assert_invariants(graph)
    assert any(node.kind == "raise" for node in graph.nodes)


def test_missing_source_raises_flowchart_error() -> None:
    with pytest.raises(FlowchartError, match="source code is not available"):
        build_flowgraph(len)


def test_try_else_builds_graph() -> None:
    graph = build_flowgraph(_try_else)
    _assert_invariants(graph)


def test_for_else_with_break_builds_graph() -> None:
    graph = build_flowgraph(_for_else_break)
    _assert_invariants(graph)
    assert any(node.label == "break" for node in graph.nodes)


def test_while_break_builds_graph() -> None:
    graph = build_flowgraph(_while_break)
    _assert_invariants(graph)
    assert any(node.label == "break" for node in graph.nodes)


def test_graph_is_deterministic() -> None:
    first = build_flowgraph(_if_else)
    second = build_flowgraph(_if_else)
    assert [(n.id, n.label, n.kind) for n in first.nodes] == [
        (n.id, n.label, n.kind) for n in second.nodes
    ]
    assert [(e.source, e.target, e.label) for e in first.edges] == [
        (e.source, e.target, e.label) for e in second.edges
    ]


def test_parse_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def f() -> None:
        return None

    monkeypatch.setattr(
        "dalil.flowchart.inspect.getsource", lambda _: "def f(:\n    pass"
    )
    with pytest.raises(FlowchartError, match="Cannot parse source"):
        build_flowgraph(f)


def test_no_function_def_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def f() -> None:
        return None

    monkeypatch.setattr("dalil.flowchart.inspect.getsource", lambda _: "x = 1\n")
    with pytest.raises(FlowchartError, match="No function definition found"):
        build_flowgraph(f)


def test_missing_source_raises_flowchart_error_for_builtin() -> None:
    with pytest.raises(FlowchartError, match="source code is not available"):
        build_flowgraph(len)


def test_call_in_condition_builds_graph() -> None:
    def f(items: list[int]) -> int:
        if len(items) == 0:
            return 0
        return items[0]

    graph = build_flowgraph(f)
    _assert_invariants(graph)


def test_match_like_ifelif_chain() -> None:
    def f(x: int) -> int:
        if x == 0:
            return 0
        elif x == 1:
            return 1
        else:
            return 2

    graph = build_flowgraph(f)
    _assert_invariants(graph)
    assert {e.label for e in graph.edges} >= {"yes", "no"}


def test_for_without_else() -> None:
    def f(n: int) -> int:
        total = 0
        for i in range(n):
            total += i
        return total

    graph = build_flowgraph(f)
    _assert_invariants(graph)


def _dead_code() -> int:
    return 1
    _x = 2


def _nested_pick() -> int:
    def inner() -> int:
        return 1

    def other() -> int:
        return 2

    return inner() + other()


def _for_else_no_break(items: list[int]) -> int:
    for item in items:
        x = item
    else:
        x = -1
    return x


def _while_true_break() -> int:
    x = 0
    while True:
        x = 1
        break
    return x


def _if_empty_body(flag: bool) -> int:
    if flag:
        pass
    return 0


def test_dead_code_after_return() -> None:
    graph = build_flowgraph(_dead_code)
    _assert_invariants(graph)


def test_nested_pick_builds_graph() -> None:
    graph = build_flowgraph(_nested_pick)
    _assert_invariants(graph)


def test_for_else_no_break() -> None:
    graph = build_flowgraph(_for_else_no_break)
    _assert_invariants(graph)


def test_while_true_break() -> None:
    graph = build_flowgraph(_while_true_break)
    _assert_invariants(graph)


def test_if_empty_body() -> None:
    graph = build_flowgraph(_if_empty_body)
    _assert_invariants(graph)


def _nested_same_name() -> int:
    def inner() -> int:
        return 1

    return inner()


def _try_no_handler_body() -> int:
    try:
        x = 1
    except ValueError:
        pass
    return x


def _if_no_else_plain(x: int) -> int:
    if x > 0:
        x = x - 1
    return x


def _for_empty_body(items: list[int]) -> None:
    for _ in items:
        pass


def _while_no_body() -> None:
    while False:
        pass


def test_nested_same_name() -> None:
    # build graph for nested function object
    def outer() -> object:
        def inner() -> int:
            return 2

        return inner

    inner = outer()
    graph = build_flowgraph(inner)  # type: ignore[arg-type]
    _assert_invariants(graph)


def test_try_no_handler_body() -> None:
    graph = build_flowgraph(_try_no_handler_body)
    _assert_invariants(graph)


def test_if_no_else_plain() -> None:
    graph = build_flowgraph(_if_no_else_plain)
    _assert_invariants(graph)
    assert {"yes", "no"} <= {e.label for e in graph.edges}


def test_for_empty_body() -> None:
    graph = build_flowgraph(_for_empty_body)
    _assert_invariants(graph)


def test_while_no_body() -> None:
    graph = build_flowgraph(_while_no_body)
    _assert_invariants(graph)


def _multi_return(x: int) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


async def _async_for(items: list[int]) -> int:
    total = 0
    async for item in items:  # type: ignore[attr-defined]
        total += item
    return total


def _try_finally_only() -> int:
    try:
        x = 1
    finally:
        x = 2
    return x


def _continue_in_while() -> int:
    i = 0
    while i < 3:
        i += 1
        if i == 1:
            continue
        _x = i
    return i


def test_multi_return() -> None:
    graph = build_flowgraph(_multi_return)
    _assert_invariants(graph)


def test_async_for() -> None:
    graph = build_flowgraph(_async_for)
    _assert_invariants(graph)


def test_try_finally_only() -> None:
    graph = build_flowgraph(_try_finally_only)
    _assert_invariants(graph)
    assert any(n.label == "finally" for n in graph.nodes)


def test_continue_in_while() -> None:
    graph = build_flowgraph(_continue_in_while)
    _assert_invariants(graph)
    assert any(n.label == "continue" for n in graph.nodes)


def test_unparse_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def f() -> int:
        return 1

    def boom(_node: object) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr("dalil.flowchart.ast.unparse", boom)
    graph = build_flowgraph(f)
    _assert_invariants(graph)


def test_match_top_level_name_when_nested_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def f() -> int:
        return 1

    # qualname has locals but nested name missing; should fall back
    f.__qualname__ = "outer.<locals>.missing"
    graph = build_flowgraph(f)
    _assert_invariants(graph)


def _indent(block: str, spaces: int = 4) -> str:
    pad = " " * spaces
    return "\n".join(pad + line if line else line for line in block.splitlines())


_BODY = st.sampled_from(
    [
        "return x",
        "pass",
        "if x > 0:\n    return x\nreturn 0",
        "if x > 0:\n    return 1\nelse:\n    return 0",
        "for i in items:\n    x = i\nreturn x",
        "while x > 0:\n    x = 0\nreturn x",
        "try:\n    return x\nexcept ValueError:\n    return 0",
    ]
)


@given(_BODY)
@settings(max_examples=20)
def test_flowgraph_invariants_property(body: str) -> None:
    import ast as _ast

    from dalil.flowchart import _FlowBuilder

    src = "def f(x, items=None):\n" + _indent(body) + "\n"
    tree = _ast.parse(src)
    func_def = tree.body[0]
    assert isinstance(func_def, (_ast.FunctionDef, _ast.AsyncFunctionDef))
    graph = _FlowBuilder().build_function(func_def)
    _assert_invariants(graph)
    node_ids = [n.id for n in graph.nodes]
    entry = next(n.id for n in graph.nodes if n.kind == "entry")
    exit_id = next(n.id for n in graph.nodes if n.kind == "exit")
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for edge in graph.edges:
        adj[edge.source].append(edge.target)
    seen = {entry}
    stack = [entry]
    while stack:
        cur = stack.pop()
        for nxt in adj[cur]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    assert exit_id in seen


def test_to_dot_escapes_special_characters() -> None:
    graph = FlowGraph(
        nodes=[
            Node(id='a"b', label='say "hi"\\', kind="statement"),
            Node(id="x", label="line one\nline two", kind="exit"),
        ],
        edges=[Edge(source='a"b', target="x", label='back\\slash "q"')],
    )
    dot = to_dot(graph)
    assert r'"a\"b" [label="say \"hi\"\\", shape=box];' in dot
    assert r'"x" [label="line one\nline two", shape=oval];' in dot
    assert r'"a\"b" -> "x" [label="back\\slash \"q\""];' in dot


def test_to_mermaid_escapes_special_characters() -> None:
    graph = FlowGraph(
        nodes=[
            Node(id="q", label='say "hi" #1 | pipe', kind="statement"),
            Node(id="z", label="line one\nline two", kind="exit"),
        ],
        edges=[Edge(source="q", target="z", label="a|b")],
    )
    mermaid = to_mermaid(graph)
    assert 'q["say #quot;hi#quot; #35;1 #124; pipe"]' in mermaid
    assert 'z(["line one line two"])' in mermaid
    assert "q -->|a#124;b| z" in mermaid


def test_to_mermaid_sanitizes_identifiers() -> None:
    graph = FlowGraph(
        nodes=[
            Node(id="1st", label="numeric start"),
            Node(id="a.b", label="dotted"),
            Node(id="a_b", label="underscored"),
            Node(id="end", label="reserved"),
            Node(id="!!!", label="only symbols"),
        ]
    )
    mermaid = to_mermaid(graph)
    assert "n_1st" in mermaid
    # collision entre a.b et a_b -> suffixe deterministe
    assert 'a_b["dotted"]' in mermaid
    assert 'a_b_2["underscored"]' in mermaid
    assert 'end_node["reserved"]' in mermaid
    assert '___["only symbols"]' in mermaid


def test_to_mermaid_handles_edges_to_unknown_nodes() -> None:
    graph = FlowGraph(
        nodes=[Node(id="n0", label="entry", kind="entry")],
        edges=[Edge(source="n0", target="ghost-node", label="jump")],
    )
    mermaid = to_mermaid(graph)
    assert "n0 -->|jump| ghost_node" in mermaid


def test_to_mermaid_handles_unknown_source_and_empty_id() -> None:
    graph = FlowGraph(
        nodes=[Node(id="", label="blank")],
        edges=[Edge(source="from-nowhere", target="")],
    )
    mermaid = to_mermaid(graph)
    assert 'node["blank"]' in mermaid
    assert "from_nowhere --> node" in mermaid


def test_renderers_are_deterministic() -> None:
    graph = build_flowgraph(_if_else)
    assert to_dot(graph) == to_dot(graph)
    assert to_mermaid(graph) == to_mermaid(graph)
    assert to_dot(build_flowgraph(_if_else)) == to_dot(graph)
    assert to_mermaid(build_flowgraph(_if_else)) == to_mermaid(graph)


def test_renderers_work_through_the_decorator() -> None:
    import dalil
    from tests import samples

    wrapped = dalil.trace(samples.binary_search)
    graph = wrapped.flowchart()
    dot = to_dot(graph)
    mermaid = to_mermaid(graph)
    assert dot.startswith("digraph flowchart {") and "shape=diamond" in dot
    assert mermaid.startswith("flowchart TD") and "-->" in mermaid


@pytest.mark.skipif(shutil.which("dot") is None, reason="Graphviz dot not installed")
def test_to_svg_smoke_with_real_graphviz() -> None:
    svg = to_svg(build_flowgraph(_if_else))
    # Real Graphviz prepends an XML declaration and DOCTYPE before <svg>.
    assert "<svg" in svg and 'xmlns="http://www.w3.org/2000/svg"' in svg
    assert svg.rstrip().endswith("</svg>")


def test_to_svg_raises_flowchart_error_when_graphviz_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "graphviz", None)
    with pytest.raises(FlowchartError, match="dalil\\[viz\\]"):
        to_svg(FlowGraph())


def test_mermaid_reserved_ids_are_case_insensitive() -> None:
    graph = FlowGraph(nodes=[Node(id="END", label="upper")])
    assert 'END_node["upper"]' in to_mermaid(graph)
