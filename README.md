# Dalil · دليل

**Understand your Python code, one decoration at a time.**

[![CI](https://github.com/hamzasinko/dalil/actions/workflows/ci.yml/badge.svg)](https://github.com/hamzasinko/dalil/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/badge/coverage-100%25-brightgreen)](https://github.com/hamzasinko/dalil/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.1.0-blue)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

*Dalil* (دليل — Arabic for *guide*) makes code execution understandable. A single
decorator turns any Python function into a visual flowchart, a line-by-line
execution trace, a complexity estimate, an HTML report, and a LaTeX algorithm.

## Why Dalil?

Reading someone else's code — or your own from six months ago — is hard.
Debuggers show *state*, not *story*. Dalil tells the story of a function: how it
branches, what it computes at each line, how costly it is, and how to present it
in a course, a paper, or a pull request.

- **Educators**: show students exactly what their loop does, step by step.
- **Learners**: paste a function, read the flowchart, understand the complexity.
- **Authors**: export a clean `algorithm2e` listing straight from real code.

## Features

| # | Feature | Status |
|---|---------|--------|
| 1 | `@trace` decorator that never changes behavior | ✅ |
| 2 | Flowchart from the AST (DOT / Mermaid) | ✅ |
| 3 | SVG rendering via the optional `graphviz` extra | ✅ |
| 4 | Line-by-line execution trace (variables, branches, returns) | ✅ |
| 5 | Time / space complexity estimation | ✅ |
| 6 | Standalone HTML report (Jinja2, inline CSS/SVG) | ✅ |
| 7 | LaTeX export (`algorithm2e` / `algorithmicx`) | ✅ |
| 8 | `dalil` CLI with rich output (optional `cli` extra) | ✅ |

## Installation

```bash
pip install dalil
# optional extras
pip install "dalil[viz]"   # graphviz SVG rendering
pip install "dalil[cli]"   # rich console output
```

Requires Python >= 3.9.

## Quick start

```python
import dalil


@dalil.trace
def binary_search(items: list[int], target: int) -> int:
    """Return the index of target in sorted items, or -1."""
    low, high = 0, len(items) - 1
    while low <= high:
        middle = (low + high) // 2
        if items[middle] == target:
            return middle
        if items[middle] < target:
            low = middle + 1
        else:
            high = middle - 1
    return -1


binary_search([1, 3, 5, 7], 5)  # behaves exactly like the plain function
binary_search.history  # -> ExecutionHistory
binary_search.flowchart()  # -> FlowGraph
# to_dot(graph) / to_mermaid(graph) / to_svg(graph) live in dalil.flowchart
binary_search.complexity()  # -> ComplexityResult
binary_search.to_latex()  # -> LaTeX source (algorithm2e / algorithmicx)
binary_search.report("out.html")  # -> path of the standalone HTML report
```

`.report("out.html")` combines the last call's execution trace, the flowchart
(rendered as inline SVG with orthogonal non-overlapping connectors, no Graphviz
needed), the complexity estimate, and ready-to-paste LaTeX algorithm sources
(`algorithm2e` and `algorithmicx`) into one self-contained HTML file with inline
CSS and HTML-escaped values.

## Command line

With the optional `cli` extra (`pip install "dalil[cli]"`), the `dalil`
command prints flowcharts, complexity estimates and execution traces in
the terminal:

```bash
dalil flowchart path/to/file.py binary_search
dalil flowchart path/to/file.py binary_search --format dot
dalil complexity path/to/file.py binary_search
dalil trace path/to/file.py fibonacci --args "[5]"
```

Exit codes: `0` on success, `1` on a runtime error, `2` on a usage error.

> **Status**: tracing, the flowchart graph model with DOT / Mermaid / SVG
> renderers, AST-based complexity estimation, LaTeX export
> (`algorithm2e` / `algorithmicx`), standalone HTML reports, and the `dalil`
> CLI are all implemented. A 1.0 release remains on the [roadmap](#roadmap).

## Architecture

```
src/dalil/
├── cli.py           # `dalil` command: flowchart / complexity / trace
├── decorator.py    # @trace: @trace and @trace(...) forms
├── tracer/         # line-by-line execution events (LineEvent, Tracer)
├── flowchart/      # AST -> graph model -> DOT / Mermaid / SVG
├── complexity/     # static time / space estimation
├── report/         # HTML reports (Jinja2 templates)
├── latex/          # AST -> LaTeX algorithm
├── exceptions.py   # DalilError hierarchy
└── _types.py       # shared type aliases
```

Each layer is independent and separately testable; see
[docs/architecture.md](docs/architecture.md).

## Documentation

- [Overview](docs/index.md)
- [Architecture](docs/architecture.md)
- [Usage](docs/usage.md)

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest                        # tests + coverage (>= 90%)
python -m ruff check .                  # lint
python -m ruff format --check .         # formatting
python -m mypy --strict src tests       # types
python -m build && twine check dist/*   # packaging
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow.

## Roadmap

- [x] Project skeleton, packaging, CI, docs scaffolding
- [x] Public decorator API (`@trace`, wrapped inspection methods)
- [x] AST to flowchart graph model + DOT / Mermaid output
- [x] SVG rendering (optional `graphviz` extra)
- [x] Execution tracer with safe `sys.settrace` handling
- [x] Complexity estimation (loops, nesting, recursion, early exits, data structures)
- [x] Standalone HTML report with Jinja2 templates (inline CSS/SVG)
- [x] LaTeX export (`algorithm2e` / `algorithmicx`)
- [x] Rich CLI output (optional `cli` extra)
- [ ] 1.0 release on PyPI

## Contributing

Contributions welcome! Read [CONTRIBUTING.md](CONTRIBUTING.md) for the setup,
code conventions, and PR process. In short:

1. Fork and create a `feature/<short-name>` branch **from `dev`**.
2. Add tests (nominal + edge), keep coverage >= 90%.
3. Run `pytest`, `ruff check .`, `ruff format --check .`, `mypy --strict src tests`.
4. Open a PR against `dev` using the template (Conventional Commits).

Branch flow: `feature/*` → `dev` → `main` → `prod` (releases).

Please note that this project follows a
[Code of Conduct](CODE_OF_CONDUCT.md).

## License

MIT © [Dalil Contributors](LICENSE).

## Acknowledgments

- Python's `ast`, `inspect` and `sys.settrace` machinery that makes this possible.
- The [algorithm2e](https://ctan.org/pkg/algorithm2e) and Mermaid projects for
  two great ways to describe algorithms.
- Everyone who files an issue, reviews a PR, or teaches with code.
