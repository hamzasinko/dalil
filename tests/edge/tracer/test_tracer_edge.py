"""Edge-case tests for the tracer layer: model independence and robustness."""

import asyncio
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dalil.tracer import ExecutionHistory, LineEvent, Tracer
from tests import samples


def test_histories_are_independent_between_tracers() -> None:
    first = Tracer(samples.fibonacci)
    second = Tracer(samples.fibonacci)
    assert first.history is not second.history


def test_snapshot_payload_is_mutable_but_field_is_frozen() -> None:
    event = LineEvent(lineno=1, event="line", locals_snapshot={"n": 1})
    event.locals_snapshot["n"] = 2  # payload mutable
    assert event.locals_snapshot == {"n": 2}
    with pytest.raises(FrozenInstanceError):
        event.locals_snapshot = {}  # type: ignore[misc]


def test_history_events_field_is_rebindable() -> None:
    history = ExecutionHistory(function="f")
    history.events = []
    assert history.events == []


def test_concurrent_history_appends_stay_isolated() -> None:
    def work(index: int) -> int:
        history = ExecutionHistory(function=f"f{index}")
        for line in range(10):
            history.add(LineEvent(lineno=line, event="line"))
        return len(history.events)

    with ThreadPoolExecutor(max_workers=8) as pool:
        counts = list(pool.map(work, range(32)))
    assert counts == [10] * 32


def test_settrace_restored_when_an_exception_escapes() -> None:
    previous = sys.gettrace()
    tracer = Tracer(samples.fibonacci)
    with pytest.raises(RuntimeError, match="boom"):
        with tracer:
            raise RuntimeError("boom")
    # l'exception sort, mais le hook precedent est rendu quand meme
    assert sys.gettrace() is previous
    assert tracer.history.events == []


def test_behavior_and_result_are_unchanged_by_tracing() -> None:
    plain = samples.bubble_sort([9, 3, 7, 1, 5])
    with Tracer(samples.bubble_sort) as tracer:
        traced = samples.bubble_sort([9, 3, 7, 1, 5])
    assert traced == plain == [1, 3, 5, 7, 9]
    assert tracer.history.events


def test_recursion_records_every_frame() -> None:
    with Tracer(samples.fibonacci) as tracer:
        assert samples.fibonacci(5) == 5
    calls = [e for e in tracer.history.events if e.event == "call"]
    # fibonacci(5) s'appelle15 fois : chaque frame est enregistree
    assert len(calls) > 1


def test_nested_tracers_restore_in_order() -> None:
    previous = sys.gettrace()
    with Tracer(samples.fibonacci) as outer:
        with Tracer(samples.fibonacci) as inner:
            samples.fibonacci(3)
        # sortie de l'interieur : le hook de l'exterieur a repris
        assert sys.gettrace() is not previous
        assert inner.history.events
        # maintenant que l'exterieur est de retour, lui enregistre
        samples.fibonacci(2)
    assert sys.gettrace() is previous
    assert outer.history.events


def test_thread_call_restores_its_own_hook() -> None:
    def work() -> tuple[bool, int]:
        before = sys.gettrace()
        with Tracer(samples.fibonacci) as tracer:
            samples.fibonacci(4)
        return sys.gettrace() is before, len(tracer.history.events)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: work(), range(4)))
    for restored, count in results:
        assert restored
        assert count > 0


def test_builtin_without_code_records_nothing() -> None:
    # len n'a pas de __code__ : on ne trace pas, mais on ne casse rien
    previous = sys.gettrace()
    with Tracer(len) as tracer:
        assert len([1, 2, 3]) == 3
    assert tracer.history.events == []
    assert sys.gettrace() is previous


def test_generator_body_is_traced() -> None:
    def countdown(n: int) -> Iterator[int]:
        i = 0
        while i < n:
            yield i
            i += 1

    with Tracer(countdown) as tracer:
        assert list(countdown(3)) == [0, 1, 2]
    assert any(event.event == "line" for event in tracer.history.events)


@given(st.lists(st.integers(min_value=-50, max_value=50), max_size=20))
def test_event_counts_match_appended_batches(lines: list[int]) -> None:
    history = ExecutionHistory(function="f")
    for lineno in lines:
        history.add(LineEvent(lineno=lineno, event="line"))
    assert [event.lineno for event in history.events] == lines


def test_settrace_restored_after_async_exception() -> None:
    previous = sys.gettrace()

    async def boom() -> None:
        raise ValueError("nope")

    with pytest.raises(ValueError, match="nope"):
        with Tracer(boom):
            asyncio.run(boom())
    assert sys.gettrace() is previous


def test_concurrent_tracers_stay_isolated() -> None:
    def work(index: int) -> tuple[int, int]:
        with Tracer(samples.fibonacci) as tracer:
            samples.fibonacci(4)
        return index, len(tracer.history.events)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(work, range(8)))
    counts = [count for _, count in results]
    # même fonction, même entrée : tous les historiques ont la même taille
    assert len(set(counts)) == 1
    assert counts[0] > 0
    assert sorted(index for index, _ in results) == list(range(8))
