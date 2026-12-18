from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path


class SysfsPhotoelectricSensor:
    """Debounced GPIO105 reader for the project's opto-isolated sensor input."""

    def __init__(
        self,
        value_path: Path,
        active_level: int,
        on_active: Callable[[], None],
        on_clear: Callable[[], None],
        on_error: Callable[[str], None],
        poll_ms: int = 5,
        debounce_ms: int = 30,
    ) -> None:
        if active_level not in {0, 1}:
            raise ValueError("active_level must be 0 or 1")
        self.value_path = value_path
        self.active_level = active_level
        self.on_active = on_active
        self.on_clear = on_clear
        self.on_error = on_error
        self.poll_seconds = poll_ms / 1000.0
        self.debounce_seconds = debounce_ms / 1000.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="photoelectric-gpio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def _read_level(self) -> int:
        value = self.value_path.read_text(encoding="ascii").strip()
        if value not in {"0", "1"}:
            raise ValueError(f"unexpected GPIO value: {value!r}")
        return int(value)

    def _run(self) -> None:
        raw: bool | None = None
        stable: bool | None = None
        changed_at = time.monotonic()
        last_error = ""

        while not self._stop.is_set():
            try:
                active = self._read_level() == self.active_level
                last_error = ""
            except (OSError, ValueError) as error:
                message = str(error)
                if message != last_error:
                    self.on_error(message)
                    last_error = message
                self._stop.wait(0.25)
                continue

            now = time.monotonic()
            if raw is None or active != raw:
                raw = active
                changed_at = now
            elif stable != raw and now - changed_at >= self.debounce_seconds:
                stable = raw
                if stable:
                    self.on_active()
                else:
                    self.on_clear()

            self._stop.wait(self.poll_seconds)
