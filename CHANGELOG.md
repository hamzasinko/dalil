# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Documentation site built with MkDocs Material (`mkdocs.yml`), validated in
  strict mode on pull requests and deployed to GitHub Pages from `main`.
- Standalone HTML report: `report.generate_report` and `TracedFunction.report`
  render the bundled Jinja2 template (`report/templates/report.html.j2`) into
  one self-contained file combining complexity, an inline SVG flowchart
  (drawn in pure Python, no Graphviz or network needed) and the execution
  trace. The SVG uses rounded orthogonal connectors with explicit arrowheads,
  cycle-aware layered layout and per-corridor track solving so lines avoid
  crossing or overlapping nodes and each other. `TracedFunction.report` also
  embeds ready-to-paste `algorithm2e` and `algorithmicx` LaTeX sources with
  preambles and complete compilable documents (omitted gracefully when LaTeX
  export fails). CSS is inlined in `<style>`, all user values and locals reprs
  are escaped (`|e` + `autoescape=True`, bounded safe `repr`) and a strict
  `Content-Security-Policy` meta tag disables scripts and external loads.
  Missing parent directories are created; template or write failures raise
  `ReportError` (with `cause`).
- CLI (`dalil` command, optional `cli` extra): `dalil flowchart`,
  `dalil complexity` and `dalil trace` print rich panels/tables for a
  function from a Python file, with stable exit codes (0 success,
  1 runtime error, 2 usage error).
- Complexity 0.4.0: AST-based time and auxiliary-space estimates now account
  for loop nesting, halving patterns, recursion, early loop exits, and
  heap-growing data structures/comprehensions; explanations justify the
  returned Big-O notation.
- Tracer layer: `Tracer` records one `LineEvent` per executed line (with a
  locals snapshot) into an `ExecutionHistory`, supports a memory-bounded
  history via `max_events`, and always restores `sys.settrace` (exception,
  thread, nested tracers).
- Async and generator support in the decorator: `@trace` records coroutine
  functions while they are awaited and generator functions while they are
  iterated, without changing the `send` / `throw` / `close` protocol.
- Interleaved trace windows: tracers opened and closed out of order (two
  generators or coroutines running alternately) no longer leave a dead
  hook installed; `sys.settrace` is always restored to the right owner.
- Flowchart renderers: `to_dot` and `to_mermaid` render a `FlowGraph` as
  deterministic DOT / Mermaid source (labels escaped, Mermaid ids sanitized);
  `to_svg` renders SVG through the optional `graphviz` extra and raises
  `FlowchartError` when it is missing or fails.
- LaTeX export: `latex.to_latex` (and `TracedFunction.to_latex`) converts a
  function's AST into `algorithm2e` or `algorithmicx` LaTeX, escaping
  identifiers and strings, and raises `LatexError` when source is unavailable.
- `TracedFunction.history` returns the execution history of the last call
  instead of raising `NotImplementedError`.
- Project skeleton with `src/` layout, `py.typed` and shared type aliases
  (`dalil._types`).
- Public `dalil.trace` decorator supporting `@trace` and `@trace(...)`,
  preserving behavior, return value and metadata via `functools.update_wrapper`.
- `TracedFunction` wrapper exposing `.history`, `.flowchart()`,
  `.complexity()`, `.to_latex()` and `.report(path)`.
- Tracer: `LineEvent`, `ExecutionHistory`, `Tracer` context manager (line-by-line tracing).
- Flowchart: `Node`, `Edge`, `FlowGraph`, `build_flowgraph` (AST -> graph).
- Complexity: `ComplexityResult` and `estimate` (static AST heuristic: loop nesting, halving patterns, self-recursion).
- Exception hierarchy rooted at `DalilError` (`TraceError`,
  `FlowchartError`, `ComplexityError`, `ReportError`, `LatexError`).
- Test suite (pytest + Hypothesis): nominal and edge coverage >= 90%.
- Packaging with hatchling (dynamic version, extras `viz`, `cli`, `dev`,
  `docs`), ruff / mypy / pytest / coverage configuration.
- CI workflow (lint, 5x3 test matrix, build), release workflow with PyPI
  Trusted Publishing, Dependabot configuration.
- Open-source files: README, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, LICENSE
  (MIT), issue and PR templates, CODEOWNERS.

## [0.1.0] - Unreleased

Initial development version. The decorator, tracer, flowchart (DOT / Mermaid /
SVG), static complexity heuristics, LaTeX export (`algorithm2e` /
`algorithmicx`) and standalone HTML report layers are all implemented.

[Unreleased]: https://github.com/hamzasinko/dalil/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/hamzasinko/dalil/releases/tag/v0.1.0
