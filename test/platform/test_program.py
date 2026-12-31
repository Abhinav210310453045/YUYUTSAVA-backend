"""A program that keeps running: read as it goes, typed into, stopped with all it started."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest

import psutil

from yuyutsava.platform.process import Program


class APersistentProgram(unittest.TestCase):
    def setUp(self) -> None:
        self.said = bytearray()
        self.ended: list[int] = []
        self.over = threading.Event()

    def start(self, code: str, **options: bool) -> Program:
        def end(code: int) -> None:
            self.ended.append(code)
            self.over.set()

        program = Program(
            [sys.executable, "-u", "-c", code],
            cwd=tempfile.gettempdir(),
            env=dict(os.environ),
            on_output=self.said.extend,
            on_end=end,
            **options,
        )
        program.start()
        self.addCleanup(program.stop)
        return program

    def until(self, text: str) -> None:
        end = time.monotonic() + 20
        while text not in self.said.decode() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertIn(text, self.said.decode())

    def test_it_is_read_while_it_runs_and_answers_what_is_typed(self) -> None:
        program = self.start("a = input('Continue? '); print('you said', a)")
        self.until("Continue? ")
        self.assertEqual(self.ended, [])
        self.assertTrue(program.type(b"y\n"))
        self.assertTrue(self.over.wait(20))
        self.until("you said y")
        self.assertEqual(self.ended, [0])
        self.assertFalse(program.type(b"more\n"), "nobody reads any more")

    def test_errors_come_in_their_place_and_the_code_comes_through(self) -> None:
        self.start("import sys; print('one'); print('two', file=sys.stderr); sys.exit(3)")
        self.assertTrue(self.over.wait(20))
        self.assertEqual(self.said.decode().split(), ["one", "two"])
        self.assertEqual(self.ended, [3])

    def test_stopping_it_stops_what_it_started_too(self) -> None:
        program = self.start(
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print('child', p.pid, '.'); time.sleep(60)"
        )
        self.until(".")
        child = int(self.said.decode().split()[1])
        self.assertTrue(psutil.pid_exists(child))
        program.stop()
        self.assertTrue(self.over.wait(20))
        for pid in (child, program.pid):
            with self.subTest(pid):
                gone = not psutil.pid_exists(pid)
                self.assertTrue(gone or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE)

    def test_one_that_does_not_exist_says_so_at_once(self) -> None:
        program = Program(
            ["no-such-program-here"],
            cwd=tempfile.gettempdir(),
            env=dict(os.environ),
            on_output=self.said.extend,
            on_end=self.ended.append,
        )
        with self.assertRaises(OSError):
            program.start()


if __name__ == "__main__":
    unittest.main()
