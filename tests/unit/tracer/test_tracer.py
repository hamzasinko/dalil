"""Nominal tests for the tracer public API: models, window and hooks."""

import asyncio
import sys
from collections.abc import AsyncIterator
from dataclasses import FrozenInstanceError
from types import FrameType

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dalil.tracer import ExecutionHistory, LineEvent, Tracer
from tests import samples


def test_line_event_creation_and_equality() -> None:
    first = LineEvent(lineno=4, event="line", locals_snapshot={"n": 3}, timestamp=1.5)
    second = LineEvent(lineno=4, event="line", locals_snapshot={"n": 3}, timestamp=1.5)
    assert first == second
    assert first.lineno == 4
    assert first.event == "line"
    assert first.locals_snapshot == {"n": 3}
    assert first.timestamp == 1.5


def test_line_event_inequality() -> None:
    first = LineEvent(lineno=1, event="call")
    second = LineEvent(lineno=2, event="call")
    assert first != second


def test_line_event_defaults() -> None:
    event = LineEvent(lineno=1, event="call")
    assert event.locals_snapshot == {}
    assert isinstance(event.timestamp, float)


def test_line_event_is_frozen() -> None:
    event = LineEvent(lineno=1, event="call")
    with pytest.raises(FrozenInstanceError):
        event.lineno = 2  # type: ignore[misc]


def test_execution_history_creation_and_equality() -> None:
    first = ExecutionHistory(function="f")
    second = ExecutionHistory(function="f")
    assert first == second
    assert first.events == []
    assert second.events == []


def test_execution_history_defaults() -> None:
    history = ExecutionHistory()
    assert history.function == "<unknown>"
    assert history.events == []


def test_execution_history_instances_do_not_share_events() -> None:
    first = ExecutionHistory(function="f")
    second = ExecutionHistory(function="f")
    first.add(LineEvent(lineno=1, event="call"))
    assert first.events != []
    assert second.events == []


def test_execution_history_add_appends_in_order() -> None:
    history = ExecutionHistory(function="f")
    events = [LineEvent(lineno=i, event="line") for i in range(3)]
    for event in events:
        history.add(event)
    assert history.events == events


def test_tracer_initializes_an_empty_history() -> None:
    tracer = Tracer(samples.fibonacci)
    assert tracer.func is samples.fibonacci
    assert isinstance(tracer.history, ExecutionHistory)
    assert tracer.history.function == "fibonacci"
    assert tracer.history.events == []


def test_tracer_enter_returns_self_and_installs_a_hook() -> None:
    tracer = Tracer(samples.fibonacci)
    previous = sys.gettrace()
    with tracer as entered:
        assert entered is tracer
        # le hook tourne pendant le bloc...
        assert sys.gettrace() is not previous
    # ...et il est bien rendu à la sortie
    assert sys.gettrace() is previous


def test_tracer_exit_without_enter_is_harmless() -> None:
    # cas limite : on n'a jamais ouvert la fenêtre, rien à restaurer
    previous = sys.gettrace()
    tracer = Tracer(samples.fibonacci)
    assert tracer.__exit__(None, None, None) is False
    assert sys.gettrace() is previous


@given(st.dictionaries(st.text(max_size=5), st.integers(), max_size=5))
def test_line_event_stores_the_given_snapshot(data: dict[str, object]) -> None:
    event = LineEvent(lineno=1, event="line", locals_snapshot=data)
    assert event.locals_snapshot == data


def test_tracer_collects_line_events() -> None:
    with Tracer(samples.fibonacci) as tracer:
        samples.fibonacci(5)
    assert tracer.history.events
    assert any(event.event == "line" for event in tracer.history.events)


def test_tracer_records_locals() -> None:
    with Tracer(samples.fibonacci) as tracer:
        samples.fibonacci(5)
    snapshots = [event.locals_snapshot for event in tracer.history.events]
    assert any("n" in snapshot for snapshot in snapshots)


@given(st.integers(min_value=1, max_value=40))
def test_max_events_caps_the_history(limit: int) -> None:
    # mémoire bornée : on ne dépasse jamais la limite demandée
    tracer = Tracer(samples.bubble_sort, max_events=limit)
    with tracer:
        samples.bubble_sort([5, 1, 4, 2, 3])
    assert 0 < len(tracer.history.events) <= limit


def test_global_hook_records_only_target_frames() -> None:
    box: list[FrameType] = []

    def target() -> None:
        # sys._getframe nous donne la frame sans passer par settrace
        box.append(sys._getframe())

    target()
    box[0].f_trace = None  # frame vierge, comme un premier appel
    tracer = Tracer(target)
    local = tracer._global_trace(box[0], "call", None)

    assert local is not None
    assert [e.event for e in tracer.history.events] == ["call"]
    # une frame qui n'appartient pas à target, on la laisse tranquille
    assert tracer._global_trace(sys._getframe(), "call", None) is None
    assert len(tracer.history.events) == 1


def test_global_hook_ignores_frames_already_followed() -> None:
    # reprise de générateur : la frame arrive avec un f_trace en place,
    # le hook global n'enregistre rien et ne prend pas la main
    box: list[FrameType] = []

    def target() -> None:
        box.append(sys._getframe())

    target()
    tracer = Tracer(target)
    assert tracer._global_trace(box[0], "call", None) is None
    assert tracer.history.events == []


def test_global_hook_returns_none_for_foreign_frames() -> None:
    tracer = Tracer(samples.fibonacci)
    # une frame qui n'appartient pas à fibonacci : on ne la prend pas
    assert tracer._global_trace(sys._getframe(), "call", None) is None
    assert tracer.history.events == []


def test_global_hook_ignores_functions_without_code() -> None:
    # len n'a pas de __code__ : le hook ne peut rien reconnaître
    tracer = Tracer(len)
    assert tracer._global_trace(sys._getframe(), "call", None) is None
    assert tracer.history.events == []


def test_local_hook_records_while_the_window_is_open() -> None:
    box: list[FrameType] = []

    def target() -> None:
        box.append(sys._getframe())

    target()
    box[0].f_trace = None  # frame vierge
    tracer = Tracer(target)
    local = tracer._global_trace(box[0], "call", None)
    assert local is not None

    tracer._active = True
    local(box[0], "line", None)
    local(box[0], "return", None)
    local(box[0], "call", None)  # un appel n'est pas un événement local
    tracer._active = False
    # fenêtre fermée : la frame est rendue, plus d'enregistrement
    local(box[0], "line", None)

    assert [e.event for e in tracer.history.events] == ["call", "line", "return"]


def test_record_stops_at_the_event_cap() -> None:
    box: list[FrameType] = []

    def target() -> None:
        box.append(sys._getframe())

    target()
    box[0].f_trace = None  # frame vierge
    tracer = Tracer(target, max_events=1)
    local = tracer._global_trace(box[0], "call", None)
    assert local is not None

    tracer._active = True
    local(box[0], "line", None)
    tracer._active = False

    # le premier événement passe, tous les suivants sont jetés
    assert [e.event for e in tracer.history.events] == ["call"]


def test_exit_restores_the_saved_hook_when_called_directly() -> None:
    # même sans bloc with, __exit__ rend l'hook enregistré à l'identique
    previous = sys.gettrace()
    tracer = Tracer(samples.fibonacci)
    tracer._active = True
    tracer._hook = previous
    tracer._previous = previous
    assert tracer.__exit__(None, None, None) is False
    assert sys.gettrace() is previous
    assert tracer._active is False


def test_tracer_records_async_execution() -> None:
    async def add(a: int, b: int) -> int:
        await asyncio.sleep(0)
        return a + b

    with Tracer(add) as tracer:
        assert asyncio.run(add(2, 3)) == 5
    assert tracer.history.events
    assert any(event.event == "line" for event in tracer.history.events)


def test_tracer_records_async_generator() -> None:
    async def counter(n: int) -> AsyncIterator[int]:
        for i in range(n):
            await asyncio.sleep(0)
            yield i

    async def collect() -> list[int]:
        return [value async for value in counter(3)]

    with Tracer(counter) as tracer:
        assert asyncio.run(collect()) == [0, 1, 2]
    assert tracer.history.events
