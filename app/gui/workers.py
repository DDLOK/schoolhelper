"""Background execution. Network/scraping/maths never run on the GUI thread."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)


class Worker(QThread):
    """Runs `fn(progress, should_cancel)` off the GUI thread.

    Signals (delivered on the GUI thread): progress(str), succeeded(object), failed(str).
    """

    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[Callable[[str], None], Callable[[], bool]], Any], parent=None):
        super().__init__(parent)
        self._fn = fn
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            result = self._fn(self.progress.emit, self._cancel.is_set)
        except Exception:
            log.exception("Background task failed")
            self.failed.emit("Something went wrong in a background task — see the log file for details.")
            return
        self.succeeded.emit(result)


class WorkerPool:
    """Keeps references to running workers (a QThread must not be garbage-collected while running)."""

    def __init__(self) -> None:
        self._running: set[Worker] = set()

    def start(self, worker: Worker) -> Worker:
        self._running.add(worker)
        worker.finished.connect(lambda w=worker: self._running.discard(w))
        worker.start()
        return worker

    def cancel_all_and_wait(self, timeout_ms: int = 5000) -> None:
        for w in list(self._running):
            w.cancel()
        for w in list(self._running):
            w.wait(timeout_ms)
