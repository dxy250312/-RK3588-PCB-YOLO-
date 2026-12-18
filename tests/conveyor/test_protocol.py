import unittest

from conveyor_bridge.protocol import ProtocolError, format_command, parse_line


class ProtocolTests(unittest.TestCase):
    def test_parse_arrival_event(self) -> None:
        message = parse_line("EVENT,ARRIVED,42\r\n")
        self.assertEqual(message.kind, "EVENT")
        self.assertEqual(message.fields, ("ARRIVED", "42"))

    def test_format_command(self) -> None:
        self.assertEqual(format_command("RESULT", 9, 42, "OK"), "RESULT,9,42,OK\n")

    def test_rejects_bad_token(self) -> None:
        with self.assertRaises(ProtocolError):
            format_command("RUN", 1, "bad,value")

    def test_rejects_unknown_line(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_line("garbage")


if __name__ == "__main__":
    unittest.main()
