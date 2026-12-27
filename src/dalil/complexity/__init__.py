"""Static complexity estimation layer.

This layer analyses a function's AST (loops, branches, nesting depth,
recursion) and estimates its time and space complexity without running
the code, returning a :class:`ComplexityResult`.

Attributes:
    ComplexityResult: Time / space estimate with an explanation.
    estimate: Estimate the complexity of a function.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from dataclasses import dataclass

from dalil._types import ComplexityClass, FuncT
from dalil.exceptions import ComplexityError

__all__ = ["ComplexityResult", "estimate"]


@dataclass(frozen=True)
class ComplexityResult:
    """Time and space complexity estimate of a function.

    Args:
        time: Estimated time complexity class.
        space: Estimated space complexity class.
        explanation: Human-readable justification of the estimate.

    Attributes:
        time: Estimated time complexity class.
        space: Estimated space complexity class.
        explanation: Human-readable justification of the estimate.
    """

    time: ComplexityClass = "unknown"
    space: ComplexityClass = "unknown"
    explanation: str = ""


_LOOP_NODES = (ast.For, ast.AsyncFor, ast.While)


def _has_early_exit(statements: list[ast.stmt]) -> bool:
    """Return whether a loop body can exit before normal loop completion."""
    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(statement, ast.Break):
            return True
        if isinstance(statement, ast.Return):
            return True
        if isinstance(statement, _LOOP_NODES):
            if _has_early_exit(list(statement.body)):
                return True
            if _has_early_exit(list(getattr(statement, "orelse", []))):
                return True
            continue
        for block in _collect_child_blocks(statement):
            if _has_early_exit(block):
                return True
    return False


def _is_two_const(node: ast.AST) -> bool:
    """Return whether ``node`` is the constant 2."""
    return isinstance(node, ast.Constant) and node.value == 2


def _is_halving(node: ast.AST) -> bool:
    """Return whether ``node`` looks like a halving update.

    Args:
        node: AST node to inspect.

    Returns:
        ``True`` when the node divides a value by two or shifts it.
    """
    if isinstance(node, ast.Assign):
        if len(node.targets) != 1 or not isinstance(node.value, ast.BinOp):
            return False
        value = node.value
        if isinstance(value.op, (ast.FloorDiv, ast.Div)) and _is_two_const(value.right):
            return True
        if isinstance(value.op, ast.RShift) and isinstance(value.right, ast.Constant):
            return value.right.value == 1
        if isinstance(value.op, ast.FloorDiv) and _is_two_const(value.left):
            # rare form: x = 2 // x  (not halving) -> ignore
            return False
        return False
    if isinstance(node, ast.AugAssign):
        if isinstance(node.op, (ast.FloorDiv, ast.Div)) and _is_two_const(node.value):
            return True
        if isinstance(node.op, ast.RShift) and isinstance(node.value, ast.Constant):
            return node.value.value == 1
        return False
    return False


def _has_halving(body: list[ast.stmt]) -> bool:
    """Return whether ``body`` contains a halving update.

    Args:
        body: Statements to scan.

    Returns:
        ``True`` when a halving pattern is found.
    """
    for node in ast.walk(ast.Module(body=body, type_ignores=[])):
        if _is_halving(node):
            return True
    return False


def _self_calls(node: ast.AST, name: str) -> int:
    """Count calls to ``name`` inside ``node``.

    Args:
        node: AST node to scan.
        name: Function name to match.

    Returns:
        Number of matching calls.
    """
    count = 0
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name) and func.id == name:
                count += 1
            elif isinstance(func, ast.Attribute) and func.attr == name:
                # conservative: could be self-recursion via attribute
                count += 1
    return count


def _collect_child_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    """Return child statement blocks of a compound statement.

    Args:
        stmt: Statement to inspect.

    Returns:
        Child blocks to analyse.
    """
    blocks: list[list[ast.stmt]] = []
    if isinstance(stmt, _LOOP_NODES):
        return blocks
    for attr in ("body", "orelse", "finalbody"):
        value = getattr(stmt, attr, None)
        if isinstance(value, list):
            blocks.append([item for item in value if isinstance(item, ast.stmt)])
    if isinstance(stmt, ast.Try):
        for handler in stmt.handlers:
            blocks.append(list(handler.body))
    # match/case (py3.10+)
    if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
        for case in stmt.cases:
            blocks.append(list(case.body))
    return blocks


def _loop_depth(
    statements: list[ast.stmt],
    func_name: str,
    in_loop: bool,
    state: dict[str, int | bool],
) -> int:
    """Compute maximum loop nesting depth and collect signals.

    Args:
        statements: Statements to analyse.
        func_name: Name of the analysed function.
        in_loop: Whether currently inside a loop.
        state: Mutable analysis state.

    Returns:
        Maximum nesting depth found in ``statements``.
    """
    max_depth = 0
    for stmt in statements:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        calls = _self_calls(stmt, func_name)
        if calls:
            state["recursive_calls"] = int(state["recursive_calls"]) + calls
            state["recursive"] = True
            if in_loop:
                state["recursion_in_loop"] = True

        if isinstance(stmt, _LOOP_NODES):
            if _has_early_exit(list(stmt.body)):
                state["early_exit"] = True
            body_depth = _loop_depth(list(stmt.body), func_name, True, state)
            orelse_depth = _loop_depth(
                list(getattr(stmt, "orelse", [])), func_name, in_loop, state
            )
            depth = 1 + body_depth
            if depth > max_depth:
                max_depth = depth
            if orelse_depth > max_depth:
                max_depth = orelse_depth
            if isinstance(stmt, ast.While) and _has_halving(list(stmt.body)):
                state["log_loop"] = True
            continue

        for block in _collect_child_blocks(stmt):
            depth = _loop_depth(block, func_name, in_loop, state)
            if depth > max_depth:
                max_depth = depth
    return max_depth


def _time_from_depth(depth: int) -> ComplexityClass:
    """Map loop nesting depth to a time complexity class.

    Args:
        depth: Maximum loop nesting depth.

    Returns:
        The corresponding complexity class.
    """
    if depth <= 0:
        return "O(1)"
    if depth == 1:
        return "O(n)"
    if depth == 2:
        return "O(n^2)"
    if depth == 3:
        return "O(n^3)"
    return "O(n^3)"


def _comprehension_depth(node: ast.AST) -> int:
    """Return the maximum comprehension nesting depth below ``node``."""
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
        nested_depth = max(
            (
                _comprehension_depth(child)
                for child in ast.walk(node)
                if child is not node
                and isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp))
            ),
            default=0,
        )
        return 1 + nested_depth
    return 0


def _space_from_ast(
    func_def: ast.FunctionDef | ast.AsyncFunctionDef,
    recursive: bool,
) -> ComplexityClass:
    """Estimate auxiliary space from recursion and heap data structures."""
    if recursive:
        return "O(n)"

    max_comprehension_depth = 0
    has_linear_allocation = False
    for node in ast.walk(func_def):
        if isinstance(
            node,
            (ast.ListComp, ast.SetComp, ast.DictComp),
        ):
            depth = _comprehension_depth(node)
            max_comprehension_depth = max(max_comprehension_depth, depth)

        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {
                "list",
                "tuple",
                "set",
                "dict",
            }:
                has_linear_allocation = True
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {
                "append",
                "extend",
                "insert",
            }:
                has_linear_allocation = True

    if max_comprehension_depth >= 3:
        return "O(n^3)"
    if max_comprehension_depth == 2:
        return "O(n^2)"
    if max_comprehension_depth == 1 or has_linear_allocation:
        return "O(n)"
    return "O(1)"


def _get_function_def(
    func: FuncT,
) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda:
    """Parse and return the function definition AST node.

    Args:
        func: Function to inspect.

    Returns:
        The matching function definition node.

    Raises:
        ComplexityError: If the source cannot be obtained or parsed.
    """
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError) as exc:
        raise ComplexityError(
            f"cannot read source for {getattr(func, '__qualname__', func)!r}",
            cause=exc,
        ) from exc

    source = textwrap.dedent(source)
    try:
        module = ast.parse(source)
    except SyntaxError as exc:
        raise ComplexityError(
            f"cannot parse source for {getattr(func, '__qualname__', func)!r}",
            cause=exc,
        ) from exc

    name = getattr(func, "__name__", None)
    for top_level_node in module.body:
        if (
            isinstance(top_level_node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and top_level_node.name == name
        ):
            return top_level_node
    for nested_node in ast.walk(module):
        if isinstance(nested_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if name is None or nested_node.name == name:
                return nested_node
        if isinstance(nested_node, ast.Lambda) and name == "<lambda>":
            return nested_node
    # fallback
    for fallback_node in ast.walk(module):
        if isinstance(
            fallback_node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
        ):
            return fallback_node
    raise ComplexityError(
        f"no function definition found for {getattr(func, '__qualname__', func)!r}"
    )


def estimate(func: FuncT) -> ComplexityResult:
    """Estimate the time and space complexity of ``func``.

    The estimate is a static heuristic based on the function's AST: it
    looks at loop nesting, halving patterns and self-recursion. It does
    not execute the function.

    Args:
        func: The function to analyse.

    Returns:
        The complexity estimate of ``func``.

    Raises:
        ComplexityError: If the function source cannot be analysed.
    """
    func_def = _get_function_def(func)

    if isinstance(func_def, ast.Lambda):
        return ComplexityResult(
            time="O(1)",
            space="O(1)",
            explanation=(
                "Estimated from AST structure: lambda with no loop or recursion."
            ),
        )

    state: dict[str, int | bool] = {
        "recursive": False,
        "recursive_calls": 0,
        "recursion_in_loop": False,
        "log_loop": False,
        "early_exit": False,
    }
    depth = _loop_depth(list(func_def.body), func_def.name, False, state)
    recursive = bool(state["recursive"])
    recursive_calls = int(state["recursive_calls"])
    log_loop = bool(state["log_loop"])
    recursion_in_loop = bool(state["recursion_in_loop"])
    early_exit = bool(state["early_exit"])

    reasons: list[str] = []
    if depth == 1:
        reasons.append("a single loop")
    elif depth > 1:
        reasons.append(f"{depth} nested loops")

    if log_loop:
        reasons.append("a halving loop pattern (logarithmic progression)")

    if early_exit:
        reasons.append("an early exit in a loop")

    if recursive:
        if recursive_calls > 1:
            reasons.append(f"{recursive_calls} recursive self-calls")
        else:
            reasons.append("self-recursion")

    if recursion_in_loop:
        time: ComplexityClass = "O(2^n)"
        reasons.append("recursion inside a loop")
    elif recursive and recursive_calls > 1 and not log_loop:
        time = "O(2^n)"
    elif not recursive and log_loop and depth == 1:
        time = "O(log n)"
    elif recursive and not log_loop and depth == 0:
        # single recursive call like factorial -> O(n); multiple handled above
        time = "O(n)"
    elif recursive and not log_loop and depth > 0:
        # recursion plus loops: be conservative, loops dominate by depth
        # but keep recursion in explanation; common case: recursive with loop rare
        time = _time_from_depth(depth)
    elif log_loop and depth <= 1:
        time = "O(log n)"
    elif log_loop and depth > 1:
        # nested loops dominate; log pattern present
        time = _time_from_depth(depth)
    else:
        time = _time_from_depth(depth)

    space = _space_from_ast(func_def, recursive)

    if not reasons:
        reasons.append("no loop or recursion detected")

    explanation = "Estimated from AST structure: " + ", ".join(reasons) + "."
    return ComplexityResult(time=time, space=space, explanation=explanation)
