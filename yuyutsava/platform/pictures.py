"""Pictures only the operating system can read: an iPhone's HEIC photos."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_TIMEOUT_SEC = 60


def convert_picture(source: Path, copy: Path) -> bool:
    """Save *source* as a JPEG at *copy* with the system's own tools; whether it could.

    macOS has ``sips``. Windows and Linux ship nothing that reads HEIC, so there it is
    always ``False``.
    """
    if sys.platform != "darwin":
        return False
    command = ["/usr/bin/sips", "-s", "format", "jpeg", str(source), "--out", str(copy)]
    try:
        done = subprocess.run(command, capture_output=True, timeout=_TIMEOUT_SEC, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and copy.is_file()


__all__ = ["convert_picture"]
