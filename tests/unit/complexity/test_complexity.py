"""Nominal tests for the complexity public API."""

from dataclasses import FrozenInstanceError

import pytest

from dalil.complexity import ComplexityResult, estimate
from tests import samples


def test_complexity_result_creation_and_equality() -> None:
    first = ComplexityResult(time="O(n)", space="O(1)", explanation="one loop")
    second = ComplexityResult(time="O(n)", space="O(1)", explanation="one loop")
    assert first == second
    assert first.time == "O(n)"
    assert first.space == "O(1)"
    assert first.explanation == "one loop"


def test_complexity_result_defaults() -> None:
    result = ComplexityResult()
    assert result.time == "unknown"
    assert result.space == "unknown"
    assert result.explanation == ""


def test_complexity_result_is_frozen() -> None:
    result = ComplexityResult()
    with pytest.raises(FrozenInstanceError):
        result.time = "O(n)"  # type: ignore[misc]


def test_estimate_constant_time() -> None:
    def identity(x: int) -> int:
        """Return ``x`` unchanged."""
        return x

    result = estimate(identity)
    assert result.time == "O(1)"
    assert result.space == "O(1)"


def test_estimate_detects_linear_time() -> None:
    result = estimate(samples.linear_sum)
    assert result.time == "O(n)"
    assert result.space == "O(1)"


def test_estimate_detects_quadratic_time() -> None:
    result = estimate(samples.bubble_sort)
    assert result.time == "O(n^2)"
    assert result.space == "O(n)"


def test_estimate_detects_logarithmic_time() -> None:
    result = estimate(samples.binary_search)
    assert result.time == "O(log n)"


def test_estimate_detects_recursion() -> None:
    result = estimate(samples.fibonacci)
    assert result.time in {"O(n)", "O(2^n)"}
    assert result.space == "O(n)"


def test_estimate_explanation_mentions_the_dominant_construct() -> None:
    result = estimate(samples.bubble_sort)
    assert "loop" in result.explanation.lower()
    assert result.time == "O(n^2)"
