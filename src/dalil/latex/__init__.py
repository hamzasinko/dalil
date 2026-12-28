"""LaTeX export layer.

This layer converts a function's AST into a LaTeX algorithm using the
``algorithm2e`` or ``algorithmicx`` style, ready to be embedded in a
paper or a course handout.

Attributes:
    Style: Supported LaTeX algorithm styles.
    to_latex: Convert a function into LaTeX algorithm source.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from typing import Literal

from dalil._types import FuncT
from dalil.exceptions import LatexError

__all__ = ["Style", "to_latex"]

Style = Literal["algorithm2e", "algorithmicx"]
_STYLES: tuple[str, ...] = ("algorithm2e", "algorithmicx")

_LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "%": r"\%",
    "_": r"\_",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}


def _latex_escape(text: str) -> str:
    """Escape LaTeX special characters in ``text``.

    Args:
        text: Raw text to escape.

    Returns:
        A string safe to include in LaTeX text mode.
    """
    return "".join(_LATEX_SPECIAL.get(char, char) for char in text)


def _code(text: str) -> str:
    r"""Format escaped source text in monospace text mode.

    Using ``\texttt`` avoids OT1 roman-font pitfalls where ``<`` and ``>``
    render as inverted exclamation/question marks and where ``--`` forms
    ligatures. Monospace fonts also keep straight quotes and asterisks.

    Args:
        text: Raw (unescaped) code text.

    Returns:
        Escaped text wrapped in ``\texttt{...}``.
    """
    return rf"\texttt{{{_latex_escape(text)}}}"


def _unparse(node: ast.AST) -> str:
    """Unparse an AST node into compact single-line text.

    Args:
        node: AST node to unparse.

    Returns:
        Single-line source text with collapsed whitespace.
    """
    try:
        text = ast.unparse(node)
    except Exception:  # pragma: no cover - ast.unparse rarely fails
        text = node.__class__.__name__
    return " ".join(text.split())


def _expr(node: ast.AST) -> str:
    r"""Render an AST node as escaped monospace text.

    Args:
        node: The AST node to render.

    Returns:
        Escaped ``\texttt{...}`` representation of the node.
    """
    return _code(_unparse(node))


def _format_args(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    r"""Format function arguments for display.

    Args:
        func_node: Parsed function node.

    Returns:
        Escaped ``\texttt{...}`` argument list (empty string if no args).
    """
    args: list[str] = []
    for arg in [*func_node.args.posonlyargs, *func_node.args.args]:
        args.append(arg.arg)
    if func_node.args.vararg is not None:
        args.append("*" + func_node.args.vararg.arg)
    for arg in func_node.args.kwonlyargs:
        args.append(arg.arg)
    if func_node.args.kwarg is not None:
        args.append("**" + func_node.args.kwarg.arg)
    if not args:
        return ""
    return _code(", ".join(args))


def _with_items(node: ast.With | ast.AsyncWith) -> str:
    r"""Format ``with`` context items as monospace text.

    Includes ``as target`` when present.

    Args:
        node: ``with`` or ``async with`` statement.

    Returns:
        Monospace ``\texttt{...}`` description of the context items.
    """
    parts: list[str] = []
    for item in node.items:
        text = _unparse(item.context_expr)
        if item.optional_vars is not None:
            text += f" as {_unparse(item.optional_vars)}"
        parts.append(text)
    return _code(", ".join(parts))


def _except_label(handler: ast.ExceptHandler) -> str:
    """Format an ``except`` clause header for a comment.

    Args:
        handler: Exception handler node.

    Returns:
        Monospace description such as ``except ValueError as exc``.
    """
    if handler.type is None:
        return "except"
    label = f"except {_unparse(handler.type)}"
    if handler.name:
        label += f" as {handler.name}"
    return _code(label)


def _get_source(func: FuncT) -> str:
    """Return dedented source code for ``func``.

    Args:
        func: Function to inspect.

    Returns:
        Dedented source code.

    Raises:
        LatexError: If the source cannot be retrieved.
    """
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError) as exc:
        raise LatexError(
            f"Cannot export LaTeX for {getattr(func, '__name__', '<unknown>')!r}: "
            "source code is not available.",
            cause=exc,
        ) from exc
    return textwrap.dedent(source)


def _parse_function(
    source: str,
) -> ast.FunctionDef | ast.AsyncFunctionDef:
    """Parse source and return the top-level function definition.

    Args:
        source: Python source containing one function.

    Returns:
        The parsed function definition node.

    Raises:
        LatexError: If the source is not a single function definition.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise LatexError(
            "Cannot export LaTeX: source is not valid Python.", cause=exc
        ) from exc
    if len(tree.body) != 1 or not isinstance(
        tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        raise LatexError("Cannot export LaTeX: expected a single function definition.")
    return tree.body[0]


class _LatexRenderer:
    """Render a function AST to LaTeX in ``algorithm2e`` or ``algorithmicx``."""

    def __init__(self, style: Style) -> None:
        """Store the target style for rendering."""
        self.style = style

    def render(self, func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        """Render ``func_node`` as a standalone LaTeX environment.

        Args:
            func_node: Parsed function node.

        Returns:
            LaTeX source.
        """
        name = _code(func_node.name)
        args = _format_args(func_node)
        body = self._body_without_docstring(func_node.body)
        if self.style == "algorithm2e":
            return self._render_algorithm2e(name, args, body)
        return self._render_algorithmicx(name, args, body)

    @staticmethod
    def _is_docstring(stmt: ast.stmt) -> bool:
        """Return ``True`` for a string literal statement."""
        return (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        )

    @classmethod
    def _body_without_docstring(cls, stmts: list[ast.stmt]) -> list[ast.stmt]:
        """Drop only a leading docstring statement from ``stmts``."""
        if stmts and cls._is_docstring(stmts[0]):
            return stmts[1:]
        return stmts

    # ---- algorithm2e -----------------------------------------------------

    def _render_algorithm2e(self, name: str, args: str, body: list[ast.stmt]) -> str:
        lines: list[str] = [
            r"\begin{algorithm}[H]",
            rf"\caption{{{name}}}",
        ]
        if args:
            lines.append(rf"\KwIn{{{args}}}")
        lines.append(r"\Begin{")
        lines.extend(self._a2e_block(body, indent=1))
        lines.extend([r"}", r"\end{algorithm}", ""])
        return "\n".join(lines)

    def _a2e_block(self, stmts: list[ast.stmt], indent: int) -> list[str]:
        pad = "  " * indent
        out: list[str] = []
        for stmt in stmts:
            out.extend(self._a2e_stmt(stmt, pad, indent))
        if not out:
            out.append(pad + r"\tcp{empty}")
        return out

    def _a2e_stmt(self, stmt: ast.stmt, pad: str, indent: int) -> list[str]:
        if isinstance(stmt, ast.If):
            return self._a2e_if(stmt, pad, indent)
        if isinstance(stmt, ast.While):
            lines = [pad + rf"\While{{{_expr(stmt.test)}}}" + "{"]
            lines.extend(self._a2e_block(stmt.body, indent + 1))
            lines.append(pad + "}")
            if stmt.orelse:
                lines.append(pad + r"\tcp{else}")
                lines.extend(self._a2e_block(stmt.orelse, indent))
            return lines
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            target = _expr(stmt.target)
            it = _expr(stmt.iter)
            lines = [pad + rf"\For{{{target} \textbf{{in}} {it}}}" + "{"]
            lines.extend(self._a2e_block(stmt.body, indent + 1))
            lines.append(pad + "}")
            if stmt.orelse:
                lines.append(pad + r"\tcp{else}")
                lines.extend(self._a2e_block(stmt.orelse, indent))
            return lines
        if isinstance(stmt, ast.Return):
            if stmt.value is not None:
                return [pad + rf"\KwRet{{{_expr(stmt.value)}}}\;"]
            return [pad + r"\KwRet{}\;"]
        if isinstance(stmt, ast.Break):
            return [pad + r"\textbf{break}\;"]
        if isinstance(stmt, ast.Continue):
            return [pad + r"\textbf{continue}\;"]
        if isinstance(stmt, ast.Pass):
            return [pad + r"\tcp{pass}"]
        if isinstance(stmt, ast.Raise):
            if stmt.exc is None:
                return [pad + r"\textbf{raise}\;"]
            return [pad + rf"\textbf{{raise}} {_expr(stmt.exc)}\;"]
        if isinstance(stmt, ast.Try):
            return self._a2e_try(stmt, pad, indent)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            lines = [pad + rf"\tcp{{with {_with_items(stmt)}}}"]
            lines.extend(self._a2e_block(stmt.body, indent))
            return lines
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            prefix = (
                "async def"
                if isinstance(stmt, ast.AsyncFunctionDef)
                else "def"
                if isinstance(stmt, ast.FunctionDef)
                else "class"
            )
            header = _code(f"{prefix} {stmt.name}")
            lines = [pad + rf"\tcp{{{header}}}"]
            lines.extend(
                self._a2e_block(self._body_without_docstring(stmt.body), indent)
            )
            return lines
        return [pad + rf"{_expr(stmt)}\;"]

    def _a2e_if(self, node: ast.If, pad: str, indent: int) -> list[str]:
        orelse = node.orelse
        has_else = bool(orelse)
        if_kw = r"\uIf" if has_else else r"\If"
        lines = [pad + rf"{if_kw}{{{_expr(node.test)}}}" + "{"]
        lines.extend(self._a2e_block(node.body, indent + 1))
        lines.append(pad + "}")
        while len(orelse) == 1 and isinstance(orelse[0], ast.If):
            nested = orelse[0]
            tail = nested.orelse
            elif_kw = r"\uElseIf" if tail else r"\ElseIf"
            lines.append(pad + rf"{elif_kw}{{{_expr(nested.test)}}}" + "{")
            lines.extend(self._a2e_block(nested.body, indent + 1))
            lines.append(pad + "}")
            orelse = tail
        if orelse:
            lines.append(pad + r"\Else{")
            lines.extend(self._a2e_block(orelse, indent + 1))
            lines.append(pad + "}")
        return lines

    def _a2e_try(self, node: ast.Try, pad: str, indent: int) -> list[str]:
        lines = [pad + r"\tcp{try}"]
        lines.extend(self._a2e_block(node.body, indent))
        for handler in node.handlers:
            lines.append(pad + rf"\tcp{{{_except_label(handler)}}}")
            lines.extend(self._a2e_block(handler.body, indent))
        if node.orelse:
            lines.append(pad + r"\tcp{else}")
            lines.extend(self._a2e_block(node.orelse, indent))
        if node.finalbody:
            lines.append(pad + r"\tcp{finally}")
            lines.extend(self._a2e_block(node.finalbody, indent))
        return lines

    # ---- algorithmicx ----------------------------------------------------

    def _render_algorithmicx(self, name: str, args: str, body: list[ast.stmt]) -> str:
        lines: list[str] = [
            r"\begin{algorithm}",
            rf"\caption{{{name}}}",
            r"\begin{algorithmic}[1]",
            rf"\Function{{{name}}}{{{args}}}",
        ]
        lines.extend(self._ax_block(body, indent=1))
        lines.extend([r"\EndFunction", r"\end{algorithmic}", r"\end{algorithm}", ""])
        return "\n".join(lines)

    def _ax_block(self, stmts: list[ast.stmt], indent: int) -> list[str]:
        pad = "  " * indent
        out: list[str] = []
        for stmt in stmts:
            out.extend(self._ax_stmt(stmt, pad, indent))
        if not out:
            out.append(pad + r"\State \Comment{empty}")
        return out

    def _ax_stmt(self, stmt: ast.stmt, pad: str, indent: int) -> list[str]:
        if isinstance(stmt, ast.If):
            return self._ax_if(stmt, pad, indent)
        if isinstance(stmt, ast.While):
            lines = [pad + rf"\While{{{_expr(stmt.test)}}}"]
            lines.extend(self._ax_block(stmt.body, indent + 1))
            lines.append(pad + r"\EndWhile")
            if stmt.orelse:
                lines.append(pad + r"\State \Comment{else}")
                lines.extend(self._ax_block(stmt.orelse, indent))
            return lines
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            target = _expr(stmt.target)
            it = _expr(stmt.iter)
            lines = [pad + rf"\For{{{target} \textbf{{in}} {it}}}"]
            lines.extend(self._ax_block(stmt.body, indent + 1))
            lines.append(pad + r"\EndFor")
            if stmt.orelse:
                lines.append(pad + r"\State \Comment{else}")
                lines.extend(self._ax_block(stmt.orelse, indent))
            return lines
        if isinstance(stmt, ast.Return):
            if stmt.value is not None:
                return [pad + rf"\State \Return {_expr(stmt.value)}"]
            return [pad + r"\State \Return"]
        if isinstance(stmt, ast.Break):
            return [pad + r"\State \textbf{break}"]
        if isinstance(stmt, ast.Continue):
            return [pad + r"\State \textbf{continue}"]
        if isinstance(stmt, ast.Pass):
            return [pad + r"\State \Comment{pass}"]
        if isinstance(stmt, ast.Raise):
            if stmt.exc is None:
                return [pad + r"\State \textbf{raise}"]
            return [pad + rf"\State \textbf{{raise}} {_expr(stmt.exc)}"]
        if isinstance(stmt, ast.Try):
            return self._ax_try(stmt, pad, indent)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            lines = [pad + rf"\State \Comment{{with {_with_items(stmt)}}}"]
            lines.extend(self._ax_block(stmt.body, indent))
            return lines
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            prefix = (
                "async def"
                if isinstance(stmt, ast.AsyncFunctionDef)
                else "def"
                if isinstance(stmt, ast.FunctionDef)
                else "class"
            )
            header = _code(f"{prefix} {stmt.name}")
            lines = [pad + rf"\State \Comment{{{header}}}"]
            lines.extend(
                self._ax_block(self._body_without_docstring(stmt.body), indent)
            )
            return lines
        return [pad + rf"\State {_expr(stmt)}"]

    def _ax_if(self, node: ast.If, pad: str, indent: int) -> list[str]:
        lines = [pad + rf"\If{{{_expr(node.test)}}}"]
        lines.extend(self._ax_block(node.body, indent + 1))
        orelse = node.orelse
        while len(orelse) == 1 and isinstance(orelse[0], ast.If):
            nested = orelse[0]
            lines.append(pad + rf"\ElsIf{{{_expr(nested.test)}}}")
            lines.extend(self._ax_block(nested.body, indent + 1))
            orelse = nested.orelse
        if orelse:
            lines.append(pad + r"\Else")
            lines.extend(self._ax_block(orelse, indent + 1))
        lines.append(pad + r"\EndIf")
        return lines

    def _ax_try(self, node: ast.Try, pad: str, indent: int) -> list[str]:
        lines = [pad + r"\State \Comment{try}"]
        lines.extend(self._ax_block(node.body, indent))
        for handler in node.handlers:
            lines.append(pad + rf"\State \Comment{{{_except_label(handler)}}}")
            lines.extend(self._ax_block(handler.body, indent))
        if node.orelse:
            lines.append(pad + r"\State \Comment{else}")
            lines.extend(self._ax_block(node.orelse, indent))
        if node.finalbody:
            lines.append(pad + r"\State \Comment{finally}")
            lines.extend(self._ax_block(node.finalbody, indent))
        return lines


def to_latex(func: FuncT, *, style: Style = "algorithm2e") -> str:
    """Convert ``func`` into LaTeX algorithm source.

    Args:
        func: The function to convert.
        style: LaTeX algorithm style, either ``"algorithm2e"`` or
            ``"algorithmicx"``.

    Returns:
        The LaTeX source of the algorithm.

    Raises:
        LatexError: If ``style`` is unsupported or the function source
            cannot be parsed.
    """
    if style not in _STYLES:
        raise LatexError(
            f"Unsupported LaTeX style {style!r}; expected one of {_STYLES!r}."
        )
    source = _get_source(func)
    func_node = _parse_function(source)
    return _LatexRenderer(style).render(func_node)
