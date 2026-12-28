"""Nominal tests for the LaTeX export layer."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import dalil
from dalil.latex import Style, to_latex
from tests import samples


def test_to_latex_algorithm2e_contains_structure() -> None:
    source = to_latex(samples.fibonacci)
    assert r"\begin{algorithm}[H]" in source
    assert r"\caption{\texttt{fibonacci}}" in source
    assert r"\KwIn{\texttt{n}}" in source
    assert r"\If{" in source
    assert r"\KwRet{" in source
    assert r"\end{algorithm}" in source


def test_to_latex_algorithmicx_contains_structure() -> None:
    source = to_latex(samples.binary_search, style="algorithmicx")
    assert r"\begin{algorithm}" in source
    assert r"\caption{\texttt{binary\_search}}" in source
    assert r"\begin{algorithmic}[1]" in source
    assert r"\Function{\texttt{binary\_search}}" in source
    assert r"\While{" in source
    assert r"\If{" in source
    assert r"\EndWhile" in source
    assert r"\EndIf" in source
    assert r"\EndFunction" in source
    assert r"\end{algorithmic}" in source


def test_to_latex_keeps_function_name_and_recursive_call() -> None:
    source = to_latex(samples.fibonacci)
    assert "fibonacci" in source
    assert "fibonacci(n - 1)" in source


def test_to_latex_escapes_special_characters() -> None:
    def tricky_name(a_b: int) -> str:
        msg = "100%_ok$#&{^~}\\"
        if a_b > 0:
            return msg
        return ""

    source = to_latex(tricky_name, style="algorithmicx")
    assert r"\caption{\texttt{tricky\_name}}" in source
    assert r"a\_b" in source
    assert (
        r"100\%\_ok\$\#\&\{\textasciicircum{}\textasciitilde{}\}\textbackslash{}"
        in source
    )
    # Raw LaTeX-breaking chars should not appear unescaped in identifiers/strings.
    assert "a_b" not in source.replace(r"a\_b", "")


def test_to_latex_default_style_is_algorithm2e() -> None:
    assert to_latex(samples.linear_sum) == to_latex(
        samples.linear_sum, style="algorithm2e"
    )


def test_to_latex_renders_for_loop() -> None:
    source = to_latex(samples.linear_sum)
    assert r"\For{" in source
    assert r"\textbf{in}" in source


def test_to_latex_renders_while_and_early_return() -> None:
    source = to_latex(samples.binary_search)
    assert r"\While{" in source
    assert source.count(r"\KwRet{") >= 2


def test_to_latex_renders_else_branch() -> None:
    def classify(x: int) -> int:
        if x > 0:
            return 1
        else:
            return 0

    source = to_latex(classify)
    assert r"\Else{" in source


def test_to_latex_renders_elif_as_elseif() -> None:
    def classify(x: int) -> int:
        if x > 0:
            return 1
        elif x == 0:
            return 0
        else:
            return -1

    a2e = to_latex(classify, style="algorithm2e")
    ax = to_latex(classify, style="algorithmicx")
    assert r"\uElseIf{" in a2e
    assert r"\ElsIf{" in ax
    assert r"\Else{" in a2e
    assert r"\Else" in ax


def test_to_latex_renders_nested_control_flow() -> None:
    source = to_latex(samples.bubble_sort, style="algorithm2e")
    assert source.count(r"\For{") >= 2
    assert r"\If{" in source


def test_to_latex_handles_decorated_function() -> None:
    @dalil.trace
    def add(a: int, b: int) -> int:
        return a + b

    source = to_latex(add)
    assert r"\caption{\texttt{add}}" in source
    assert r"\KwRet{" in source


def test_to_latex_is_deterministic() -> None:
    assert to_latex(samples.fibonacci) == to_latex(samples.fibonacci)


def _function_with_special_chars(value_a: int) -> int:
    text = "100% $ # & { } _ ^ ~ \\ text"
    if value_a < 0:
        raise ValueError("negative _ value %")
    try:
        for index in range(value_a):
            if index == 2:
                continue
            value_a += len(text)
    except ValueError:
        value_a = 0
    return value_a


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
def test_to_latex_compiles_with_pdflatex(
    tmp_path: Path, style: Style, packages: str
) -> None:
    for func in (
        samples.fibonacci,
        samples.binary_search,
        samples.bubble_sort,
        _function_with_special_chars,
    ):
        body = to_latex(func, style=style)
        document = (
            "\\documentclass{article}\n"
            f"\\usepackage{{{packages}}}\n"
            "\\begin{document}\n"
            f"{body}\\end{{document}}\n"
        )
        (tmp_path / "test.tex").write_text(document, encoding="utf-8")
        completed = subprocess.run(
            [
                "pdflatex",
                "-interaction=nonstopmode",
                "--disable-installer",
                "test.tex",
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert completed.returncode == 0, completed.stdout[-1500:]
        assert (tmp_path / "test.pdf").is_file()


def _comparison_heavy(a: int, b: int) -> bool:
    if a <= b and a < b:
        return a >= 0 or b > 0
    return a != b


@pytest.mark.skipif(
    shutil.which("pdflatex") is None or shutil.which("pdftotext") is None,
    reason="pdflatex and pdftotext are required",
)
@pytest.mark.parametrize(
    ("style", "packages"),
    [
        ("algorithm2e", "algorithm2e"),
        ("algorithmicx", "algorithm,algpseudocode"),
    ],
)
def test_comparison_operators_render_correctly_in_pdf(
    tmp_path: Path, style: Style, packages: str
) -> None:
    body = to_latex(_comparison_heavy, style=style)
    assert r"\texttt{a <= b and a < b}" in body
    assert r"\texttt{a >= 0 or b > 0}" in body
    document = (
        "\\documentclass{article}\n"
        f"\\usepackage{{{packages}}}\n"
        "\\begin{document}\n"
        f"{body}\\end{{document}}\n"
    )
    (tmp_path / "cmp.tex").write_text(document, encoding="utf-8")
    compiled = subprocess.run(
        [
            "pdflatex",
            "-interaction=nonstopmode",
            "--disable-installer",
            "cmp.tex",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert compiled.returncode == 0, compiled.stdout[-1500:]
    extracted = subprocess.run(
        ["pdftotext", "cmp.pdf", "-"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    # OT1 roman text mode turns < and > into inverted exclamation/question marks.
    assert "¡" not in extracted
    assert "¿" not in extracted
    assert "<=" in extracted
    assert "<" in extracted
    assert ">=" in extracted
    assert ">" in extracted
    assert "!=" in extracted
