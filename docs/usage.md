# Usage

## Installation

```bash
pip install dalil
# optional extras
pip install "dalil[viz]" "dalil[cli]"
```

## Decorating a function

Bare form:

```python
import dalil


@dalil.trace
def sum_until(limit: int) -> int:
    total = 0
    i = 0
    while i < limit:
        total += i
        i += 1
    return total
```

Called form:

```python
@dalil.trace(report="out/report.html", latex=True)
def parse(text: str) -> dict: ...
```

Coroutine and generator functions are supported too: the history is
recorded while the coroutine is awaited, or while the generator is
iterated.

```python
@dalil.trace
async def fetch(url: str) -> str: ...
```

The wrapper keeps the original behavior, return value and metadata, and
adds the inspection API:

```python
sum_until(100)  # behaves exactly like the plain function
sum_until.history  # ExecutionHistory of the last call
graph = sum_until.flowchart()  # FlowGraph (entry/exit, branches, loops)
result = sum_until.complexity()  # ComplexityResult (static AST heuristic)
# result.time, result.space, result.explanation
sum_until.to_latex()  # str               (algorithm2e by default)
sum_until.to_latex(style="algorithmicx")
sum_until.report("o.html")  # str               -> writes o.html and returns "o.html"
```

## Building the pieces by hand

```python
from dalil import complexity, flowchart, latex, report, tracer

graph = flowchart.build_flowgraph(func)
dot = flowchart.to_dot(graph)
mermaid = flowchart.to_mermaid(graph)
svg = flowchart.to_svg(graph)  # requires the optional `viz` extra

result = complexity.estimate(func)  # ComplexityResult (static AST heuristic)
print(result.time, result.space, result.explanation)

history = tracer.ExecutionHistory(function="func")
event = tracer.LineEvent(lineno=4, event="line", locals_snapshot={"x": 1})
history.add(event)

with tracer.Tracer(func) as tr:  # records one event per line
    func(...)

report.generate_report(history, graph, result, "out/report.html")
algorithm = latex.to_latex(func)  # algorithm2e
algorithmicx_src = latex.to_latex(func, style="algorithmicx")
```

## Standalone HTML report

After calling a traced function, `func.report(path)` assembles the recorded
`ExecutionHistory` of the last call, `func.flowchart()` and
`func.complexity()` into a single HTML file and returns `str(path)`:

```python
import dalil


@dalil.trace
def linear_sum(n: int) -> int:
    total = 0
    for i in range(n):
        total += i
    return total


result = linear_sum(10)  # 45; behavior and return value are unchanged
path = linear_sum.report("reports/sum.html")  # creates reports/ if missing
```

- **Self-contained**: all CSS lives in a single `<style>` block and the
  flowchart is drawn as inline SVG directly from `FlowGraph` in Python.
  Graphviz (`dot` or the `graphviz` Python package) is **not** needed for
  the HTML report, and there are no external scripts, stylesheets, fonts,
  images or JavaScript at all (plus DOT source under a `<details>` fold).
- **Sections**: complexity (time, space, explanation), flowchart (SVG with
  orthogonal connectors routed to avoid overlapping lines, plus collapsible
  nodes/edges tables and DOT source), LaTeX algorithm (ready-to-paste
  `algorithm2e` and `algorithmicx` bodies, their required preambles, and
  collapsible complete compilable documents), and execution history (line,
  event kind, and locals snapshot per step, with call/return/exception badges).
  A report generated before any call still renders, showing a friendly
  empty-history notice.
- **XSS-safe**: Jinja2 runs with `autoescape=True` and `StrictUndefined`, the
  template also applies explicit `|e` filters on user values, local variable
  values use a bounded, newline-free safe `repr` (truncated at 300 characters,
  resilient to broken `__repr__`), and a `<meta>` `Content-Security-Policy`
  (`default-src 'none'; style-src 'unsafe-inline'`) blocks scripts and
  network fetches even if someone opens the file from disk.
- **Filesystem**: files are written as UTF-8 (parent directories are created
  with `parents=True, exist_ok=True`). Template errors or write failures raise
  `ReportError` (a `DalilError` subclass) with the original exception in
  `exc.cause`.
## Command line interface

The `dalil` command is installed with the optional `cli` extra:

```bash
pip install "dalil[cli]"
dalil flowchart path/to/file.py my_function
dalil flowchart path/to/file.py my_function --format dot
dalil complexity path/to/file.py my_function
dalil trace path/to/file.py my_function --args "[5]" --kwargs '{"debug": true}'
```

Each command prints a rich panel or table. The exit codes are stable:
`0` on success, `1` on a runtime error (missing file, unknown function,
failing call, ...) and `2` on a usage error (bad arguments, invalid JSON).

## Error handling

```python
from dalil.exceptions import DalilError

try:
    ...
except DalilError as exc:
    print(exc.message, exc.cause)
```

## Status

The tracer layer is implemented: `Tracer` records `LineEvent`s into an
`ExecutionHistory` and always restores `sys.settrace`. `flowchart.build_flowgraph`
is implemented (AST to `FlowGraph` with deterministic entry/exit/branches/loops)
together with the renderers: `to_dot`, `to_mermaid` and `to_svg` (the latter
needs the optional `graphviz` extra). `complexity.estimate` is implemented as a
static AST heuristic (loop nesting, halving patterns, early exits, self-recursion,
and auxiliary data structures). Time and space estimates are structural
heuristics, not runtime measurements: loop nesting justifies polynomial time
classes, halving patterns justify `O(log n)`, recursion justifies `O(n)` or
branching-recursion estimates, and comprehensions/construction calls justify
auxiliary-space estimates. The explanation returned by `ComplexityResult`
identifies the AST structures used. `latex.to_latex` exports the function as
an `algorithm2e` or `algorithmicx` listing (AST-based, with LaTeX escaping).
`report.generate_report` and `TracedFunction.report` produce a standalone,
XSS-escaped HTML report with inline CSS and an inline SVG flowchart. The
`dalil` command line interface is implemented behind the optional `cli` extra
(`rich`). All layers are implemented.
