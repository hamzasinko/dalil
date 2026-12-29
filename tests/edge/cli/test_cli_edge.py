"""Edge-case tests for the ``dalil`` command line interface."""

from __future__ import annotations

from pathlib import Path

import pytest

from dalil.cli import main
from tests import samples

SAMPLES_FILE = str(Path(samples.__file__))


def _write_module(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_missing_file_returns_error(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["complexity", "no/such/file.py", "f"])
    captured = capsys.readouterr()
    assert code == 1
    assert "file not found" in captured.err
    assert captured.out == ""


def test_non_python_file_returns_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("not python", encoding="utf-8")
    code = main(["complexity", str(path), "f"])
    captured = capsys.readouterr()
    assert code == 1
    assert "cannot import Python file" in captured.err


def test_function_not_found_returns_error(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["complexity", SAMPLES_FILE, "does_not_exist"])
    captured = capsys.readouterr()
    assert code == 1
    assert "not found" in captured.err


def test_attribute_not_callable_returns_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["complexity", SAMPLES_FILE, "SAMPLE_FUNCTIONS"])
    captured = capsys.readouterr()
    assert code == 1
    assert "not callable" in captured.err


def test_syntax_error_returns_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(tmp_path, "broken.py", "def broken(:\n    pass\n")
    code = main(["flowchart", str(module), "broken"])
    captured = capsys.readouterr()
    assert code == 1
    assert "cannot parse" in captured.err


def test_import_error_returns_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(tmp_path, "boom.py", "raise RuntimeError('boom')\n")
    code = main(["complexity", str(module), "anything"])
    captured = capsys.readouterr()
    assert code == 1
    assert "cannot import" in captured.err
    assert "boom" in captured.err


@pytest.mark.parametrize(
    "args,kwargs,message",
    [
        ("{bad json", "{}", "invalid JSON arguments"),
        ('{"n": 1}', "{}", "--args must be a JSON list"),
        ("[]", "[1]", "--kwargs must be a JSON object"),
    ],
)
def test_invalid_json_arguments(
    capsys: pytest.CaptureFixture[str], args: str, kwargs: str, message: str
) -> None:
    code = main(
        ["trace", SAMPLES_FILE, "linear_sum", "--args", args, "--kwargs", kwargs]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert message in captured.err
    assert captured.out == ""


def test_trace_function_exception_returns_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path,
        "raiser.py",
        "def boom() -> None:\n    raise ValueError('kaput')\n",
    )
    code = main(["trace", str(module), "boom"])
    captured = capsys.readouterr()
    assert code == 1
    assert "ValueError: kaput" in captured.err


def test_trace_builtin_records_no_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path, "builtins_mod.py", "from builtins import len as count\n"
    )
    code = main(["trace", str(module), "count", "--args", "[[1, 2, 3]]"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: 3" in out
    assert "No events recorded." in out


def test_complexity_builtin_source_unavailable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path, "builtins_mod.py", "from builtins import len as count\n"
    )
    code = main(["complexity", str(module), "count"])
    captured = capsys.readouterr()
    assert code == 1
    assert "cannot read source" in captured.err


def test_flowchart_builtin_source_unavailable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path, "builtins_mod.py", "from builtins import len as count\n"
    )
    code = main(["flowchart", str(module), "count"])
    captured = capsys.readouterr()
    assert code == 1
    assert "Cannot build flowchart" in captured.err


def test_trace_async_function(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path,
        "async_mod.py",
        "import asyncio\n\n"
        "async def fetch(x: int) -> int:\n"
        "    await asyncio.sleep(0)\n"
        "    return x * 2\n",
    )
    code = main(["trace", str(module), "fetch", "--args", "[21]"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: 42" in out


def test_trace_generator_function(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _write_module(
        tmp_path,
        "gen_mod.py",
        "from collections.abc import Iterator\n\n"
        "def count(n: int) -> Iterator[int]:\n"
        "    i = 0\n"
        "    while i < n:\n"
        "        yield i\n"
        "        i += 1\n",
    )
    code = main(["trace", str(module), "count", "--args", "[3]"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: [0, 1, 2]" in out


def test_missing_subcommand_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == 2
    assert capsys.readouterr().err


def test_invalid_flowchart_format_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["flowchart", SAMPLES_FILE, "binary_search", "--format", "yaml"])
    assert excinfo.value.code == 2
