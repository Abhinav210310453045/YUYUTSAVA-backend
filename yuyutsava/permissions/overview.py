"""What is allowed, in words, for the two places that list it: ``yuyutsava
permissions`` and Settings → Permissions in the app.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from yuyutsava.permissions.describe import short_path
from yuyutsava.permissions.rules import Rule
from yuyutsava.permissions.store import AccessStore, Problem
from yuyutsava.permissions.zones import AddedFolder, Verdict

EVERYWHERE, PROJECT, CHAT = "everywhere", "project", "chat"

_DO = {"read": "read", "change": "write", "delete": "delete"}


def rule_words(rule: Rule) -> str:
    """The words the question used, or the same made from the rule if it was typed in."""
    if rule.says:
        return rule.says
    match rule.do:
        case "read" | "change" | "delete":
            what = "files in " if rule.whole_folder else ""
            return f"{_DO[rule.do]} {what}{short_path(rule.path)}"
        case "run":
            where = "in the sandbox" if rule.where == "sandbox" else "with all of your rights"
            return f"run “{rule.command}” {where}"
        case "connect":
            return f"download from {', '.join(rule.hosts)}"
        case "mcp":
            return f"use {', '.join(rule.tools)} of {rule.server}"
        case _:
            return f"use {', '.join(rule.tools)}"


def folder_words(folder: AddedFolder) -> str:
    allowed = [
        w for w, v in (("read", folder.read), ("write", folder.change)) if v is Verdict.ALLOW
    ]
    return f"{short_path(folder.path)}: {' and '.join(allowed) or 'asks'}"


@dataclass(frozen=True)
class Listed:
    """One access file, ready to show."""

    scope: str
    #: The project's folder or the chat's id.
    about: str
    file: Path
    level: str
    rules: tuple[Rule, ...]
    folders: tuple[AddedFolder, ...]
    problem: Problem | None

    @property
    def empty(self) -> bool:
        return not (self.rules or self.folders or self.level or self.problem)


def _listed(store: AccessStore, scope: str, path: Path) -> Listed:
    access = store.access(path)
    problem = next((p for p in store.problems_in([path])), None)
    return Listed(scope, access.about, path, access.level, access.rules, access.folders, problem)


def overview(store: AccessStore) -> list[Listed]:
    """Every access file that says something: everywhere, then projects, then chats."""
    found = [_listed(store, EVERYWHERE, p) for p in (store.rules_file, store.zones_file)]
    for scope, name in ((PROJECT, "projects"), (CHAT, "sessions")):
        folder = store.folder / name
        found += [_listed(store, scope, p) for p in sorted(folder.glob("*.json"))]
    return [item for item in found if not item.empty]


def carried_over_notice(store: AccessStore) -> str:
    """One sentence for someone who used an earlier version, the first time only.

    What they had allowed for good is not in force: an answer about one command
    used to allow every command. Making the folder is what remembers it was said.
    """
    if store.folder.exists() or not os.path.exists(store.folder.parent / "state.db"):
        return ""
    store.folder.mkdir(parents=True)
    return (
        "Permissions are new in this version. What you always allowed before is not carried "
        "over, so you may be asked again. See `yuyutsava permissions`."
    )
