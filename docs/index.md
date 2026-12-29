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
- **Report** — standalone HTML report (Jinja2).
- **LaTeX** — `algorithm2e` / `algorithmicx` output.

## Project status

Tracing, the flowchart graph model and its DOT / Mermaid / SVG renderers,
AST-based complexity estimation, and LaTeX export (`algorithm2e` /
`algorithmicx`) are implemented; the report layer still raises
`NotImplementedError`.

## Next steps

- [Architecture](architecture.md)
- [Usage](usage.md)
