"""Background task worker (QThread) used for analysis, rendering, export and library indexing."""

from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

logger = logging.getLogger(__name__)


class TaskWorker(QThread):
    """Runs ``fn(progress_callback)`` in a worker thread and reports the result."""

    progressed = Signal(int, str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[Callable[[int, str], None]], Any], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:  # noqa: D401 - Qt override
        try:
            result = self._fn(lambda pct, msg: self.progressed.emit(int(pct), str(msg)))
            self.succeeded.emit(result)
        except Exception as exc:  # noqa: BLE001 - report everything to the UI
            logger.exception("Background task failed")
            self.failed.emit(f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}")
