import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commands  # noqa: E402


class RingCommands(unittest.TestCase):
    def test_spec(self):
        p = {}
        self.assertTrue(commands.SPEC["ring_stop"](p, {}))
        self.assertFalse(commands.SPEC["ring_stop"](p, {"min": 5}))
        for ok in (1, 5, 60):
            self.assertTrue(commands.SPEC["ring_snooze"](p, {"min": ok}), ok)
        for bad in (0, 61, "5", True, None, 5.0):
            self.assertFalse(commands.SPEC["ring_snooze"](p, {"min": bad}), bad)
        self.assertFalse(commands.SPEC["ring_snooze"](p, {}))


if __name__ == "__main__":
    unittest.main()
