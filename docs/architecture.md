# Architecture

Dalil uses a `src` layout and keeps each concern in an independent,
separately testable layer.

```
src/dalil/
├── __init__.py     # public API: __version__, trace
├── py.typed        # PEP 561 marker
├── _types.py       # shared type aliases / protocols
├── exceptions.py   # DalilError hierarchy
├── decorator.py    # @trace (bare and called forms)
├── cli.py          # `dalil` command: flowchart / complexity / trace
├── tracer/         # line-by-line execution tracing
├── flowchart/      # AST -> graph model -> DOT/Mermaid/SVG
├── complexity/     # static complexity estimation
├── report/         # HTML reports (Jinja2) + templates/
└── latex/          # AST -> LaTeX algorithm
```

## Principles

- Each subpackage exposes a small public API through `__init__.py`.
- No cross-imports between layers, except through public APIs.
- `mypy --strict` must pass; type hints everywhere.
- Google-style docstrings on every public symbol.
- Raise `DalilError` subclasses, never bare `Exception`.
- The decorated function's behavior and return value never change.
- The tracer always restores `sys.settrace`, even on exceptions.

## Data flow

1. `decorator.trace` captures the function metadata.
2. `flowchart` builds the static graph from the AST (`build_flowgraph` returns a deterministic `FlowGraph` with unique entry/exit and control-flow edges).
3. `tracer` records execution events while the function runs.
4. `complexity` estimates time / auxiliary space from the AST (static
   heuristics: loop nesting, halving patterns, early exits, self-recursion,
   and heap-growing data structures/comprehensions) and returns a
   `ComplexityResult`.
5. `latex` renders the function's AST as `algorithm2e` / `algorithmicx`
   LaTeX.
6. `report` (`generate_report`) renders `ExecutionHistory`, `FlowGraph` and
   `ComplexityResult` through the bundled Jinja2 template into a standalone
   HTML file: inline `<style>`, an inline SVG flowchart computed in pure
   Python from `FlowGraph` (so Graphviz is never required for reports), and
   the trace table. Jinja2 `autoescape=True` plus explicit `|e` filters and
   bounded `repr` escaping of locals prevent XSS, reinforced by a
   `Content-Security-Policy` meta tag blocking scripts and network loads.
   Template and filesystem failures raise `ReportError` with `cause`.
