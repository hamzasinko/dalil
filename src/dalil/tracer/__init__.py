"""Line-by-line execution tracing layer.

This layer models the events collected while a function runs: one
:class:`LineEvent` per executed line, gathered into an
:class:`ExecutionHistory` by the :class:`Tracer` context manager. The
tracer must always restore ``sys.settrace``, even when an exception
escapes the traced call.

Attributes:
    LineEvent: A single recorded execution event.
    ExecutionHistory: Ordered events of one function execution.
    Tracer: Context manager collecting events for one call.
"""

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from time import time
from types import CodeType, FrameType, TracebackType
from typing import Any, Literal, Optional

from dalil._types import FuncT, TraceEventName

__all__ = ["LineEvent", "ExecutionHistory", "Tracer"]

# signature d'un hook sys.settrace (global ou local), auto-référente
_Hook = Callable[[FrameType, TraceEventName, Any], Optional["_Hook"]]


@dataclass(frozen=True)
class LineEvent:
    """A single execution event recorded on one source line.

    Args:
        lineno: Source line number that produced the event.
        event: Kind of tracing event (``line``, ``return``, ...).
        locals_snapshot: Copy of the local variables at that moment.
        timestamp: Unix time at which the event was recorded.

    Attributes:
        lineno: Source line number that produced the event.
        event: Kind of tracing event.
        locals_snapshot: Copy of the local variables.
        timestamp: Unix time of the event.
    """

    lineno: int
    event: TraceEventName
    locals_snapshot: dict[str, object] = field(default_factory=dict)
    timestamp: float = field(default_factory=time)


@dataclass
class ExecutionHistory:
    """Ordered events recorded during one function execution.

    Args:
        function: Qualified name of the traced function.
        events: Recorded events, in execution order.

    Attributes:
        function: Qualified name of the traced function.
        events: Recorded events, in execution order.
    """

    function: str = "<unknown>"
    events: list[LineEvent] = field(default_factory=list)

    def add(self, event: LineEvent) -> None:
        """Append ``event`` to the recorded history.

        Args:
            event: The event to record.
        """
        self.events.append(event)


class Tracer:
    """Context manager collecting events for one function call.

    Entering the context installs a trace hook that only watches the
    frames of ``func``; every other frame is left alone. Leaving the
    context restores the previous hook, exception or not, so tools
    like coverage or pdb keep working exactly as before.

    Args:
        func: The function whose execution is being traced.
        max_events: Maximum number of events kept in memory, ``None``
            for an unbounded history.

    Attributes:
        func: The function whose execution is being traced.
        history: History populated during the ``with`` block.
        max_events: The configured event cap, if any.
    """

    def __init__(self, func: FuncT, max_events: Optional[int] = None) -> None:
        """Initialize the tracer for ``func``.

        Args:
            func: The function whose execution is being traced.
            max_events: Maximum number of events to record.
        """
        self.func = func
        self.max_events = max_events
        self.history = ExecutionHistory(
            function=getattr(func, "__qualname__", "<unknown>")
        )
        # pas de __code__ chez les builtins → rien à tracer, on laisse tomber
        self._code: Optional[CodeType] = getattr(func, "__code__", None)
        self._previous: Optional[_Hook] = None
        self._hook: Optional[_Hook] = None
        self._active = False

    def __enter__(self) -> "Tracer":
        """Start collecting events.

        Returns:
            This tracer, so the ``with`` block can bind it.
        """
        self._previous = sys.gettrace()
        self._active = True
        self._hook = self._global_trace
        if self._code is not None:
            sys.settrace(self._hook)
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_value: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> Literal[False]:
        """Stop collecting events and restore the previous trace hook.

        Args:
            exc_type: Type of the exception leaving the block, if any.
            exc_value: Exception leaving the block, if any.
            traceback: Traceback of the exception, if any.

        Returns:
            ``False`` so exceptions are never swallowed.
        """
        if self._active:
            self._active = False
            # fenêtres entremêlées : on ne restaure que si le notre
            # est toujours celui en place, sinon c'est à l'autre de le faire
            if sys.gettrace() is self._hook:
                sys.settrace(self._resolve_previous())
        return False

    def _resolve_previous(self) -> Optional[_Hook]:
        """Walk past the hooks of tracers that already closed.

        Returns:
            The nearest previous hook that is still meaningful.
        """
        previous = self._previous
        while previous is not None:
            owner = getattr(previous, "__self__", None)
            if isinstance(owner, Tracer) and not owner._active:
                previous = owner._previous
            else:
                break
        return previous

    def _global_trace(
        self, frame: FrameType, event: TraceEventName, arg: Any
    ) -> Optional[_Hook]:
        """React to a freshly started frame.

        Frames of the traced function get a local hook and a ``call``
        record; every other frame is ignored.

        Args:
            frame: The frame that just started.
            event: Kind of event, always ``"call"`` here.
            arg: Argument passed at the call, unused.

        Returns:
            The local hook to use for ``frame``, or ``None``.
        """
        if frame.f_trace is not None:
            # reprise d'un générateur déjà suivi par une autre fenêtre :
            # son hook local continue, on n'enregistre pas de son côté
            return None
        if frame.f_code is self._code:
            self._record(frame, "call")
            return self._make_local()
        return None

    def _make_local(self) -> _Hook:
        """Build the local hook used on the traced frames.

        Returns:
            A local hook that records while the window is open.
        """

        def local(frame: FrameType, event: TraceEventName, arg: Any) -> Optional[_Hook]:
            """Record the event, then keep the frame."""
            if self._active and event in ("line", "return", "exception"):
                self._record(frame, event)
            # fenêtre fermée : plus rien à faire sur cette frame
            return local if self._active else None

        return local

    def _record(self, frame: FrameType, event: TraceEventName) -> None:
        """Append one event to the history, unless the cap is reached.

        Args:
            frame: Frame producing the event.
            event: Kind of event being recorded.
        """
        if self.max_events is not None and len(self.history.events) >= self.max_events:
            return
        self.history.add(
            LineEvent(
                lineno=frame.f_lineno,
                event=event,
                locals_snapshot=dict(frame.f_locals),
            )
        )
