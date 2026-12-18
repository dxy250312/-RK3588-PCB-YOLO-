from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Protocol

from .protocol import ProtocolError, format_command, parse_line


class Transport(Protocol):
    def write_line(self, line: str) -> None: ...


Emitter = Callable[[dict[str, object]], None]


class ConveyorController:
    """Thread-safe protocol/state adapter shared by both sensor schemes."""

    def __init__(self, transport: Transport, emit: Emitter, sensor_source: str) -> None:
        if sensor_source not in {"vendor_ir", "photoelectric_gpio"}:
            raise ValueError(f"unsupported sensor source: {sensor_source}")
        self.transport = transport
        self.emit = emit
        self.sensor_source = sensor_source
        self._lock = threading.RLock()
        self._sequence = 0
        self._local_board_id = int(time.time())
        self._pending: dict[int, str] = {}
        self.state = "DISCONNECTED"
        self.current_board_id: int | None = None
        self.sensor_occupied = False
        self._arrival_sent_for_occupancy = False
        self._last_emitted_board_id: int | None = None

    def _next_sequence(self) -> int:
        self._sequence += 1
        if self._sequence > 2_000_000_000:
            self._sequence = 1
        return self._sequence

    def send(self, command: str, *arguments: object, track: bool = True) -> int:
        with self._lock:
            sequence = self._next_sequence()
            self.transport.write_line(format_command(command, sequence, *arguments))
            if track:
                self._pending[sequence] = command
            return sequence

    def handshake(self) -> int:
        return self.send("HELLO")

    def heartbeat(self) -> int:
        return self.send("HEARTBEAT", track=False)

    def handle_ui_command(self, payload: dict[str, object]) -> None:
        command = str(payload.get("cmd", "")).lower()
        if command == "start":
            self.send("RUN")
        elif command == "stop":
            self.send("STOP")
        elif command == "set_speed":
            self.send("SET_SPEED", int(payload["speed"]))
        elif command == "result":
            board_id = int(payload.get("board_id", self.current_board_id or 0))
            result = str(payload["result"]).upper()
            if result not in {"OK", "NG"}:
                raise ValueError("result must be OK or NG")
            self.send("RESULT", board_id, result)
        elif command == "release":
            board_id = int(payload.get("board_id", self.current_board_id or 0))
            self.send("RELEASE", board_id)
        elif command == "status":
            self.send("STATUS")
        elif command == "reset_fault":
            self.send("RESET_FAULT")
        else:
            raise ValueError(f"unknown UI command: {command}")

    def on_photoelectric_active(self) -> None:
        """Remember a stable active level and stop if the belt is running."""
        with self._lock:
            if self.sensor_source != "photoelectric_gpio":
                return
            if self.sensor_occupied:
                return
            self.sensor_occupied = True
            self._send_photoelectric_arrival_if_needed()

    def _send_photoelectric_arrival_if_needed(self) -> None:
        if (
            self.sensor_source != "photoelectric_gpio"
            or not self.sensor_occupied
            or self._arrival_sent_for_occupancy
            or self.state != "RUNNING"
        ):
            return
        self._local_board_id += 1
        self.current_board_id = self._local_board_id
        self._arrival_sent_for_occupancy = True
        self.send("ARRIVAL", self.current_board_id)

    def on_photoelectric_clear(self) -> None:
        with self._lock:
            self.sensor_occupied = False
            self._arrival_sent_for_occupancy = False
            self.emit({"type": "sensor_clear", "source": self.sensor_source})

    def handle_serial_line(self, line: str) -> None:
        try:
            message = parse_line(line)
        except ProtocolError as error:
            self.emit({"type": "protocol_error", "message": str(error), "raw": line.rstrip()})
            return

        with self._lock:
            if message.kind == "ACK":
                sequence = int(message.fields[0])
                result = message.fields[1]
                command = self._pending.pop(sequence, None)
                if command is not None:
                    self.emit(
                        {
                            "type": "ack",
                            "sequence": sequence,
                            "command": command,
                            "result": result,
                        }
                    )
                return

            if message.kind == "ERROR":
                sequence = int(message.fields[0])
                reason = message.fields[1]
                command = self._pending.pop(sequence, None)
                self.emit(
                    {
                        "type": "command_error",
                        "sequence": sequence,
                        "command": command or "unknown",
                        "reason": reason,
                    }
                )
                return

            if message.kind == "STATE":
                self.state = message.fields[0]
                if self.state in {"SAFE_STOP", "FAULT"} and self.sensor_occupied:
                    self._arrival_sent_for_occupancy = False
                self.emit({"type": "state", "state": self.state})
                self._send_photoelectric_arrival_if_needed()
                return

            if message.kind == "STATUS":
                sequence = int(message.fields[0])
                self._pending.pop(sequence, None)
                self.state = message.fields[1]
                if self.state in {"SAFE_STOP", "FAULT"} and self.sensor_occupied:
                    self._arrival_sent_for_occupancy = False
                self.current_board_id = int(message.fields[3])
                self.emit(
                    {
                        "type": "status",
                        "sequence": sequence,
                        "state": self.state,
                        "pwm": int(message.fields[2]),
                        "board_id": self.current_board_id,
                    }
                )
                self._send_photoelectric_arrival_if_needed()
                if (
                    self.state == "BOARD_HELD"
                    and self.current_board_id > 0
                    and self.current_board_id != self._last_emitted_board_id
                ):
                    self._last_emitted_board_id = self.current_board_id
                    self.emit(
                        {
                            "type": "arrived",
                            "board_id": self.current_board_id,
                            "source": self.sensor_source,
                            "recovered": True,
                        }
                    )
                elif (
                    self.state == "WAIT_MANUAL"
                    and self.current_board_id > 0
                    and self.current_board_id != self._last_emitted_board_id
                ):
                    self._last_emitted_board_id = self.current_board_id
                    self.emit(
                        {
                            "type": "manual_wait",
                            "board_id": self.current_board_id,
                            "source": self.sensor_source,
                            "recovered": True,
                        }
                    )
                return

            event_name, event_value = message.fields[0], message.fields[1]
            if event_name == "ARRIVED":
                board_id = int(event_value)
                if board_id == self.current_board_id and self.state == "BOARD_HELD":
                    # The photoelectric path already knows the ID, but still emits only
                    # after Arduino has confirmed the motor is held.
                    pass
                self.current_board_id = board_id
                self._last_emitted_board_id = board_id
                self.state = "BOARD_HELD"
                self.sensor_occupied = True
                self.emit(
                    {
                        "type": "arrived",
                        "board_id": board_id,
                        "source": self.sensor_source,
                    }
                )
            elif event_name == "SENSOR_CLEAR":
                self.sensor_occupied = False
                self.emit({"type": "sensor_clear", "source": self.sensor_source})
            elif event_name == "FAULT":
                self.state = "FAULT"
                self.emit({"type": "fault", "reason": event_value})
            elif event_name == "READY":
                self.emit({"type": "arduino_ready", "variant": event_value})
            else:
                self.emit({"type": "event", "name": event_name, "value": event_value})


def json_line(payload: dict[str, object]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
