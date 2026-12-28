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
sum_until.report("o.html")  # str             -> NotImplementedError (stub)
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
The remaining layer (report) is still a skeleton and raises
`NotImplementedError`.
