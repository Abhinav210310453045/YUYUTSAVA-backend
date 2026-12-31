"""``yuyutsava permissions`` — see what agents may do without asking, and take it back.

    yuyutsava permissions                       what is allowed here
    yuyutsava permissions --all                 every project and chat too
    yuyutsava permissions remove <id>           take one back
    yuyutsava permissions level [name]          standard, careful or read_only, for this folder
    yuyutsava permissions folder <path>         let agents read a folder outside the project
    yuyutsava permissions bundle save <name>    keep what is allowed here under a name
    yuyutsava permissions bundle use <name>     allow the same in this folder
    yuyutsava permissions confirm               use files something else changed
    yuyutsava permissions log                   the latest decisions

Nothing here allows an action you have not seen: that is an answer to a question,
where everything about it is on screen. A bundle repeats answers you gave before.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from yuyutsava.ansi import DIM, ERR, KEY, OK, RESET, WARN
from yuyutsava.cli.line_reader import read_line
from yuyutsava.cli.render.ansi_wrap import strip_ansi
from yuyutsava.config.execution import ExecutionSettings
from yuyutsava.permissions import Gateway
from yuyutsava.permissions.describe import short_path
from yuyutsava.permissions.overview import (
    CHAT,
    EVERYWHERE,
    Listed,
    folder_words,
    overview,
    rule_words,
)
from yuyutsava.permissions.rules import DENY, moved
from yuyutsava.permissions.store import LEVELS, AccessStore, access_store
from yuyutsava.permissions.zones import real_path
from yuyutsava.sandbox import status
from yuyutsava.text import visible

LEVEL_WORDS = {
    "standard": "works in the project, asks before anything else",
    "careful": "asks before every change and command too",
    "read_only": "only reads: changes nothing, runs nothing",
}


#: Stands for the project in a saved bundle.
_HERE = "{project}"


def run_permissions(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="yuyutsava permissions", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--all", action="store_true", help="every project and chat")
    parser.add_argument("-w", "--workspace", default=".", help="the project (default: here)")
    parser.set_defaults(run=_list)
    subs = parser.add_subparsers(dest="action")

    def command(name: str, help_text: str, run: Callable[..., int]) -> argparse.ArgumentParser:
        sub = subs.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(run=run)
        return sub

    command("remove", "take one permission back", _remove).add_argument("id")
    level = command("level", "how much agents may do here without asking", _level)
    level.add_argument("name", nargs="?", choices=LEVELS)
    folder = command("folder", "let agents read a folder outside the project", _folder)
    folder.add_argument("path")
    folder.add_argument("--write", action="store_true", help="let them change files there too")
    folder.add_argument("--remove", action="store_true", help="ask about it again")
    folder.add_argument("--everywhere", action="store_true", help="in every project")
    bundle = command("bundle", "keep a group of permissions, and use it elsewhere", _bundle)
    bundle.add_argument("what", nargs="?", choices=("save", "use", "remove"))
    bundle.add_argument("name", nargs="?", default="")
    command("confirm", "use files that something other than YUYUTSAVA changed", _confirm)
    log = command("log", "the latest decisions", _log)
    log.add_argument("-n", type=int, default=20, help="how many (default 20)")

    args = parser.parse_args(argv)
    try:
        return args.run(args, access_store())
    except (OSError, ValueError) as exc:
        print(strip_ansi(f"{ERR}yuyutsava:{RESET} {exc}"), file=sys.stderr)
        return 1


def _say(text: str = "") -> None:
    """Print, without colour when it is going anywhere but a terminal."""
    print(text if sys.stdout.isatty() else strip_ansi(text))


def _title(item: Listed) -> str:
    if item.scope == EVERYWHERE:
        return "Everywhere"
    if item.scope == CHAT:
        return f"Chat {item.about}"
    return short_path(item.about)


def lines(items: list[Listed]) -> list[str]:
    """The list as text, for this command and ``/permissions`` in a chat."""
    out: list[str] = []
    for item in items:
        out += ["", f"{KEY}{_title(item)}{RESET}"]
        if item.problem:
            out.append(f"  {WARN}Not used: {item.problem.why}.{RESET}")
            out.append(f"  {DIM}{item.file}{RESET}")
            if item.problem.kind == "changed":
                out.append("  Look at it, then use it with `yuyutsava permissions confirm`.")
            continue
        if item.level:
            out.append(f"  Level: {item.level}, {LEVEL_WORDS[item.level]}")
        out += [f"  Folder {visible(folder_words(f))}" for f in item.folders]
        for rule in item.rules:
            mark = f"{ERR}Never{RESET}" if rule.decision == DENY else f"{OK}May{RESET}"
            out.append(f"  {mark} {visible(rule_words(rule))}  {DIM}{rule.id}{RESET}")
    return out


def sandbox_lines() -> list[str]:
    """Which sandbox commands run in here, or how to get one."""
    found = status(ExecutionSettings.from_env())
    if found.ready:
        return [found.says]
    return [
        f"{WARN}No sandbox: every command asks and runs with all of your rights.{RESET}",
        f"  {found.says} {found.fix}".rstrip(),
    ]


def _list(args: argparse.Namespace, store: AccessStore) -> int:
    here = store.project_file(args.workspace)
    items = [i for i in overview(store) if args.all or i.scope == EVERYWHERE or i.file == here]
    level = Gateway(Path(args.workspace), store=store).level()
    _say(f"{short_path(real_path(args.workspace))}: {level}, {LEVEL_WORDS[level]}")
    if not items:
        _say("Nothing is allowed beyond that.")
    for line in lines(items):
        _say(line)
    _say()
    for line in sandbox_lines():
        _say(line)
    _say(f"{DIM}Take one back: yuyutsava permissions remove <id>{RESET}")
    if not args.all:
        _say(f"{DIM}Every project and chat: yuyutsava permissions --all{RESET}")
    return 0


def _remove(args: argparse.Namespace, store: AccessStore) -> int:
    rule = store.remove_rule(args.id)
    if rule is None:
        raise ValueError(f"no permission has the id {args.id}")
    _say(f"Taken back: {rule_words(rule)}")
    return 0


def _level(args: argparse.Namespace, store: AccessStore) -> int:
    path = store.project_file(args.workspace)
    if args.name:
        store.set_level(path, args.name, about=real_path(args.workspace))
    level = Gateway(Path(args.workspace), store=store).level()
    _say(f"{level}: {LEVEL_WORDS[level]}")
    return 0


def _folder(args: argparse.Namespace, store: AccessStore) -> int:
    folder = Path(real_path(args.path))
    if not folder.is_dir() and not args.remove:
        raise ValueError(f"{folder} is not a folder")
    path = store.rules_file if args.everywhere else store.project_file(args.workspace)
    about = "" if args.everywhere else real_path(args.workspace)
    keep = not args.remove
    store.set_folder(path, str(folder), read=keep, change=keep and args.write, about=about)
    if args.remove:
        _say(f"Asks again: {short_path(str(folder))}")
    else:
        _say(f"May {'read and write' if args.write else 'read'} {short_path(str(folder))}")
    return 0


def _bundle(args: argparse.Namespace, store: AccessStore) -> int:
    here = store.project_file(args.workspace)
    if args.what is None:
        bundles = store.bundles()
        if not bundles:
            _say("No bundles yet. `yuyutsava permissions bundle save <name>` makes one.")
        for name, rules in bundles.items():
            _say(f"{KEY}{visible(name)}{RESET}")
            for rule in rules:
                _say(f"  {visible(rule_words(rule))}")
        return 0
    if not args.name:
        raise ValueError(f"which bundle? `yuyutsava permissions bundle {args.what} <name>`")
    if args.what == "save":
        rules = store.access(here).rules
        if not rules:
            raise ValueError("nothing is allowed for this folder yet, so there is nothing to keep")
        # Kept without this folder's name, so it means the project it is used in.
        store.save_bundle(args.name, (moved(r, real_path(args.workspace), _HERE) for r in rules))
        _say(f"Saved {len(rules)} as {visible(args.name)}.")
        return 0
    rules = store.bundles().get(args.name, ())
    if not rules:
        raise ValueError(f"there is no bundle called {args.name}")
    if args.what == "remove":
        store.save_bundle(args.name, ())
        _say(f"Removed {visible(args.name)}. What it allowed in a project stays allowed there.")
        return 0
    for rule in rules:
        _say(f"  {visible(rule_words(rule))}")
    folder = short_path(real_path(args.workspace))
    said = asyncio.run(read_line(f"Allow all of this in {folder}? [y/N] "))
    if (said or "").strip().lower() not in ("y", "yes"):
        _say("Nothing changed.")
        return 1
    for rule in rules:
        new = replace(
            moved(rule, _HERE, real_path(args.workspace)), id=f"r_{uuid.uuid4().hex[:10]}"
        )
        store.add_rule(here, new, about=real_path(args.workspace))
    _say(f"Allowed. {DIM}Take one back: yuyutsava permissions remove <id>{RESET}")
    return 0


def _confirm(args: argparse.Namespace, store: AccessStore) -> int:
    changed = [i for i in overview(store) if i.problem]
    if not changed:
        _say("Every file is as YUYUTSAVA wrote it.")
        return 0
    if not sys.stdin.isatty():
        raise ValueError("confirm needs a person at the terminal")
    for item in changed:
        assert item.problem is not None  # noqa: S101 — the filter above
        _say(f"\n{KEY}{item.file}{RESET}\n{visible(item.file.read_text(encoding='utf-8'))}")
        if item.problem.kind == "broken":
            _say(f"{WARN}It cannot be used: {item.problem.why}. Correct or delete it.{RESET}")
            continue
        answer = asyncio.run(read_line("Use it as it is now? [y/N] ")) or ""
        if answer.strip().lower() in ("y", "yes"):
            store.confirm(item.file)
            _say(f"{OK}In use.{RESET}")
    return 0


def _log(args: argparse.Namespace, store: AccessStore) -> int:
    try:
        found = store.log_file.read_text(encoding="utf-8").splitlines()[-max(args.n, 1) :]
    except OSError:
        found = []
    if not found:
        _say("No decisions yet.")
    for line in found:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.get("at", 0)))
        what = "; ".join(entry.get("what") or [entry.get("tool") or entry.get("file", "")])
        why = f" ({entry['why']})" if entry.get("why") else ""
        _say(f"{DIM}{at}{RESET}  {entry.get('decision', '')}: {visible(what)}{DIM}{why}{RESET}")
    return 0


def chat_permissions(args: list[str], workspace: Path, chat: str) -> list[str]:
    """``/permissions`` in a chat: this chat's, its project's and everyone's."""
    store = access_store()
    file = store.session_file(chat)
    match args:
        case ["remove", rule_id]:
            rule = store.remove_rule(rule_id)
            return [f"  Taken back: {rule_words(rule)}" if rule else f"  No permission {rule_id}."]
        case ["level", name] if name in LEVELS:
            store.set_level(file, name, about=chat)
            return [f"  This chat: {name}, {LEVEL_WORDS[name]}"]
        case []:
            here = (file, store.project_file(str(workspace)))
            items = [i for i in overview(store) if i.scope == EVERYWHERE or i.file in here]
            listed = [f"  {line}" for line in lines(items)]
            level = Gateway(workspace, store=store).level(chat)
            return [
                *(listed or ["  Nothing is allowed beyond the usual."]),
                "",
                f"  Level: {level}, {LEVEL_WORDS[level]}",
                f"  {DIM}/permissions remove <id> · /permissions level {'|'.join(LEVELS)}{RESET}",
            ]
        case _:
            return [f"  Use /permissions, /permissions remove <id> or level {'|'.join(LEVELS)}"]
