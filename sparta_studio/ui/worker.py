"""Background QThread worker for non-blocking heavy 3D operations (Section 25)."""

from __future__ import annotations

import threading
import traceback
from typing import Any, Callable

from sparta_studio.app_info import friendly_error, write_error_log
from sparta_studio.qt_compat import QtCore

QThread = QtCore.QThread
Signal = QtCore.Signal


class StudioWorker(QThread):
    finishedOk = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int, str)

    def __init__(self, fn: Callable[..., Any], *args: Any, pass_controls: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._pass_controls = pass_controls
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            if self._pass_controls:
                self._kwargs["progress_cb"] = lambda cur, tot, msg="": self.progress.emit(int(cur), int(tot), str(msg))
                self._kwargs["cancel_event"] = self.cancel_event
            result = self._fn(*self._args, **self._kwargs)
            self.finishedOk.emit(result)
        except Exception as exc:
            write_error_log(getattr(self._fn, "__name__", "operation"), traceback.format_exc())
            self.failed.emit(friendly_error(exc))
