"""Диспетчер: безопасный вызов кода в главном потоке Tkinter.

Tkinter не потокобезопасен, а горячие клавиши и трей работают в своих
потоках. Все действия с GUI складываются в очередь и выполняются из
периодического ``after``-колбэка главного потока.
"""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from typing import Any, Callable, Tuple

LOGGER = logging.getLogger(__name__)

Task = Tuple[Callable[..., Any], Tuple[Any, ...], dict]


class Dispatcher:
    """Очередь задач, исполняемых в главном потоке."""

    def __init__(self, root: tk.Misc, interval_ms: int = 40) -> None:
        self._root = root
        self._interval = max(10, int(interval_ms))
        self._queue: "queue.Queue[Task]" = queue.Queue()
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._root.after(self._interval, self._poll)

    def stop(self) -> None:
        self._running = False

    def call_soon(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Потокобезопасно ставит задачу в очередь главного потока."""
        self._queue.put((func, args, kwargs))

    def _poll(self) -> None:
        if not self._running:
            return
        while True:
            try:
                func, args, kwargs = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args, **kwargs)
            except Exception:  # noqa: BLE001 - одна задача не должна убивать цикл
                LOGGER.exception("Ошибка в задаче главного потока")
        if self._running:
            self._root.after(self._interval, self._poll)
