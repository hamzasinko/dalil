"""Edge-case tests for static complexity estimation."""

from __future__ import annotations

import pytest

from dalil.complexity import ComplexityResult, estimate
from dalil.exceptions import ComplexityError, DalilError


def _empty() -> None:
    return None


def _if_only(x: int) -> int:
    if x > 0:
        return 1
    return 0


def _nested_loops(n: int) -> int:
    total = 0
    for i in range(n):
        for j in range(n):
            for k in range(n):
                total += i + j + k
    return total


def _while_halving(n: int) -> int:
    i = n
    steps = 0
    while i > 1:
        i = i // 2
        steps += 1
    return steps


def _recursive_linear(n: int) -> int:
    if n <= 0:
        return 0
    return 1 + _recursive_linear(n - 1)


def _recursive_branching(n: int) -> int:
    if n <= 1:
        return n
    return _recursive_branching(n - 1) + _recursive_branching(n - 2)


def _recursion_in_loop(n: int) -> int:
    if n <= 0:
        return 0
    for _ in range(n):
        _recursion_in_loop(n - 1)
    return n


def _recursive_with_loop(n: int) -> int:
    if n <= 0:
        return 0
    total = 0
    for i in range(n):
        total += i
    return total + _recursive_with_loop(n - 1)


def _nested_halving_loop(n: int) -> int:
    total = 0
    for i in range(n):
        j = n
        while j > 1:
            j //= 2
            total += i
    return total


async def _async_linear(n: int) -> int:
    total = 0
    for i in range(n):
        total += i
    return total


def _linear_search(items: list[int], target: int) -> int:
    for index, item in enumerate(items):
        if item == target:
            return index
    return -1


def _loop_with_break(items: list[int]) -> int:
    for item in items:
        if item < 0:
            break
    return 0


def _list_comprehension(n: int) -> list[int]:
    return [i * 2 for i in range(n)]


def _nested_list_comprehension(n: int) -> list[list[int]]:
    return [[i + j for j in range(n)] for i in range(n)]


def _triple_list_comprehension(n: int) -> list[list[list[int]]]:
    return [[[i + j + k for k in range(n)] for j in range(n)] for i in range(n)]


def _grown_by_append(n: int) -> list[int]:
    values: list[int] = []
    for i in range(n):
        values.append(i)
    return values


def test_empty_function_is_constant() -> None:
    result = estimate(_empty)
    assert result.time == "O(1)"
    assert result.space == "O(1)"


def test_branch_without_loop_is_constant() -> None:
    result = estimate(_if_only)
    assert result.time == "O(1)"


def test_nested_loops_detected() -> None:
    result = estimate(_nested_loops)
    assert result.time == "O(n^3)"
    assert "nested loops" in result.explanation.lower() or "3" in result.explanation


def test_while_halving_is_logarithmic() -> None:
    result = estimate(_while_halving)
    assert result.time == "O(log n)"


def test_recursive_linear() -> None:
    result = estimate(_recursive_linear)
    assert result.time == "O(n)"
    assert result.space == "O(n)"


def test_recursive_branching() -> None:
    result = estimate(_recursive_branching)
    assert result.time == "O(2^n)"


def test_recursion_in_loop_is_exponential() -> None:
    result = estimate(_recursion_in_loop)
    assert result.time == "O(2^n)"


def test_recursive_function_with_loop_uses_loop_depth() -> None:
    result = estimate(_recursive_with_loop)
    assert result.time == "O(n)"


def test_nested_loop_with_halving_pattern() -> None:
    result = estimate(_nested_halving_loop)
    assert result.time == "O(n^2)"


def test_async_function_supported() -> None:
    result = estimate(_async_linear)
    assert result.time == "O(n)"


def test_loop_early_return_is_reported() -> None:
    result = estimate(_linear_search)
    assert result.time == "O(n)"
    assert "early exit" in result.explanation.lower()


def test_loop_break_is_reported() -> None:
    result = estimate(_loop_with_break)
    assert result.time == "O(n)"
    assert "early exit" in result.explanation.lower()


def test_list_comprehension_uses_linear_space() -> None:
    result = estimate(_list_comprehension)
    assert result.space == "O(n)"


def test_nested_list_comprehension_uses_quadratic_space() -> None:
    result = estimate(_nested_list_comprehension)
    assert result.space == "O(n^2)"


def test_triple_list_comprehension_uses_cubic_space() -> None:
    result = estimate(_triple_list_comprehension)
    assert result.space == "O(n^3)"


def test_append_indicates_linear_space() -> None:
    result = estimate(_grown_by_append)
    assert result.space == "O(n)"


def test_lambda_is_constant() -> None:
    result = estimate(lambda x: x + 1)
    assert isinstance(result, ComplexityResult)
    assert result.time == "O(1)"


def test_builtin_raises_complexity_error() -> None:
    with pytest.raises(ComplexityError):
        estimate(len)
    with pytest.raises(DalilError):
        estimate(len)


def test_explanation_is_non_empty() -> None:
    result = estimate(_nested_loops)
    assert result.explanation
    assert "AST" in result.explanation or "ast" in result.explanation.lower()
