from __future__ import annotations

import platform
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from client import CentralControlClient


class NetworkWorker(QObject):
    pairFinished = Signal(bool, dict, str)
    syncFinished = Signal(bool, dict, str)
    unpairFinished = Signal(bool, str)
    diagnosticsFinished = Signal(str, bool, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._active = True

    def shutdown(self) -> None:
        self._active = False

    def pair(self, server_url: str, payload: dict[str, Any]) -> None:
        self._run(
            lambda: CentralControlClient(server_url).pair(payload),
            lambda data: self.pairFinished.emit(True, data, ""),
            lambda error: self.pairFinished.emit(False, {}, error),
        )

    def sync(self, server_url: str, token: str, payload: dict[str, Any]) -> None:
        self._run(
            lambda: CentralControlClient(server_url, token).sync(payload),
            lambda data: self.syncFinished.emit(True, data, ""),
            lambda error: self.syncFinished.emit(False, {}, error),
        )

    def unpair(self, server_url: str, token: str) -> None:
        def request() -> dict:
            CentralControlClient(server_url, token).unpair()
            return {}

        self._run(
            request,
            lambda _data: self.unpairFinished.emit(True, ""),
            lambda error: self.unpairFinished.emit(False, error),
        )

    def upload_diagnostics(
        self,
        command_id: str,
        server_url: str,
        token: str,
        payload: dict[str, Any],
    ) -> None:
        self._run(
            lambda: CentralControlClient(server_url, token).upload_diagnostics(payload),
            lambda _data: self.diagnosticsFinished.emit(command_id, True, ""),
            lambda error: self.diagnosticsFinished.emit(command_id, False, error),
        )

    @staticmethod
    def platform_name() -> str:
        return f"{platform.system()} {platform.release()} {platform.machine()}"

    def _run(
        self,
        request: Callable[[], dict[str, Any]],
        on_success: Callable[[dict[str, Any]], None],
        on_error: Callable[[str], None],
    ) -> None:
        def target() -> None:
            try:
                result = request()
                if self._active:
                    on_success(result)
            except Exception as exc:
                if self._active:
                    on_error(str(exc))

        threading.Thread(target=target, daemon=True).start()
