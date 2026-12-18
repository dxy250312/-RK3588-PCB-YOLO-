from __future__ import annotations

import threading
from collections.abc import Callable


class SerialTransport:
    def __init__(
        self,
        device: str,
        baudrate: int,
        on_line: Callable[[str], None],
        on_error: Callable[[str], None],
    ) -> None:
        self.device = device
        self.baudrate = baudrate
        self.on_line = on_line
        self.on_error = on_error
        self._serial = None
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def open(self) -> None:
        try:
            import serial
        except ImportError as error:
            raise RuntimeError("pyserial is required: python3 -m pip install pyserial") from error

        self._serial = serial.Serial(
            self.device,
            baudrate=self.baudrate,
            timeout=0.2,
            write_timeout=0.5,
        )
        self._thread = threading.Thread(target=self._read_loop, name="arduino-serial", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self._serial is not None:
            self._serial.close()

    def write_line(self, line: str) -> None:
        if self._serial is None or not self._serial.is_open:
            raise RuntimeError("serial port is not open")
        with self._write_lock:
            self._serial.write(line.encode("ascii"))
            self._serial.flush()

    def _read_loop(self) -> None:
        assert self._serial is not None
        while not self._stop.is_set():
            try:
                raw = self._serial.readline()
                if raw:
                    self.on_line(raw.decode("ascii", errors="replace"))
            except Exception as error:  # pyserial exposes several OS-specific exceptions
                self.on_error(str(error))
                return
