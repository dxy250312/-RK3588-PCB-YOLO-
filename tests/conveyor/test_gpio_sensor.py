import tempfile
import threading
import time
import unittest
from pathlib import Path

from conveyor_bridge.gpio_sensor import SysfsPhotoelectricSensor


class GpioSensorTests(unittest.TestCase):
    def test_debounced_rising_edge_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            value_path = Path(directory) / "value"
            value_path.write_text("0", encoding="ascii")
            active = threading.Event()
            clear = threading.Event()
            errors: list[str] = []
            sensor = SysfsPhotoelectricSensor(
                value_path=value_path,
                active_level=1,
                on_active=active.set,
                on_clear=clear.set,
                on_error=errors.append,
                poll_ms=2,
                debounce_ms=10,
            )
            sensor.start()
            try:
                self.assertTrue(clear.wait(0.5))
                value_path.write_text("1", encoding="ascii")
                self.assertTrue(active.wait(0.5))
                self.assertEqual(errors, [])
            finally:
                sensor.stop()


if __name__ == "__main__":
    unittest.main()
