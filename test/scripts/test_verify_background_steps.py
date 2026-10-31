"""The background-steps check tells "live" from "only at the end".

The real run needs a daemon and a task, so what is pinned here is the judgement:
the shape of the failure this script was written to catch must read as a failure.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "verify_background_steps.py"
_SPEC = importlib.util.spec_from_file_location("verify_background_steps", _PATH)
assert _SPEC and _SPEC.loader
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)


class TheVerdict(unittest.TestCase):
    def test_steps_arriving_during_the_run_pass(self) -> None:
        samples = [("running", 1), ("running", 3), ("running", 5), ("success", 5)]
        self.assertEqual(script.verdict(samples), script.LIVE)

    def test_empty_until_the_end_fails_however_long_it_ran(self) -> None:
        samples = [("running", 0)] * 26 + [("success", 12)]
        self.assertEqual(script.verdict(samples), script.AT_THE_END)

    def test_one_late_jump_is_not_live(self) -> None:
        samples = [("running", 0), ("running", 12), ("success", 12)]
        self.assertEqual(script.verdict(samples), script.AT_THE_END)

    def test_a_task_of_one_step_proves_nothing(self) -> None:
        self.assertEqual(script.verdict([("running", 1), ("success", 1)]), script.TOO_SHORT)
        self.assertEqual(script.verdict([]), script.TOO_SHORT)


if __name__ == "__main__":
    unittest.main()
