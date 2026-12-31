"""Nobody sees ``←[2K`` on screen: the Windows console is switched on first, or gets plain text.

Run:  .venv/bin/python -m pytest test/platform/test_terminal.py
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yuyutsava.cli import entry
from yuyutsava.platform import terminal


class _Number:
    value = 0


class _Console:
    """The Windows calls, for a console in *mode*; ``None`` is a file."""

    def __init__(self, mode: int | None, *, refuses: bool = False) -> None:
        self.mode, self.refuses, self.calls = mode, refuses, 0

    def GetStdHandle(self, which: int) -> int:  # noqa: N802
        return which

    def GetConsoleMode(self, _handle: int, number: _Number) -> int:  # noqa: N802
        number.value = self.mode or 0
        return int(self.mode is not None)

    def SetConsoleMode(self, _handle: int, mode: int) -> int:  # noqa: N802
        self.calls += 1
        if self.refuses:
            return 0
        self.mode = mode
        return 1


def _ask(console: _Console) -> bool:
    return terminal._ask(console, _Number, lambda number: number)


class AskingTheConsole(unittest.TestCase):
    def test_a_classic_console_is_switched_on_and_keeps_its_other_settings(self) -> None:
        console = _Console(0b10011)
        self.assertTrue(_ask(console))
        self.assertEqual(console.mode, 0b10111)

    def test_one_that_is_on_already_is_left_alone(self) -> None:
        console = _Console(0b00111)
        self.assertTrue(_ask(console))
        self.assertEqual(console.calls, 0)

    def test_one_that_refuses_is_said_to(self) -> None:
        self.assertFalse(_ask(_Console(0b00011, refuses=True)))

    def test_a_file_is_not_a_console(self) -> None:
        self.assertTrue(_ask(_Console(None)))

    @unittest.skipUnless(sys.platform == "win32", "the real classic console")
    def test_in_a_real_console_that_starts_switched_off(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder) / "result.json"
            code = (
                "import ctypes, json, sys\n"
                "from yuyutsava.platform.terminal import prepare\n"
                "k = ctypes.windll.kernel32\n"
                "def mode():\n"
                "    m = ctypes.c_ulong(); ok = k.GetConsoleMode(k.GetStdHandle(-11), ctypes.byref(m))\n"
                "    return m.value if ok else None\n"
                "k.SetConsoleMode(k.GetStdHandle(-11), 3)\n"
                "k.SetConsoleMode(k.GetStdHandle(-12), 3)\n"
                "before = mode(); redraws = prepare()\n"
                f"open({str(result)!r}, 'w').write(json.dumps([before, redraws, mode()]))\n"
            )
            new_console = subprocess.CREATE_NEW_CONSOLE  # type: ignore[attr-defined]
            subprocess.run([sys.executable, "-c", code], creationflags=new_console, timeout=60)
            before, redraws, after = json.loads(result.read_text())
        self.assertEqual((before, redraws, after), (3, True, 7))


class WhenItRefuses(unittest.TestCase):
    def test_text_keeps_its_words_and_loses_its_codes(self) -> None:
        shown = io.StringIO()
        plain = terminal.PlainText(shown)
        plain.write("\x1b[2K\x1b[1A⠋ Opening…\x1b[2m still\x1b[0m\x1b]0;title\x07 working\n")
        self.assertEqual(shown.getvalue(), "⠋ Opening… still working\n")

    def test_the_start_is_told_in_plain_lines(self) -> None:
        shown = io.StringIO()
        with (
            mock.patch.object(terminal, "understands_escape_codes", return_value=False),
            mock.patch.object(sys, "stdout", shown),
            mock.patch.object(sys, "stderr", shown),
        ):
            self.assertFalse(terminal.prepare())
            entry.status.start("Starting YUYUTSAVA…", redraws=False)
            entry.status.step("Opening your saved conversations…")
            entry.status.step("Opening your saved conversations…")
            entry.status.done()
        self.assertEqual(
            shown.getvalue(), "Starting YUYUTSAVA…\nOpening your saved conversations…\n"
        )


class TheOrder(unittest.TestCase):
    def test_nothing_is_printed_before_the_terminal_is_ready(self) -> None:
        order: list[str] = []
        with (
            mock.patch.object(entry, "prepare", side_effect=lambda: order.append("ready") or True),
            mock.patch.object(
                entry.status, "start", side_effect=lambda *a, **k: order.append("line")
            ),
            mock.patch.object(entry.importlib, "import_module", side_effect=SystemExit),
            mock.patch.object(sys, "argv", ["yuyutsava"]),
            self.assertRaises(SystemExit),
        ):
            entry.main()
        self.assertEqual(order, ["ready", "line"])


if __name__ == "__main__":
    unittest.main()
