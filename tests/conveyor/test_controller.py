import unittest

from conveyor_bridge.controller import ConveyorController


class FakeTransport:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def write_line(self, line: str) -> None:
        self.lines.append(line)


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = FakeTransport()
        self.events: list[dict[str, object]] = []

    def test_vendor_ir_arrival_and_ok_release(self) -> None:
        controller = ConveyorController(self.transport, self.events.append, "vendor_ir")
        controller.handle_serial_line("STATE,BOARD_HELD\n")
        controller.handle_serial_line("EVENT,ARRIVED,21\n")

        self.assertEqual(controller.current_board_id, 21)
        self.assertEqual(self.events[-1]["type"], "arrived")

        controller.handle_ui_command({"cmd": "result", "board_id": 21, "result": "OK"})
        self.assertRegex(self.transport.lines[-1], r"^RESULT,\d+,21,OK\n$")

    def test_photoelectric_edge_stops_through_arduino(self) -> None:
        controller = ConveyorController(
            self.transport,
            self.events.append,
            "photoelectric_gpio",
        )
        controller.state = "RUNNING"
        controller.on_photoelectric_active()
        first_line = self.transport.lines[-1]
        self.assertRegex(first_line, r"^ARRIVAL,\d+,\d+\n$")

        # A covered sensor cannot generate a duplicate board.
        controller.on_photoelectric_active()
        self.assertEqual(self.transport.lines, [first_line])

        board_id = controller.current_board_id
        controller.handle_serial_line("STATE,BOARD_HELD\n")
        controller.handle_serial_line(f"EVENT,ARRIVED,{board_id}\n")
        self.assertEqual(self.events[-1]["type"], "arrived")

    def test_photoelectric_already_active_is_caught_when_run_starts(self) -> None:
        controller = ConveyorController(
            self.transport,
            self.events.append,
            "photoelectric_gpio",
        )
        controller.handle_serial_line("STATE,SAFE_STOP\n")
        controller.on_photoelectric_active()
        self.assertFalse(any(line.startswith("ARRIVAL,") for line in self.transport.lines))

        controller.handle_serial_line("STATE,RUNNING\n")
        self.assertEqual(
            len([line for line in self.transport.lines if line.startswith("ARRIVAL,")]),
            1,
        )

        # Repeated state reports cannot create a duplicate board while the same
        # sensor occupancy is latched. A clear level arms the next occupancy.
        controller.handle_serial_line("STATE,RUNNING\n")
        self.assertEqual(
            len([line for line in self.transport.lines if line.startswith("ARRIVAL,")]),
            1,
        )
        controller.on_photoelectric_clear()
        controller.on_photoelectric_active()
        self.assertEqual(
            len([line for line in self.transport.lines if line.startswith("ARRIVAL,")]),
            2,
        )

    def test_photoelectric_stop_rearms_an_occupied_sensor(self) -> None:
        controller = ConveyorController(
            self.transport,
            self.events.append,
            "photoelectric_gpio",
        )
        controller.handle_serial_line("STATE,RUNNING\n")
        controller.on_photoelectric_active()
        self.assertEqual(
            len([line for line in self.transport.lines if line.startswith("ARRIVAL,")]),
            1,
        )

        controller.handle_serial_line("STATE,SAFE_STOP\n")
        controller.handle_serial_line("STATE,RUNNING\n")
        self.assertEqual(
            len([line for line in self.transport.lines if line.startswith("ARRIVAL,")]),
            2,
        )

    def test_ng_requires_manual_release(self) -> None:
        controller = ConveyorController(self.transport, self.events.append, "vendor_ir")
        controller.handle_serial_line("EVENT,ARRIVED,8\n")
        controller.handle_ui_command({"cmd": "result", "board_id": 8, "result": "NG"})
        self.assertRegex(self.transport.lines[-1], r"^RESULT,\d+,8,NG\n$")

        controller.handle_serial_line("STATE,WAIT_MANUAL\n")
        controller.handle_ui_command({"cmd": "release", "board_id": 8})
        self.assertRegex(self.transport.lines[-1], r"^RELEASE,\d+,8\n$")

    def test_command_ack_is_correlated(self) -> None:
        controller = ConveyorController(self.transport, self.events.append, "vendor_ir")
        sequence = controller.send("RUN")
        controller.handle_serial_line(f"ACK,{sequence},RUNNING\n")
        self.assertEqual(
            self.events[-1],
            {
                "type": "ack",
                "sequence": sequence,
                "command": "RUN",
                "result": "RUNNING",
            },
        )

    def test_status_recovers_manual_wait_without_redetection(self) -> None:
        controller = ConveyorController(self.transport, self.events.append, "vendor_ir")
        controller.handle_serial_line("STATUS,7,WAIT_MANUAL,180,88\n")
        self.assertEqual(self.events[-1]["type"], "manual_wait")
        self.assertEqual(self.events[-1]["board_id"], 88)


if __name__ == "__main__":
    unittest.main()
