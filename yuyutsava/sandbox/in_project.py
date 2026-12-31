"""The files in a project that a sandbox made of mounts has to treat one by one.

A Mac profile names patterns. A mount needs the file, so these are looked up before
each run, and a new one the command made (a planted ``.git/hooks``) is found after.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import time
from dataclasses import dataclass

from yuyutsava.permissions.zones import is_within
from yuyutsava.sandbox.spec import Spec

#: Folders of installed packages: thousands of files, none the user's.
_PACKAGES = frozenset({"node_modules", "site-packages", "__pycache__", ".tox", ".cache"})

#: Enough for a large project; a walk is not allowed to hold a command for longer.
_MAX_FOLDERS = 40_000


@dataclass(frozen=True)
class Found:
    protected: tuple[str, ...]
    hidden: tuple[str, ...]


def _is_one(name: str, names: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, n) for n in names)


def look(spec: Spec) -> Found:
    """Every protected and hidden file or folder in the project, outermost only."""
    protected: list[str] = []
    hidden: list[str] = [h for h in spec.hidden if os.path.lexists(h)]
    for count, (root, dirs, files) in enumerate(os.walk(spec.project)):
        if count > _MAX_FOLDERS:
            break
        keep = []
        for name in dirs:
            path = os.path.join(root, name)
            if _is_one(name, spec.hidden_names) and not _is_one(name, spec.shown_names):
                hidden.append(path)
            elif _is_one(name, spec.protected_names):
                protected.append(path)
            elif name not in _PACKAGES and path not in spec.scratch:
                keep.append(name)
        dirs[:] = keep
        for name in files:
            if _is_one(name, spec.hidden_names) and not _is_one(name, spec.shown_names):
                hidden.append(os.path.join(root, name))
            elif _is_one(name, spec.protected_names):
                protected.append(os.path.join(root, name))
    revealed = [h for h in hidden if not any(is_within(h, r) for r in spec.revealed)]
    return Found(tuple(protected), tuple(revealed))


def set_aside_planted(spec: Spec, before: Found) -> list[str]:
    """Move protected files the command made into the scratch folder; what they were.

    A mount cannot guard a file that is not there yet. Nothing has run them so far:
    other programs only see the project once the command is over.
    """
    after = look(spec)
    ours = set(after.hidden) & set(spec.hidden)
    new = (set(after.protected) | ours) - set(before.protected) - set(before.hidden)
    moved = []
    for path in sorted(new - set(spec.delete_in)):
        name = f"{os.path.basename(path)}-{time.time_ns()}"
        target = os.path.join(spec.scratch[0], "blocked", name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.move(path, target)
        moved.append(os.path.relpath(path, spec.project))
    return moved
