"""Flowchart layer: AST -> graph model -> DOT / Mermaid / SVG.

This layer parses a function's source into an abstract syntax tree,
converts it into a portable :class:`FlowGraph` of :class:`Node` and
:class:`Edge` models, and renders that model as DOT or Mermaid source
(with SVG available through the optional ``graphviz`` extra).

Attributes:
    Node: One vertex of the flowchart graph.
    Edge: One directed link between two nodes.
    FlowGraph: Container holding every node and edge.
    build_flowgraph: Build a graph model from a function.
    to_dot: Render a graph model as Graphviz DOT source.
    to_mermaid: Render a graph model as Mermaid source.
    to_svg: Render a graph model as SVG (needs the ``graphviz`` extra).
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import cast

from dalil._types import EdgeLabel, FuncT, NodeId
from dalil.exceptions import FlowchartError

__all__ = [
    "Node",
    "Edge",
    "FlowGraph",
    "build_flowgraph",
    "to_dot",
    "to_mermaid",
    "to_svg",
]

# formes choisies selon le genre de noeud pour DOT
_DOT_SHAPES = {
    "entry": "oval",
    "exit": "oval",
    "decision": "diamond",
    "statement": "box",
    "return": "box",
    "raise": "box",
}

# mots que Mermaid reserve dans sa grammaire
_MERMAID_RESERVED = frozenset(
    {
        "end",
        "subgraph",
        "graph",
        "flowchart",
        "click",
        "class",
        "classdef",
        "style",
        "linkstyle",
        "default",
    }
)


@dataclass(frozen=True)
class Node:
    """One vertex of the flowchart graph.

    Args:
        id: Unique identifier of the node inside the graph.
        label: Human-readable text displayed in the node.
        kind: Node category such as ``entry``, ``exit``,
            ``decision`` or ``statement``.

    Attributes:
        id: Unique identifier of the node.
        label: Human-readable text displayed in the node.
        kind: Node category.
    """

    id: NodeId
    label: str
    kind: str = "statement"


@dataclass(frozen=True)
class Edge:
    """One directed link between two flowchart nodes.

    Args:
        source: Identifier of the node the edge starts from.
        target: Identifier of the node the edge points to.
        label: Human-readable label, e.g. ``"yes"`` / ``"no"``.

    Attributes:
        source: Identifier of the origin node.
        target: Identifier of the target node.
        label: Human-readable label of the edge.
    """

    source: NodeId
    target: NodeId
    label: EdgeLabel = ""


@dataclass
class FlowGraph:
    """Container holding every node and edge of a flowchart.

    Args:
        nodes: Nodes of the graph.
        edges: Directed edges of the graph.

    Attributes:
        nodes: Nodes of the graph.
        edges: Directed edges of the graph.
    """

    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)


def _node_label(node: ast.AST) -> str:
    """Return a compact human-readable label for an AST node.

    Args:
        node: The AST node to summarize.

    Returns:
        A short label suitable for display in a flowchart node.
    """
    try:
        text = ast.unparse(node)
    except Exception:  # pragma: no cover - ast.unparse rarely fails
        text = node.__class__.__name__
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:57] + "..."


def _is_docstring_stmt(stmt: ast.stmt) -> bool:
    """Return whether a statement is a module/function docstring.

    Args:
        stmt: Statement to inspect.

    Returns:
        ``True`` when ``stmt`` is a string literal expression.
    """
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


class _FlowBuilder:
    """Build a deterministic flow graph from a function AST."""

    def __init__(self) -> None:
        """Initialize an empty builder."""
        self.nodes: list[Node] = []
        self.edges: list[Edge] = []
        self._counter = 0
        self._seen_edges: set[tuple[NodeId, NodeId, str]] = set()
        self._stmt_first: dict[int, NodeId] = {}
        self._pending_no: set[NodeId] = set()
        self._break_sources: dict[str, list[NodeId]] = {}

    def _new_id(self) -> NodeId:
        """Return the next stable node identifier.

        Returns:
            A unique node identifier.
        """
        node_id = f"n{self._counter}"
        self._counter += 1
        return node_id

    def add_node(self, label: str, kind: str = "statement") -> Node:
        """Create and store a node.

        Args:
            label: Human-readable node label.
            kind: Node category.

        Returns:
            The created node.
        """
        node = Node(id=self._new_id(), label=label, kind=kind)
        self.nodes.append(node)
        return node

    def add_edge(self, source: NodeId, target: NodeId, label: EdgeLabel = "") -> None:
        """Create and store an edge if it is not a duplicate.

        Args:
            source: Identifier of the origin node.
            target: Identifier of the target node.
            label: Optional edge label.
        """
        key = (source, target, label)
        if key in self._seen_edges:
            return  # pragma: no cover
        self._seen_edges.add(key)
        self.edges.append(Edge(source=source, target=target, label=label))

    def connect(
        self, sources: Sequence[NodeId], target: NodeId, label: EdgeLabel = ""
    ) -> None:
        """Connect each source node to ``target``.

        Args:
            sources: Source node identifiers.
            target: Target node identifier.
            label: Optional edge label.
        """
        for source in sources:
            actual_label = label
            if not actual_label and source in self._pending_no:
                actual_label = "no"
                self._pending_no.discard(source)
            if target.startswith("__BREAK__"):
                self._break_sources.setdefault(target, []).append(source)
                continue
            self.add_edge(source, target, actual_label)

    def _set_edge_label(self, source: NodeId, target: NodeId, label: str) -> None:
        """Set label on an existing edge.

        Args:
            source: Edge source id.
            target: Edge target id.
            label: Label to set.
        """
        for index, edge in enumerate(self.edges):
            if edge.source == source and edge.target == target:
                self.edges[index] = Edge(
                    source=edge.source, target=edge.target, label=label
                )
                return
        return  # pragma: no cover - defensive

    def _first_node_id(self, statements: Sequence[ast.stmt]) -> NodeId | None:
        """Return the graph node id created for the first statement.

        Args:
            statements: Statement list.

        Returns:
            The node id, or ``None`` when unavailable.
        """
        if not statements:  # pragma: no cover
            return None
        return self._stmt_first.get(id(statements[0]))

    def build_function(
        self, func_def: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> FlowGraph:
        """Build a graph for a function definition.

        Args:
            func_def: The function AST node.

        Returns:
            The completed flow graph.
        """
        entry = self.add_node(func_def.name, kind="entry")
        exit_node = self.add_node("exit", kind="exit")
        body = list(func_def.body)
        if body and _is_docstring_stmt(body[0]):
            body = body[1:]
        dangling = self._build_block(body, [entry.id], exit_node.id, [])
        final: list[NodeId] = []
        for source in dangling:
            if source in self._pending_no:
                self.add_edge(source, exit_node.id, "no")
                self._pending_no.discard(source)
            else:
                final.append(source)
        self.connect(final, exit_node.id)
        for source in list(self._pending_no):  # pragma: no cover - defensive
            self.add_edge(source, exit_node.id, "no")
            self._pending_no.discard(source)
        return FlowGraph(nodes=self.nodes, edges=self.edges)

    def build_lambda(self, name: str) -> FlowGraph:
        """Build a minimal graph for a lambda-like callable.

        Args:
            name: Display name for the entry node.

        Returns:
            A graph with entry, a lambda node, and exit.
        """
        entry = self.add_node(name, kind="entry")
        body = self.add_node("lambda", kind="statement")
        exit_node = self.add_node("exit", kind="exit")
        self.add_edge(entry.id, body.id)
        self.add_edge(body.id, exit_node.id)
        return FlowGraph(nodes=self.nodes, edges=self.edges)

    def _build_block(
        self,
        statements: Sequence[ast.stmt],
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build nodes for a sequence of statements.

        Args:
            statements: Statements to convert.
            predecessors: Node IDs that flow into the first statement.
            exit_id: Identifier of the function exit node.
            loop_stack: Stack of ``(continue_target, break_target)`` pairs.

        Returns:
            Node IDs that fall through the end of the block.
        """
        current = list(predecessors)
        for stmt in statements:
            if not current:
                break
            before = len(self.nodes)
            current = self._build_stmt(stmt, current, exit_id, loop_stack)
            if len(self.nodes) > before:  # pragma: no branch
                self._stmt_first.setdefault(id(stmt), self.nodes[before].id)
        return current

    def _build_stmt(
        self,
        stmt: ast.stmt,
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build graph elements for one statement.

        Args:
            stmt: Statement to convert.
            predecessors: Incoming node identifiers.
            exit_id: Identifier of the function exit node.
            loop_stack: Stack of ``(continue_target, break_target)`` pairs.

        Returns:
            Node IDs that fall through after this statement.
        """
        if isinstance(stmt, ast.If):
            return self._build_if(stmt, predecessors, exit_id, loop_stack)
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            return self._build_loop(stmt, predecessors, exit_id, loop_stack)
        if isinstance(stmt, ast.Return):
            node = self.add_node(_node_label(stmt), kind="return")
            self.connect(predecessors, node.id)
            self.add_edge(node.id, exit_id)
            return []
        if isinstance(stmt, ast.Raise):
            node = self.add_node(_node_label(stmt), kind="raise")
            self.connect(predecessors, node.id)
            self.add_edge(node.id, exit_id)
            return []
        if isinstance(stmt, ast.Break):
            node = self.add_node("break", kind="statement")
            self.connect(predecessors, node.id)
            target = loop_stack[-1][1] if loop_stack else exit_id
            if target.startswith("__BREAK__"):
                self._break_sources.setdefault(target, []).append(node.id)
            else:
                self.add_edge(node.id, target)  # pragma: no cover - syntax prevents
            return []
        if isinstance(stmt, ast.Continue):
            node = self.add_node("continue", kind="statement")
            self.connect(predecessors, node.id)
            target = loop_stack[-1][0] if loop_stack else exit_id
            self.add_edge(node.id, target)  # pragma: no cover - syntax prevents
            return []
        if isinstance(stmt, ast.Try):
            return self._build_try(stmt, predecessors, exit_id, loop_stack)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            return self._build_with(stmt, predecessors, exit_id, loop_stack)
        if isinstance(stmt, ast.Pass):
            node = self.add_node("pass", kind="statement")
            self.connect(predecessors, node.id)
            return [node.id]
        node = self.add_node(_node_label(stmt), kind="statement")
        self.connect(predecessors, node.id)
        return [node.id]

    def _build_if(
        self,
        stmt: ast.If,
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build graph elements for an if statement.

        Args:
            stmt: The if statement.
            predecessors: Incoming node identifiers.
            exit_id: Identifier of the function exit node.
            loop_stack: Active loop stack.

        Returns:
            Node IDs that fall through after the if.
        """
        decision = self.add_node(_node_label(stmt.test), kind="decision")
        self.connect(predecessors, decision.id)

        yes_exits = self._build_block(stmt.body, [decision.id], exit_id, loop_stack)
        body_first = self._first_node_id(stmt.body)
        if body_first is not None:
            self._set_edge_label(decision.id, body_first, "yes")

        if stmt.orelse:
            no_exits = self._build_block(
                stmt.orelse, [decision.id], exit_id, loop_stack
            )
            orelse_first = self._first_node_id(stmt.orelse)
            if orelse_first is not None:
                self._set_edge_label(decision.id, orelse_first, "no")
            return yes_exits + no_exits

        self._pending_no.add(decision.id)
        return yes_exits + [decision.id]

    def _build_loop(
        self,
        stmt: ast.For | ast.AsyncFor | ast.While,
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build graph elements for a loop.

        Args:
            stmt: Loop statement.
            predecessors: Incoming node identifiers.
            exit_id: Function exit node id.
            loop_stack: Active loop stack.

        Returns:
            Node IDs that fall through when the loop exits.
        """
        if isinstance(stmt, ast.While):
            label = _node_label(stmt.test)
        else:
            target = _node_label(stmt.target)
            iterator = _node_label(stmt.iter)
            prefix = "async for " if isinstance(stmt, ast.AsyncFor) else "for "
            label = f"{prefix}{target} in {iterator}"
        loop_node = self.add_node(label, kind="decision")
        self.connect(predecessors, loop_node.id)

        break_marker = f"__BREAK__{loop_node.id}"
        loop_stack.append((loop_node.id, break_marker))
        body_exits = self._build_block(stmt.body, [loop_node.id], exit_id, loop_stack)
        loop_stack.pop()
        self.connect(body_exits, loop_node.id)

        body_first = self._first_node_id(stmt.body)
        if body_first is not None:
            self._set_edge_label(loop_node.id, body_first, "yes")

        after_loop: list[NodeId] = []
        if stmt.orelse:
            else_exits = self._build_block(
                stmt.orelse, [loop_node.id], exit_id, loop_stack
            )
            orelse_first = self._first_node_id(stmt.orelse)
            if orelse_first is not None:
                self._set_edge_label(loop_node.id, orelse_first, "no")
            after_loop.extend(else_exits)
        else:
            self._pending_no.add(loop_node.id)
            after_loop.append(loop_node.id)

        after_loop.extend(self._break_sources.pop(break_marker, []))
        return after_loop

    def _build_try(
        self,
        stmt: ast.Try,
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build graph elements for a try statement.

        Args:
            stmt: Try statement.
            predecessors: Incoming node identifiers.
            exit_id: Function exit node id.
            loop_stack: Active loop stack.

        Returns:
            Node IDs that fall through after the try.
        """
        try_node = self.add_node("try", kind="statement")
        self.connect(predecessors, try_node.id)
        exits = self._build_block(stmt.body, [try_node.id], exit_id, loop_stack)
        for handler in stmt.handlers:
            label = "except"
            if handler.type is not None:
                label = f"except {_node_label(handler.type)}"
            if handler.name:
                label = f"{label} as {handler.name}"
            handler_node = self.add_node(label, kind="statement")
            self.add_edge(try_node.id, handler_node.id, label="error")
            exits.extend(
                self._build_block(handler.body, [handler_node.id], exit_id, loop_stack)
            )
        if stmt.orelse:
            exits = self._build_block(stmt.orelse, exits, exit_id, loop_stack)
        if stmt.finalbody:
            final_node = self.add_node("finally", kind="statement")
            self.connect(exits or [try_node.id], final_node.id)
            return self._build_block(
                stmt.finalbody, [final_node.id], exit_id, loop_stack
            )
        return exits

    def _build_with(
        self,
        stmt: ast.With | ast.AsyncWith,
        predecessors: list[NodeId],
        exit_id: NodeId,
        loop_stack: list[tuple[NodeId, NodeId]],
    ) -> list[NodeId]:
        """Build graph elements for a with statement.

        Args:
            stmt: With statement.
            predecessors: Incoming node identifiers.
            exit_id: Function exit node id.
            loop_stack: Active loop stack.

        Returns:
            Node IDs that fall through after the with block.
        """
        prefix = "async with " if isinstance(stmt, ast.AsyncWith) else "with "
        items = ", ".join(_node_label(item) for item in stmt.items)
        node = self.add_node(prefix + items, kind="statement")
        self.connect(predecessors, node.id)
        return self._build_block(stmt.body, [node.id], exit_id, loop_stack)


def _find_function_def(
    tree: ast.Module, func: FuncT
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """Find the function definition matching ``func``.

    Args:
        tree: Parsed module AST.
        func: The target callable.

    Returns:
        The matching function definition, or ``None``.
    """
    name = getattr(func, "__name__", None)
    qualname = getattr(func, "__qualname__", "<unknown>")
    defs = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    if not defs:  # pragma: no cover - parsed module has no defs
        return None
    if "<locals>" in qualname:
        parts = [part for part in qualname.split(".") if part != "<locals>"]
        target = parts[-1] if parts else name
        for node in defs:
            if node.name == target:
                return node
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if top.name == name:
                return top
    for node in defs:  # pragma: no cover - fallback
        if node.name == name:
            return node
    return defs[0]  # pragma: no cover - fallback


def _get_source(func: FuncT) -> str:
    """Return dedented source code for ``func``.

    Args:
        func: The callable to inspect.

    Returns:
        The dedented source code.

    Raises:
        FlowchartError: If source cannot be retrieved.
    """
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError) as exc:
        raise FlowchartError(
            f"Cannot build flowchart for {getattr(func, '__qualname__', func)!r}: "
            "source code is not available.",
            cause=exc,
        ) from exc
    return textwrap.dedent(source)


def build_flowgraph(func: FuncT) -> FlowGraph:
    """Build a :class:`FlowGraph` from a function's AST.

    Args:
        func: The function to convert.

    Returns:
        The graph model of ``func``.

    Raises:
        FlowchartError: If the function source cannot be parsed.
    """
    if getattr(func, "__name__", "") == "<lambda>":
        return _FlowBuilder().build_lambda("<lambda>")

    source = _get_source(func)
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise FlowchartError(
            f"Cannot parse source for {getattr(func, '__qualname__', func)!r}.",
            cause=exc,
        ) from exc

    func_def = _find_function_def(tree, func)
    if func_def is None:
        raise FlowchartError(
            f"No function definition found for {getattr(func, '__qualname__', func)!r}."
        )

    return _FlowBuilder().build_function(func_def)


def _dot_escape(text: str) -> str:
    """Escape ``text`` for a double-quoted DOT string.

    Args:
        text: Raw label or identifier.

    Returns:
        The escaped text.
    """
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _mermaid_escape(text: str) -> str:
    """Escape ``text`` for a quoted Mermaid label.

    Args:
        text: Raw label text.

    Returns:
        The escaped text.
    """
    return (
        text.replace("#", "#35;")
        .replace('"', "#quot;")
        .replace("\r\n", " ")
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("|", "#124;")
    )


def _mermaid_node_id(raw: str, used: set[str]) -> str:
    """Return a stable, unique Mermaid identifier for ``raw``.

    Args:
        raw: Original node identifier.
        used: Identifiers already handed out, updated in place.

    Returns:
        An identifier usable in Mermaid flowchart syntax.
    """
    safe = "".join(c if c.isalnum() or c == "_" else "_" for c in raw)
    if not safe:
        safe = "node"
    if safe[0].isdigit():
        safe = "n_" + safe
    if safe.lower() in _MERMAID_RESERVED:
        safe += "_node"
    candidate = safe
    suffix = 2
    while candidate in used:
        candidate = f"{safe}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def to_dot(graph: FlowGraph) -> str:
    """Render a :class:`FlowGraph` as Graphviz DOT source.

    Nodes and edges are emitted in the order they appear in the graph,
    so the output is deterministic for a given graph.

    Args:
        graph: The graph to render.

    Returns:
        The DOT source of the flowchart.

    Examples:
        >>> from dalil.flowchart import FlowGraph
        >>> to_dot(FlowGraph()).splitlines()[0]
        'digraph flowchart {'
    """
    lines = ["digraph flowchart {", "  rankdir=TB;"]
    for node in graph.nodes:
        shape = _DOT_SHAPES.get(node.kind, "box")
        node_id = _dot_escape(node.id)
        label = _dot_escape(node.label)
        lines.append(f'  "{node_id}" [label="{label}", shape={shape}];')

    for edge in graph.edges:
        source = _dot_escape(edge.source)
        target = _dot_escape(edge.target)
        if edge.label:
            label = _dot_escape(edge.label)
            lines.append(f'  "{source}" -> "{target}" [label="{label}"];')
        else:
            lines.append(f'  "{source}" -> "{target}";')
    lines.append("}")
    return "\n".join(lines) + "\n"


def to_mermaid(graph: FlowGraph) -> str:
    """Render a :class:`FlowGraph` as Mermaid flowchart source.

    Nodes are emitted in graph order and identifiers are sanitized so
    reserved words or arbitrary characters never break the diagram.
    The output is deterministic for a given graph.

    Args:
        graph: The graph to render.

    Returns:
        The Mermaid source of the flowchart.

    Examples:
        >>> from dalil.flowchart import FlowGraph
        >>> to_mermaid(FlowGraph()).splitlines()[0]
        'flowchart TD'
    """
    used: set[str] = set()
    ids: dict[NodeId, str] = {
        node.id: _mermaid_node_id(node.id, used) for node in graph.nodes
    }

    lines = ["flowchart TD"]
    for node in graph.nodes:
        mermaid_id = ids[node.id]
        label = _mermaid_escape(node.label)
        if node.kind in ("entry", "exit"):
            lines.append(f'  {mermaid_id}(["{label}"])')
        elif node.kind == "decision":
            lines.append(f'  {mermaid_id}{{"{label}"}}')
        else:
            lines.append(f'  {mermaid_id}["{label}"]')

    for edge in graph.edges:
        source = ids.get(edge.source)
        if source is None:
            source = _mermaid_node_id(edge.source, used)
            ids[edge.source] = source
        target = ids.get(edge.target)
        if target is None:
            target = _mermaid_node_id(edge.target, used)
            ids[edge.target] = target
        if edge.label:
            label = _mermaid_escape(edge.label)
            lines.append(f"  {source} -->|{label}| {target}")
        else:
            lines.append(f"  {source} --> {target}")
    return "\n".join(lines) + "\n"


def to_svg(graph: FlowGraph) -> str:
    """Render a :class:`FlowGraph` as an SVG document.

    Requires the optional ``graphviz`` package (``pip install "dalil[viz]"``)
    and the Graphviz ``dot`` executable on the system.

    Args:
        graph: The graph to render.

    Returns:
        The SVG source of the flowchart.

    Raises:
        FlowchartError: If ``graphviz`` is not installed or if rendering
            fails (for example when the ``dot`` executable is missing).
    """
    dot_source = to_dot(graph)
    try:
        from graphviz import Source
    except ImportError as exc:
        raise FlowchartError(
            "SVG rendering needs the optional 'graphviz' package; "
            'install it with: pip install "dalil[viz]"',
            cause=exc,
        ) from exc
    try:
        rendered = Source(dot_source).pipe(format="svg", encoding="utf-8")
        return cast(str, rendered)
    except Exception as exc:
        raise FlowchartError(
            "SVG rendering failed; is the Graphviz 'dot' executable installed?",
            cause=exc,
        ) from exc
