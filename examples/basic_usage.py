"""Basic usage of Dalil: a small shopping-cart app traced with ``@dalil.trace``.

Run from the project root::

    python examples/basic_usage.py

Outputs (DOT, Mermaid, LaTeX, HTML report) are written under ``dalil_output/``.
After installing Graphviz (``winget install -e --id GnuWin32.Graphviz``),
rerun to also produce ``flowchart.svg``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import dalil
from dalil.exceptions import FlowchartError
from dalil.flowchart import to_dot, to_mermaid, to_svg

OUT = Path("dalil_output")
OUT.mkdir(exist_ok=True)


# --- 1. Your own application code, decorated with @dalil.trace -------------


@dalil.trace
def find_price(catalog: list[tuple[str, int]], name: str) -> int:
    """Return the price of `name` in a catalog sorted by name, or -1."""
    low, high = 0, len(catalog) - 1
    while low <= high:
        mid = (low + high) // 2
        current, price = catalog[mid]
        if current == name:
            return price
        if current < name:
            low = mid + 1
        else:
            high = mid - 1
    return -1


@dalil.trace
def cart_total(prices: list[int], tax_percent: int) -> int:
    """Return the sum of prices plus tax."""
    subtotal = 0
    for price in prices:
        subtotal += price
    return subtotal + subtotal * tax_percent // 100


@dalil.trace
async def fetch_coupon(code: str) -> int:
    """Look up a coupon discount (simulated async I/O)."""
    await asyncio.sleep(0)
    return 5 if code == "SAVE5" else 0


@dalil.trace
def installments(total: int, months: int) -> Iterator[int]:
    """Split `total` into `months` payments."""
    while months > 0:
        yield total // months
        total -= total // months
        months -= 1


# --- 2. Use the app normally: behavior is unchanged -------------------------

catalog = [("apple", 2), ("banana", 3), ("cherry", 5), ("date", 4)]
price = find_price(catalog, "cherry")
total = cart_total([price, 3, 4], 10)
discount = asyncio.run(fetch_coupon("SAVE5"))
payments = list(installments(total - discount, 3))

print(f"price of cherry: {price}")
print(f"cart total with 10% tax: {total}, coupon: {discount}, payments: {payments}")

# --- 3. See what happened line by line -------------------------------------

print(f"\nSteps recorded for find_price: {len(find_price.history.events)}")
for event in find_price.history.events[:6]:
    print(f"  line {event.lineno:<3} {event.event:<7} {event.locals_snapshot}")

# --- 4. Get the complexity estimate ----------------------------------------

for func in (find_price, cart_total, fetch_coupon, installments):
    result = func.complexity()
    print(f"complexity({func.__name__}): time={result.time}, space={result.space}")
    print(f"  why: {result.explanation}")

# --- 5. Export the flowchart in three formats (incl. SVG) ------------------

graph = find_price.flowchart()
print(f"\nflowchart: {len(graph.nodes)} nodes, {len(graph.edges)} edges")

(OUT / "flowchart.dot").write_text(to_dot(graph), encoding="utf-8")
(OUT / "flowchart.mmd").write_text(to_mermaid(graph), encoding="utf-8")
print("DOT written to:", (OUT / "flowchart.dot").resolve())
print("Mermaid written to:", (OUT / "flowchart.mmd").resolve())

try:
    svg = to_svg(graph)
    svg_path = OUT / "flowchart.svg"
    svg_path.write_text(svg, encoding="utf-8")
    print("SVG written to:", svg_path.resolve(), "(open it in a browser)")
except FlowchartError as exc:
    print("SVG not rendered:", exc)
    print("Install Graphviz with: winget install -e --id GnuWin32.Graphviz")
    print("Then reopen a terminal and rerun this script.")

# --- 6. Export LaTeX algorithms (algorithm2e and algorithmicx) -------------


@dalil.trace
def fib(n: int) -> int:
    """Return the n-th Fibonacci number (naive recursion)."""
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


fib(10)
print("\n--- fib.to_latex() [algorithm2e] ---")
print(fib.to_latex())  # algorithm2e
print("\n--- fib.to_latex(style='algorithmicx') ---")
print(fib.to_latex(style="algorithmicx"))  # algorithmicx

# Save standalone .tex documents you can compile with pdflatex.
for name, body, packages in [
    (
        "find_price_algorithm2e",
        find_price.to_latex(style="algorithm2e"),
        "algorithm2e",
    ),
    (
        "find_price_algorithmicx",
        find_price.to_latex(style="algorithmicx"),
        "algorithm,algpseudocode",
    ),
    ("fib_algorithm2e", fib.to_latex(), "algorithm2e"),
    (
        "fib_algorithmicx",
        fib.to_latex(style="algorithmicx"),
        "algorithm,algpseudocode",
    ),
]:
    doc = (
        "\\documentclass{article}\n"
        f"\\usepackage{{{packages}}}\n"
        "\\begin{document}\n"
        f"{body}\\end{{document}}\n"
    )
    tex_path = OUT / f"{name}.tex"
    tex_path.write_text(doc, encoding="utf-8")
    print("LaTeX written to:", tex_path.resolve())

# --- 7. Build a standalone HTML report --------------------------------------

report_path = find_price.report(str(OUT / "report.html"))
print("\nStandalone HTML report written to:", report_path)
print("It contains the inline SVG flowchart, complexity, execution history,")
print("and ready-to-paste algorithm2e / algorithmicx LaTeX sources.")
