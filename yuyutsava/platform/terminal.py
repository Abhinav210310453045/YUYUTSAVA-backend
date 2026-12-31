"""Making the Windows console understand colours and cursor movement.

Every other terminal reads escape codes. The classic Windows console does too, but
only once a program asks: until then it prints them, and one redrawn line becomes a
screen of ``←[2K←[1A``. Libraries ask when they first draw, which is after our own
first line. So this runs before anything is printed.

A console too old for it gets text with the codes taken out.
"""

from __future__ import annotations

import contextlib
import re
import sys
from collections.abc import Callable
from typing import Any

_STDOUT, _STDERR = -11, -12
_PROCESSED, _ESCAPE_CODES = 0x0001, 0x0004

#: Colours and cursor movement (CSI), window titles (OSC), and the short ones.
_CODES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


class PlainText:
    """A text stream that leaves escape codes out. Everything else is the stream's own."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        self._stream.write(_CODES.sub("", text))
        return len(text)

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def understands_escape_codes() -> bool:
    """Whether what is printed may hold colours and movement, having asked for it.

    ``False`` only on a Windows console that refuses; output that is not a console at
    all is not this function's business.
    """
    if sys.platform != "win32":
        return True
    import ctypes  # noqa: PLC0415 — Windows only

    return _ask(ctypes.windll.kernel32, ctypes.c_ulong, ctypes.byref)


def _ask(kernel32: Any, number: Callable[[], Any], ref: Callable[[Any], Any]) -> bool:
    fine = True
    for which in (_STDOUT, _STDERR):
        handle = kernel32.GetStdHandle(which)
        mode = number()
        if not kernel32.GetConsoleMode(handle, ref(mode)):
            continue  # a file or a pipe
        if not mode.value & _ESCAPE_CODES:
            wanted = mode.value | _PROCESSED | _ESCAPE_CODES
            fine = bool(kernel32.SetConsoleMode(handle, wanted)) and fine
    return fine


def prepare() -> bool:
    """Get standard output and error ready to print on; whether a line can be redrawn."""
    with contextlib.suppress(Exception):  # a console nobody foresaw must not stop the start
        if understands_escape_codes():
            return True
    sys.stdout, sys.stderr = PlainText(sys.stdout), PlainText(sys.stderr)
    return False


__all__ = ["PlainText", "prepare", "understands_escape_codes"]
