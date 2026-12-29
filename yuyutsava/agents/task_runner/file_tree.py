"""Finding files under a folder without walking the ones nobody means.

Installed packages, caches and build output outnumber a project's own files many
times over, so a wildcard never goes into them. Naming one does: a search rooted
in ``node_modules``, or a pattern that spells it out, sees what is there.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Iterator
from pathlib import Path, PurePath

from yuyutsava.storage.paths import WORKSPACE_STATE_DIRNAME

#: Folders no search wanders into. The per-workspace state dir is one: it holds
#: offloaded tool dumps that would swamp a search of the user's own files.
IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        ".tox",
        ".ruff_cache",
        "dist",
        "build",
        ".idea",
        ".DS_Store",
        WORKSPACE_STATE_DIRNAME,
    }
)

_WILDCARD = re.compile(r"[*?\[]")


def matching(root: Path, pattern: str) -> Iterator[Path]:
    """Every path under *root* that *pattern* matches, each once, in no order.

    The pathlib rules: ``*`` stays within one folder and ``**`` crosses them. A
    pattern with ``**`` anywhere matches at any depth, and one ending in it means
    everything below. Raises ``ValueError`` for a pattern that is not one, or
    that leaves *root*: the caller was allowed to search *root*, nothing else.
    """
    seen: set[Path] = set()
    for path in _walk(root, _parts(pattern)):
        if path not in seen:
            seen.add(path)
            yield path


def _parts(pattern: str) -> list[str]:
    pure = PurePath(pattern)
    if pure.is_absolute() or pure.drive or ".." in pure.parts:
        raise ValueError(
            f"pattern {pattern!r} leaves the folder being searched; pass that folder as the path"
        )
    parts = list(pure.parts)
    if not parts:
        raise ValueError("the pattern is empty; use '*' for everything in the folder")
    if any("**" in part and part != "**" for part in parts):
        raise ValueError(f"'**' must stand alone between slashes, as in '**/*.py': {pattern!r}")
    if "**" in parts and parts[0] != "**":
        parts.insert(0, "**")
    if parts[-1] == "**":
        parts.append("*")
    return parts


def _walk(folder: Path, parts: list[str]) -> Iterator[Path]:
    head, rest = parts[0], parts[1:]
    if head == "**":
        yield from _walk(folder, rest)
        for entry in _entries(folder):
            if _enterable(entry) and not entry.is_symlink():
                yield from _walk(Path(entry.path), parts)
    elif not _WILDCARD.search(head):
        named = folder / head
        if rest:
            yield from _walk(named, rest)
        elif os.path.lexists(named):
            yield named
    else:
        for entry in _entries(folder):
            if entry.name == WORKSPACE_STATE_DIRNAME or not fnmatch.fnmatch(entry.name, head):
                continue
            if not rest:
                yield Path(entry.path)
            elif _enterable(entry):
                yield from _walk(Path(entry.path), rest)


def _enterable(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.name not in IGNORED_DIRS and entry.is_dir()
    except OSError:
        return False


def _entries(folder: Path) -> list[os.DirEntry[str]]:
    """What *folder* holds; nothing when it is not a folder or may not be read."""
    try:
        with os.scandir(folder) as found:
            return list(found)
    except OSError:
        return []


__all__ = ["IGNORED_DIRS", "matching"]
