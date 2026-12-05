# -*- coding: utf-8 -*-

from __future__ import annotations

import threading

from typing import TYPE_CHECKING, Generic, TypeVar

if TYPE_CHECKING:
    from typing import Callable, Sequence

    TimeFunc = Callable[[], float]

_dataT = TypeVar("_dataT")


def gap_wrapped(a: int, b: int, *, wrap: int = 65536) -> int:
    """
    Returns the gap between two numbers, acounting for unsigned integer wraparound.
    """
    return (b - (a + 1) + wrap) % wrap


def add_wrapped(a: int, b: int, *, wrap: int = 65536) -> int:
    """
    Returns the sum of two numbers, accounting for unsigned integer wraparound.
    """
    return (a + b) % wrap


class MultiDataEvent(Generic[_dataT]):
    """
    Something like the inverse of a Condition.  A 1-waiting-on-N type of object,
    with accompanying data object for convenience.
    """

    def __init__(self):
        self._items: list[_dataT] = []
        self._ready: threading.Event = threading.Event()

    @property
    def items(self) -> list[_dataT]:
        """A shallow copy of the currently ready objects."""
        return self._items.copy()

    def is_ready(self) -> bool:
        return self._ready.is_set()

    def _check_ready(self) -> None:
        if self._items:
            self._ready.set()
        else:
            self._ready.clear()

    def notify(self) -> None:
        # A stop notification must wake the waiter even with no ready decoder.
        self._ready.set()

    def wait(self, timeout: float | None = None) -> bool:
        self._check_ready()
        return self._ready.wait(timeout)

    def register(self, item: _dataT) -> None:
        # A decoder remains ready across many packets. Register it once; duplicates
        # otherwise leave phantom readiness after its buffer is emptied.
        if item not in self._items:
            self._items.append(item)
        self._ready.set()

    def unregister(self, item: _dataT) -> None:
        try:
            self._items.remove(item)
        except ValueError:
            pass
        self._check_ready()

    def clear(self) -> None:
        self._items.clear()
        self._ready.clear()
