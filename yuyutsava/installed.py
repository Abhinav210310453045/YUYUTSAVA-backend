"""What an installed copy can say about itself, on any Python.

Which features the user asked for, which Python they need, and which install an
environment of the launcher's belongs to. Both :mod:`yuyutsava.launch`, before anything
fits, and :mod:`yuyutsava.config.installation`, for the commands in messages, go by it.

Read by Pythons as old as 3.9: the standard library only, and no newer syntax.
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import Any, NamedTuple

#: The name on PyPI. The only place it is written; everything else reads it here.
DIST = "yuyutsava"

#: The oldest and newest Python every library is ready for, as ``requires-python`` in
#: ``pyproject.toml`` says.
OLDEST, NEWEST = (3, 11), (3, 14)
#: The one Python an optional feature needs, where not each of those will do. For voice,
#: only this one has a build of the wake-word library on every system.
PYTHON_FOR = {"voice": (3, 11)}
#: The file written last into an environment the launcher made: which install it is for.
NOTE = "yuyutsava.json"


class Asked(NamedTuple):
    """What the user asked uv or pipx to install."""

    #: Optional features, which a reinstall has to name again.
    extras: tuple[str, ...] = ()
    #: One exact version, the way a test release is: ``upgrade`` then stays on it.
    pinned: bool = False


def asked_for(prefix: Path) -> Asked:
    """What was asked for, from the record uv or pipx keeps. pip keeps none."""
    try:
        text = (prefix / "uv-receipt.toml").read_text(encoding="utf-8")
        # Not tomllib: Python has it only since 3.11.
        found = re.search(r'\{[^{}]*\bname\s*=\s*"%s"[^{}]*\}' % DIST, text)
        wanted = found.group(0) if found else ""
        return Asked(_names(wanted, "extras = "), bool(re.search(r'specifier\s*=\s*"==', wanted)))
    except (OSError, ValueError):
        pass
    try:
        text = (prefix / "pipx_metadata.json").read_text(encoding="utf-8")
        return Asked(_names(str(json.loads(text)["main_package"]["package_or_url"]), DIST))
    except (OSError, ValueError, KeyError, TypeError):
        return Asked()


def _names(text: str, before: str) -> tuple[str, ...]:
    """The names in the first ``[…]`` that comes right after *before*."""
    found = re.search(re.escape(before) + r"\s*\[([^\]]*)\]", text)
    names = re.split(r"[\s,\"']+", found.group(1)) if found else []
    return tuple(name for name in names if name)


def note(prefix: Path) -> dict[str, Any]:
    """What a finished environment of ours says about itself, or ``{}``."""
    try:
        found = json.loads((prefix / NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def sqlite_problem() -> str:
    """Why this Python cannot keep chats in files, or ``""``.

    SQLite is part of Python. Some systems split it off, or build Python without its
    text search, and then nothing of YUYUTSAVA's can start.
    """
    try:
        import sqlite3  # noqa: PLC0415 — whether it is here is the question

        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    except ImportError:
        return "this Python came without SQLite, which keeps your chats"
    except sqlite3.Error:
        return "the SQLite in this Python cannot search text, which YUYUTSAVA needs"
    return ""


def dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version[:2]))
