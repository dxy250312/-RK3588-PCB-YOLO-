from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from .controller import ConveyorController, json_line
from .gpio_sensor import SysfsPhotoelectricSensor
from .serial_transport import SerialTransport


class JsonEmitter:
    def __init__(self) -> None:
        self._lock = threading.Lock()

    def __call__(self, payload: dict[str, object]) -> None:
        with self._lock:
            print(json_line(payload), flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RK3588 conveyor bridge")
    parser.add_argument("--serial", default="/dev/pcb_conveyor")
    parser.add_argument("--baudrate", type=int, default=115200)
    parser.add_argument(
        "--sensor-source",
        choices=("vendor_ir", "photoelectric_gpio", "gpio_only"),
        default="vendor_ir",
    )
    parser.add_argument("--gpio-value", type=Path, default=Path("/sys/class/gpio/gpio105/value"))
    parser.add_argument("--gpio-active-level", type=int, choices=(0, 1), default=1)
    parser.add_argument("--heartbeat-ms", type=int, default=1000)
    return parser.parse_args()


def run_gpio_only(args: argparse.Namespace, emitter: JsonEmitter) -> int:
    """Use GPIO105 as the only arrival input and skip Arduino serial control."""

    stopped = threading.Event()
    state = {
        "board_id": int(time.time()),
        "running": False,
        "occupied": False,
        "arrival_sent": False,
    }
    lock = threading.RLock()

    def emit_state(name: str) -> None:
        emitter({"type": "state", "state": name})

    def emit_ack(command: str, result: str = "OK") -> None:
        emitter({"type": "ack", "command": command, "result": result})

    def maybe_emit_arrival() -> None:
        if not state["running"] or not state["occupied"] or state["arrival_sent"]:
            return
        state["board_id"] = int(state["board_id"]) + 1
        state["arrival_sent"] = True
        state["running"] = False
        emitter(
            {
                "type": "arrived",
                "board_id": state["board_id"],
                "source": "gpio_only",
            }
        )

    def on_active() -> None:
        with lock:
            if state["occupied"]:
                return
            state["occupied"] = True
            maybe_emit_arrival()

    def on_clear() -> None:
        with lock:
            state["occupied"] = False
            state["arrival_sent"] = False
            emitter({"type": "sensor_clear", "source": "gpio_only"})

    def on_error(message: str) -> None:
        emitter({"type": "fault", "reason": "GPIO_READ", "message": message})
        stopped.set()

    sensor = SysfsPhotoelectricSensor(
        value_path=args.gpio_value,
        active_level=args.gpio_active_level,
        on_active=on_active,
        on_clear=on_clear,
        on_error=on_error,
    )

    try:
        sensor.start()
        emitter(
            {
                "type": "bridge_ready",
                "serial": "none",
                "sensor_source": "gpio_only",
            }
        )
        emit_state("READY")

        for line in sys.stdin:
            if stopped.is_set():
                break
            try:
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise ValueError("command must be a JSON object")
                command = str(payload.get("cmd", "")).lower()

                with lock:
                    if command == "shutdown":
                        emit_ack("STOP")
                        break
                    if command == "start":
                        state["running"] = True
                        emit_ack("RUN")
                        emit_state("RUNNING")
                        maybe_emit_arrival()
                    elif command == "stop":
                        state["running"] = False
                        emit_ack("STOP")
                        emit_state("SAFE_STOP")
                    elif command == "set_speed":
                        emit_ack("SET_SPEED")
                    elif command == "status":
                        emit_state("RUNNING" if state["running"] else "READY")
                    elif command == "reset_fault":
                        emit_ack("RESET_FAULT")
                        emit_state("READY")
                    elif command == "result":
                        result = str(payload.get("result", "")).upper()
                        if result not in {"OK", "NG"}:
                            raise ValueError("result must be OK or NG")
                        if result == "OK":
                            state["running"] = True
                            emit_ack("RESULT", "RUNNING")
                            emit_state("RUNNING")
                        else:
                            state["running"] = False
                            emit_ack("RESULT", "WAIT_MANUAL")
                            emit_state("WAIT_MANUAL")
                    elif command == "release":
                        state["running"] = True
                        emit_ack("RELEASE", "RUNNING")
                        emit_state("RUNNING")
                    else:
                        raise ValueError(f"unknown UI command: {command}")
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                emitter({"type": "ui_command_error", "message": str(error)})
    finally:
        stopped.set()
        sensor.stop()

    return 0


def run() -> int:
    args = parse_args()
    emitter = JsonEmitter()
    if args.sensor_source == "gpio_only":
        return run_gpio_only(args, emitter)

    controller_box: dict[str, ConveyorController] = {}

    def serial_line(line: str) -> None:
        controller_box["controller"].handle_serial_line(line)

    stopped = threading.Event()

    def serial_error(message: str) -> None:
        emitter({"type": "fault", "reason": "SERIAL_IO", "message": message})
        stopped.set()

    transport = SerialTransport(args.serial, args.baudrate, serial_line, serial_error)
    controller = ConveyorController(transport, emitter, args.sensor_source)
    controller_box["controller"] = controller

    try:
        transport.open()
    except Exception as error:
        emitter({"type": "startup_error", "message": str(error)})
        return 2

    sensor = None
    if args.sensor_source == "photoelectric_gpio":
        def gpio_error(message: str) -> None:
            # Losing the only arrival input while the belt may be moving is a
            # safety fault. Request an immediate stop; the missing heartbeat is
            # the independent fallback if this write also fails.
            try:
                controller.send("STOP", track=False)
            except Exception:
                pass
            emitter({"type": "fault", "reason": "GPIO_READ", "message": message})
            stopped.set()

        sensor = SysfsPhotoelectricSensor(
            value_path=args.gpio_value,
            active_level=args.gpio_active_level,
            on_active=controller.on_photoelectric_active,
            on_clear=controller.on_photoelectric_clear,
            on_error=gpio_error,
        )
        sensor.start()

    controller.handshake()
    controller.send("STATUS")

    def heartbeat_loop() -> None:
        while not stopped.wait(args.heartbeat_ms / 1000.0):
            try:
                controller.heartbeat()
            except Exception as error:
                serial_error(str(error))
                return

    heartbeat_thread = threading.Thread(target=heartbeat_loop, name="heartbeat", daemon=True)
    heartbeat_thread.start()

    emitter(
        {
            "type": "bridge_ready",
            "serial": args.serial,
            "sensor_source": args.sensor_source,
        }
    )

    try:
        for line in sys.stdin:
            if stopped.is_set():
                break
            try:
                payload = json.loads(line)
                if not isinstance(payload, dict):
                    raise ValueError("command must be a JSON object")
                if str(payload.get("cmd", "")).lower() == "shutdown":
                    controller.handle_ui_command({"cmd": "stop"})
                    break
                controller.handle_ui_command(payload)
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
                emitter({"type": "ui_command_error", "message": str(error)})
    finally:
        stopped.set()
        if sensor is not None:
            sensor.stop()
        try:
            controller.send("STOP", track=False)
            time.sleep(0.05)
        except Exception:
            pass
        transport.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(run())
