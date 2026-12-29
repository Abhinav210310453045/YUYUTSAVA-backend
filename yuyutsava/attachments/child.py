"""Runs :mod:`yuyutsava.attachments.fit` in a process of its own.

Opening a file means handing bytes from anywhere to FFmpeg and Pillow, which are C: a
bad file can crash the process that opens it, or fill its memory. In a child, that
fails one attachment instead of every running conversation. It is also what makes
removing a file stop its work at once.

The child writes one JSON object a line: ``{"at": 0.4}`` while it works, then either
``{"fitted": …}`` or ``{"problem": …}``.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("yuyutsava.attachments.child")

#: Longer than any video a model could take needs, on a slow computer.
_TIMEOUT_SEC = 30 * 60


class AttachmentError(Exception):
    """A file that cannot be used; the message says why, to the person who gave it."""


@dataclass(frozen=True)
class Fitted:
    """A file ready to send, and what is known about it."""

    kind: str
    #: The copy to send: the original itself when it already fits.
    sent: Path
    mime: str
    tokens: int
    seconds: float | None = None
    pages: int | None = None


class FitJob:
    """One file being looked at and made to fit."""

    def __init__(self) -> None:
        self._child: subprocess.Popen[str] | None = None
        self._stopped = False
        self._lock = threading.Lock()

    def stop(self) -> None:
        """End the work; :meth:`run` then raises."""
        with self._lock:
            self._stopped = True
            if self._child is not None:
                self._child.kill()

    def run(self, source: Path, folder: Path, report: Callable[[float], None]) -> Fitted:
        """What *source* is, and the copy to send. Blocks; *report* is told 0 to 1."""
        command = [sys.executable, "-m", "yuyutsava.attachments.fit", str(source), str(folder)]
        with self._lock:
            if self._stopped:
                raise AttachmentError("Removed.")
            self._child = child = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
            )
        alarm = threading.Timer(_TIMEOUT_SEC, child.kill)
        alarm.start()
        try:
            with child:
                answer = self._listen(child, report)
        finally:
            alarm.cancel()
        if "fitted" in answer:
            found = answer["fitted"]
            return Fitted(**{**found, "sent": Path(found["sent"])})
        if "problem" not in answer and not self._stopped:
            logger.warning("opening %s ended with exit code %s", source, child.returncode)
        raise AttachmentError(
            answer.get("problem") or "This file can't be opened. It may be damaged."
        )

    @staticmethod
    def _listen(child: subprocess.Popen[str], report: Callable[[float], None]) -> dict:
        for line in child.stdout or ():
            try:
                said = json.loads(line)
            except ValueError:
                continue  # a library's own chatter
            if "at" not in said:
                return said
            report(said["at"])
        return {}


__all__ = ["AttachmentError", "FitJob", "Fitted"]
