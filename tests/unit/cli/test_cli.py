"""Nominal tests for the ``dalil`` command line interface."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from dalil import __version__
from dalil.cli import main
from tests import samples

SAMPLES_FILE = str(Path(samples.__file__))


def _write_module(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_flowchart_mermaid(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["flowchart", SAMPLES_FILE, "binary_search"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Flowchart of binary_search" in out
    assert "flowchart TD" in out
    assert "n0 --> n2" in out


def test_flowchart_dot(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["flowchart", SAMPLES_FILE, "binary_search", "--format", "dot"])
    out = capsys.readouterr().out
    assert code == 0
    assert "digraph flowchart" in out
    assert "shape=diamond" in out


def test_complexity_prints_time_and_space(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["complexity", SAMPLES_FILE, "binary_search"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Complexity of binary_search" in out
    assert "Time: O(log n)" in out
    assert "Space: O(1)" in out
    assert "halving loop" in out


def test_trace_prints_result_and_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path,
        "demo.py",
        "def add(a: int, b: int = 0) -> int:\n    total = a + b\n    return total\n",
    )
    code = main(["trace", str(module), "add", "--args", "[2]", "--kwargs", '{"b": 3}'])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: 5" in out
    assert "Execution trace" in out
    assert "line" in out
    assert "total=5" in out


def test_trace_defaults_to_no_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path,
        "noargs.py",
        "def answer() -> int:\n    return 42\n",
    )
    code = main(["trace", str(module), "answer"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: 42" in out


def test_version_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert f"dalil {__version__}" in out


def test_missing_rich_returns_runtime_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in [
        key for key in sys.modules if key == "rich" or key.startswith("rich.")
    ]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "rich", None)

    code = main(["complexity", SAMPLES_FILE, "linear_sum"])
    captured = capsys.readouterr()
    assert code == 1
    assert "dalil[cli]" in captured.err
    assert captured.out == ""
