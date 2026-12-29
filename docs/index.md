# Dalil

**Dalil** (Arabic for *guide*) is a Python library that makes code execution
understandable. A single decorator adds a visual flowchart, a line-by-line
execution trace, an algorithmic-complexity estimate, an HTML report, and a
LaTeX algorithm export to any function.

```python
import dalil


@dalil.trace
def binary_search(items, target): ...
```

## Features

- **Flowchart** — AST to DOT / Mermaid / SVG.
- **Tracing** — variables, branches and returns per executed line.
- **Complexity** — static time / space estimation.
- **CLI** — `dalil flowchart|complexity|trace` with rich output (optional `cli` extra).
- **Report** — standalone HTML report (Jinja2, inline CSS/SVG, escaped values).
- **LaTeX** — `algorithm2e` / `algorithmicx` output.

## Project status

Tracing, the flowchart graph model and its DOT / Mermaid / SVG renderers,
AST-based complexity estimation, LaTeX export (`algorithm2e` /
`algorithmicx`), standalone HTML report generation and the `dalil` CLI
(optional `cli` extra) are all implemented.

## Next steps

- [Architecture](architecture.md)
- [Usage](usage.md)
