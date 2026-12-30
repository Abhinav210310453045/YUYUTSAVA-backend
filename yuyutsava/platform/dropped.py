"""Files dragged onto a terminal window, which reach a program as typed text."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

#: One word of a line: in quotes, or up to the next space. Not ``\\s``, because macOS
#: puts a narrow no-break space in the names of its screenshots.
_QUOTED = r"""'(?P<single>[^']+)'|"(?P<double>[^"]+)\""""
_WORD_POSIX = re.compile(rf"{_QUOTED}|(?P<bare>(?:\\.|[^ \t\\])+)")
_WORD_WINDOWS = re.compile(rf"{_QUOTED}|(?P<bare>[^ \t]+)")
_AFTER = ".,;:!?)"


def _as_path(word: re.Match[str], *, windows: bool) -> Path | None:
    text = word["single"] or word["double"] or word["bare"]
    if word["bare"] and not windows:
        text = re.sub(r"\\(.)", r"\1", text)
    if text.startswith("file://"):
        text = url2pathname(urlsplit(text).path)  # file:///C:/a is C:\a on Windows
    if "/" not in text and not (windows and "\\" in text):
        return None  # a word, not a path
    for candidate in (text, text.rstrip(_AFTER)):
        try:
            path = Path(candidate).expanduser()
            if path.is_file():
                return path.absolute()
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def split_dropped(line: str, *, windows: bool = os.name == "nt") -> tuple[list[Path], str]:
    """The files *line* names by path, and what it says besides them.

    Terminals escape or quote a dropped path, each in its own way; a path typed by hand
    is read the same. Only files that exist count.
    """
    pattern = _WORD_WINDOWS if windows else _WORD_POSIX
    paths: list[Path] = []
    rest = line
    for word in reversed(list(pattern.finditer(line))):
        path = _as_path(word, windows=windows)
        if path is not None:
            paths.insert(0, path)
            rest = rest[: word.start()] + rest[word.end() :]
    return paths, rest.strip()


__all__ = ["split_dropped"]
