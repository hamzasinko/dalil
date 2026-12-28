"""Edge-case tests for LaTeX export."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import dalil
from dalil.exceptions import DalilError, LatexError
from dalil.latex import Style, to_latex


def test_empty_function_renders_algorithm() -> None:
    def empty() -> None:
        return None

    source = to_latex(empty)
    assert r"\caption{\texttt{empty}}" in source
    assert r"\begin{algorithm}" in source


def test_function_without_arguments() -> None:
    def constant() -> int:
        return 42

    a2e = to_latex(constant, style="algorithm2e")
    ax = to_latex(constant, style="algorithmicx")
    assert r"\KwIn" not in a2e
    assert r"\Function{\texttt{constant}}{}" in ax


def test_function_with_varargs_and_kwargs() -> None:
    def many(a: int, /, b: int, *args: int, c: int = 0, **kwargs: int) -> int:
        return a + b + c

    source = to_latex(many, style="algorithmicx")
    assert "a, b, *args, c, **kwargs" in source


def test_recursive_function_renders_self_call() -> None:
    def factorial(n: int) -> int:
        if n <= 1:
            return 1
        return n * factorial(n - 1)

    source = to_latex(factorial)
    assert "factorial(n - 1)" in source
    assert r"\KwRet{" in source


def test_raise_statement_is_rendered() -> None:
    def boom() -> None:
        raise ValueError("bad")

    source = to_latex(boom, style="algorithmicx")
    assert r"\textbf{raise}" in source
    assert "ValueError" in source


def test_break_continue_pass_are_rendered() -> None:
    def control(xs: list[int]) -> int:
        total = 0
        for x in xs:
            if x == 0:
                continue
            if x < 0:
                break
            total += x
        pass
        return total

    a2e = to_latex(control, style="algorithm2e")
    ax = to_latex(control, style="algorithmicx")
    assert r"\textbf{continue}" in a2e
    assert r"\textbf{break}" in a2e
    assert r"\Comment{pass}" in ax


def test_nested_function_exports_outer_definition() -> None:
    def outer(x: int) -> int:
        def inner(y: int) -> int:
            return y + 1

        return inner(x)

    source = to_latex(outer)
    assert r"\caption{\texttt{outer}}" in source
    assert "inner(y + 1)" in source or "inner(x)" in source


def test_lambda_raises_latex_error() -> None:
    with pytest.raises(LatexError) as excinfo:
        to_latex(lambda x: x + 1)
    assert isinstance(excinfo.value, DalilError)


def test_builtin_raises_latex_error() -> None:
    with pytest.raises(LatexError, match="source code is not available"):
        to_latex(len)


def test_unsupported_style_raises_latex_error() -> None:
    def f() -> int:
        return 1

    with pytest.raises(LatexError, match="Unsupported LaTeX style"):
        to_latex(f, style="unknown")  # type: ignore[arg-type]


def test_traced_wrapper_can_be_exported() -> None:
    @dalil.trace
    def square(x: int) -> int:
        return x * x

    source = to_latex(square)
    assert r"\caption{\texttt{square}}" in source


def test_async_function_is_exported() -> None:
    async def fetch(x: int) -> int:
        return x

    source = to_latex(fetch, style="algorithmicx")
    assert r"\Function{\texttt{fetch}}" in source
    assert r"\State \Return" in source


def test_fallback_statements_and_bare_return_or_raise() -> None:
    def tricky(items: list[int]) -> None:
        try:
            for item in items:
                if item:
                    return
                break
            raise
        except Exception:
            pass

    a2e = to_latex(tricky, style="algorithm2e")
    ax = to_latex(tricky, style="algorithmicx")
    assert "\\KwRet{}" in a2e
    assert "\\textbf{raise}" in a2e
    assert r"\tcp{try}" in a2e
    assert r"\State \Return" in ax
    assert r"\State \textbf{raise}" in ax


def test_loop_else_try_else_and_handler_details_rendered() -> None:
    def complex_flow(items: list[int]) -> int:
        total = 0
        for item in items:
            if item < 0:
                break
            total += item
        else:
            total += 1
        i = 0
        while i < len(items):
            i += 1
        else:
            i = 0
        try:
            total //= max(1, len(items))
        except ZeroDivisionError as exc:
            return -len(str(exc))
        except Exception:
            pass
        else:
            total += 10
        finally:
            total += 0
        return total

    a2e = to_latex(complex_flow, style="algorithm2e")
    ax = to_latex(complex_flow, style="algorithmicx")
    assert a2e.count(r"\tcp{else}") == 3
    assert ax.count(r"\Comment{else}") == 3
    assert r"except ZeroDivisionError as exc" in a2e
    assert r"except ZeroDivisionError as exc" in ax
    assert r"except Exception" in a2e
    assert r"\tcp{finally}" in a2e
    assert r"\Comment{finally}" in ax


def test_nested_async_def_class_and_with_target_rendered() -> None:
    def outer_async(x: int) -> int:
        async def helper(y: int) -> int:
            """Inner docstring skipped."""
            return y

        class Box:
            """Box docstring skipped."""

            value = x

        with open("f.txt") as handle:
            data = handle.read()
        return len(data)

    a2e = to_latex(outer_async, style="algorithm2e")
    ax = to_latex(outer_async, style="algorithmicx")
    assert r"async def helper" in a2e
    assert r"class Box" in a2e
    assert r"\KwRet{\texttt{y}}" in a2e
    assert r"as handle" in a2e
    assert r"async def helper" in ax
    assert r"class Box" in ax
    assert r"\State \Return \texttt{y}" in ax
    assert r"as handle" in ax
    assert "docstring skipped" not in a2e
    assert "docstring skipped" not in ax


def test_string_statement_after_docstring_is_not_dropped() -> None:
    def strings() -> str:
        """Real docstring."""
        "a standalone string expression"
        return "ok"

    source = to_latex(strings)
    assert "Real docstring" not in source
    assert "standalone string expression" in source


@pytest.mark.skipif(
    shutil.which("pdflatex") is None, reason="pdflatex is not installed"
)
@pytest.mark.parametrize(
    ("style", "packages"),
    [
        ("algorithm2e", "algorithm2e"),
        ("algorithmicx", "algorithm,algpseudocode"),
    ],
)
def test_new_constructs_compile_with_pdflatex(
    tmp_path: Path, style: Style, packages: str
) -> None:
    def sample_loop() -> int:
        x = 0
        for i in range(5):
            if i % 2 == 0:
                continue
            x += i
        else:
            x += 10
        while x < 100:
            x *= 2
        else:
            x += 1
        try:
            x = x // 0
        except ZeroDivisionError as exc:
            x = len(str(exc))
        else:
            x += 1
        finally:
            x += 0
        with open("f.txt") as handle:
            x += len(handle.read())
        return x

    body = to_latex(sample_loop, style=style)
    doc = (
        "\\documentclass{article}\n"
        f"\\usepackage{{{packages}}}\n"
        "\\begin{document}\n"
        f"{body}\\end{{document}}\n"
    )
    (tmp_path / "flow.tex").write_text(doc, encoding="utf-8")
    result = subprocess.run(
        [
            "pdflatex",
            "-interaction=nonstopmode",
            "--disable-installer",
            "flow.tex",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-1500:]


def test_docstring_only_function_and_with_without_target() -> None:
    def only_doc() -> None:
        """Nothing else."""

    a2e = to_latex(only_doc, style="algorithm2e")
    ax = to_latex(only_doc, style="algorithmicx")
    assert r"\tcp{empty}" in a2e
    assert r"\State \Comment{empty}" in ax

    def two_withs() -> None:
        with open("a"), open("b") as b:
            b.read()

    w_src = to_latex(two_withs, style="algorithm2e")
    assert r"\texttt{open('a'), open('b') as b}" in w_src


def test_source_parse_errors_and_bare_except(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dalil.latex as latex_mod

    monkeypatch.setattr(
        latex_mod,
        "_get_source",
        lambda func: "def f():\n    try:\n        pass\n    except:\n        pass\n",
    )

    def dummy() -> None:
        pass

    src = to_latex(dummy)
    assert r"\tcp{except}" in src

    monkeypatch.setattr(latex_mod, "_get_source", lambda func: "def broken(:")
    with pytest.raises(LatexError, match="not valid Python"):
        to_latex(dummy)

    monkeypatch.setattr(latex_mod, "_get_source", lambda func: "x = 1")
    with pytest.raises(LatexError, match="single function definition"):
        to_latex(dummy)
