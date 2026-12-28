"""Command line interface for Dalil.

The ``dalil`` command is installed with the optional ``cli`` extra::

    pip install "dalil[cli]"
    dalil flowchart path/to/file.py my_function
    dalil complexity path/to/file.py my_function
    dalil trace path/to/file.py my_function --args "[5]"

The command prints rich panels and tables through the ``rich`` package
and uses stable exit codes: ``0`` on success, ``1`` on a runtime error
and ``2`` on a usage error.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from collections.abc import Callable, Sequence
from inspect import iscoroutinefunction, isgeneratorfunction
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, cast

from dalil import __version__
from dalil import trace as trace_function
from dalil.complexity import estimate
from dalil.exceptions import DalilError
from dalil.flowchart import build_flowgraph, to_dot, to_mermaid

if TYPE_CHECKING:
    from rich.console import Console

__all__ = ["main"]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2

_MISSING_RICH = (
    'error: the dalil command needs the optional "rich" package; '
    'install it with: pip install "dalil[cli]"'
)


class _CliError(Exception):
    """Raised when a target file or function cannot be used."""


class _UsageError(Exception):
    """Raised when a CLI argument has an invalid value."""


def _load_target(path: str, name: str) -> Callable[..., Any]:
    """Import ``path`` and return the callable named ``name``.

    Args:
        path: Path of the Python file to import.
        name: Name of the function to look up.

    Returns:
        The callable found in the module.

    Raises:
        _CliError: If the file is missing, cannot be imported, or does
            not expose a callable with that name.
    """
    file = Path(path)
    if not file.is_file():
        raise _CliError(f"file not found: {path}")

    module_name = f"_dalil_cli_{file.stem}"
    spec = importlib.util.spec_from_file_location(module_name, file)
    if spec is None or spec.loader is None:
        raise _CliError(f"cannot import Python file: {path}")

    module: ModuleType = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except SyntaxError as exc:
        raise _CliError(f"cannot parse {path}: {exc}") from exc
    except Exception as exc:  # the target file may raise any exception
        raise _CliError(f"cannot import {path}: {type(exc).__name__}: {exc}") from exc

    target = getattr(module, name, None)
    if target is None:
        raise _CliError(f"function {name!r} not found in {path}")
    if not callable(target):
        raise _CliError(f"{name!r} in {path} is not callable")
    return cast(Callable[..., Any], target)


def _build_parser() -> argparse.ArgumentParser:
    """Build the argument parser of the ``dalil`` command.

    Returns:
        The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog="dalil",
        description="Inspect a Python function: flowchart, complexity and trace.",
    )
    parser.add_argument("--version", action="version", version=f"dalil {__version__}")

    sub = parser.add_subparsers(
        dest="command", required=True, metavar="{flowchart,complexity,trace}"
    )

    flow = sub.add_parser("flowchart", help="render the flowchart of a function")
    flow.add_argument("file", help="Python file containing the function")
    flow.add_argument("function", help="name of the function to inspect")
    flow.add_argument(
        "--format",
        choices=("mermaid", "dot"),
        default="mermaid",
        help="render format (default: mermaid)",
    )

    comp = sub.add_parser("complexity", help="estimate time and space complexity")
    comp.add_argument("file", help="Python file containing the function")
    comp.add_argument("function", help="name of the function to inspect")

    trace = sub.add_parser("trace", help="run the function and show its trace")
    trace.add_argument("file", help="Python file containing the function")
    trace.add_argument("function", help="name of the function to call")
    trace.add_argument(
        "--args",
        default="[]",
        help="JSON list of positional arguments (default: [])",
    )
    trace.add_argument(
        "--kwargs",
        default="{}",
        help="JSON object of keyword arguments (default: {})",
    )
    return parser


def _cmd_flowchart(args: argparse.Namespace, console: Console) -> int:
    """Print the flowchart of a function.

    Args:
        args: Parsed command line arguments.
        console: Rich console used for the output.

    Returns:
        ``EXIT_OK`` when the graph was rendered.
    """
    from rich.panel import Panel
    from rich.syntax import Syntax

    func = _load_target(args.file, args.function)
    graph = build_flowgraph(func)
    source = to_dot(graph) if args.format == "dot" else to_mermaid(graph)
    panel = Panel(
        Syntax(source.rstrip(), "text"),
        title=f"Flowchart of {args.function}",
        expand=False,
    )
    console.print(panel)
    return EXIT_OK


def _cmd_complexity(args: argparse.Namespace, console: Console) -> int:
    """Print the complexity estimate of a function.

    Args:
        args: Parsed command line arguments.
        console: Rich console used for the output.

    Returns:
        ``EXIT_OK`` when the estimate was printed.
    """
    from rich.panel import Panel
    from rich.text import Text

    func = _load_target(args.file, args.function)
    result = estimate(func)
    body = Text()
    body.append("Time: ", style="bold")
    body.append(result.time + "\n")
    body.append("Space: ", style="bold")
    body.append(result.space + "\n")
    body.append(result.explanation)
    console.print(Panel(body, title=f"Complexity of {args.function}", expand=False))
    return EXIT_OK


def _parse_call_arguments(
    raw_args: str, raw_kwargs: str
) -> tuple[list[Any], dict[str, Any]]:
    """Decode the JSON call arguments of the ``trace`` command.

    Args:
        raw_args: JSON list of positional arguments.
        raw_kwargs: JSON object of keyword arguments.

    Returns:
        The decoded positional and keyword arguments.

    Raises:
        _UsageError: If the JSON is invalid or has the wrong shape.
    """
    try:
        call_args = json.loads(raw_args)
        call_kwargs = json.loads(raw_kwargs)
    except json.JSONDecodeError as exc:
        raise _UsageError(f"invalid JSON arguments: {exc}") from exc
    if not isinstance(call_args, list):
        raise _UsageError("--args must be a JSON list")
    if not isinstance(call_kwargs, dict):
        raise _UsageError("--kwargs must be a JSON object")
    return call_args, call_kwargs


def _cmd_trace(args: argparse.Namespace, console: Console) -> int:
    """Call a function and print its execution trace.

    Args:
        args: Parsed command line arguments.
        console: Rich console used for the output.

    Returns:
        ``EXIT_OK`` when the call and the trace were printed.
    """
    from rich.panel import Panel
    from rich.table import Table

    call_args, call_kwargs = _parse_call_arguments(args.args, args.kwargs)
    func = _load_target(args.file, args.function)
    wrapped = trace_function(func)

    if iscoroutinefunction(func):
        result = asyncio.run(wrapped(*call_args, **call_kwargs))
    elif isgeneratorfunction(func):
        result = list(wrapped(*call_args, **call_kwargs))
    else:
        result = wrapped(*call_args, **call_kwargs)

    console.print(
        Panel(
            f"Result: {result!r}",
            title=f"Trace of {args.function}",
            expand=False,
        )
    )

    history = wrapped.history
    if not history.events:
        console.print("No events recorded.")
        return EXIT_OK

    table = Table(title="Execution trace")
    table.add_column("Line", justify="right")
    table.add_column("Event")
    table.add_column("Locals")
    for event in history.events:
        snapshot = ", ".join(
            f"{key}={value!r}" for key, value in event.locals_snapshot.items()
        )
        table.add_row(str(event.lineno), event.event, snapshot)
    console.print(table)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``dalil`` command line interface.

    Args:
        argv: Arguments to parse, defaults to ``sys.argv[1:]``.

    Returns:
        The process exit code: ``0`` on success, ``1`` on a runtime
        error, ``2`` on a usage error.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        from rich.console import Console
    except ImportError:
        print(_MISSING_RICH, file=sys.stderr)
        return EXIT_ERROR

    console = Console()
    error_console = Console(stderr=True, soft_wrap=True)

    try:
        if args.command == "flowchart":
            return _cmd_flowchart(args, console)
        if args.command == "complexity":
            return _cmd_complexity(args, console)
        return _cmd_trace(args, console)
    except _UsageError as exc:
        error_console.print(f"error: {exc}", style="red")
        return EXIT_USAGE
    except _CliError as exc:
        error_console.print(f"error: {exc}", style="red")
        return EXIT_ERROR
    except DalilError as exc:
        error_console.print(f"error: {exc.message}", style="red")
        return EXIT_ERROR
    except Exception as exc:  # user code may raise any exception
        error_console.print(f"error: {type(exc).__name__}: {exc}", style="red")
        return EXIT_ERROR
