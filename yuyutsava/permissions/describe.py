"""What each tool will do, worked out from its name and arguments.

One describer per tool. It follows the paths the tool will use, so the gateway
decides about the file that is really opened. A tool that has neither a describer
nor a place in :data:`HARMLESS` always asks, and
``test/permissions/test_every_tool_is_described.py`` fails for one of ours.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from yuyutsava.permissions import mcp_claims
from yuyutsava.permissions.facts import (
    Action,
    Connect,
    Do,
    Fact,
    McpCall,
    ProjectSkill,
    Run,
    Shown,
    Touch,
    UseTool,
)
from yuyutsava.permissions.zones import is_within, real_path
from yuyutsava.skills.registry import project_skill
from yuyutsava.storage.paths import WorkspaceLayout

#: Text shown in a question. More is cut, and the question says so.
_SHOW = 4000

_OWN_DATA = "reads or writes this program's own records, never a file you name"
_TALK = "talks to the user"
_FIND = "looks up tools or skills"
_HELPERS = "starts or checks a helper, whose own tools are each decided about"
_RUNNING = "reads or stops a command of this chat, which was decided about when it started"
_SEARCH = "asks the search service you set up"
_DRAW = "draws from the text in the call and keeps it with its own records"

#: Tools with nothing to decide about, each with why. Not a place for one that
#: takes a path, an address or a command.
HARMLESS: dict[str, str] = {
    **dict.fromkeys(
        (
            "ctx_compact ctx_fetch_artifact ctx_grep_artifact ctx_history ctx_history_grep "
            "ctx_history_message ctx_recall compact_conversation db_list db_query db_schema "
            "mem_save mem_search um_note um_read recall fetch_event todo_add todo_add_note "
            "todo_add_objective todo_assign_note todo_get todo_list todo_recall todo_set_status "
            "todo_update todo_update_objective write_todos"
        ).split(),
        _OWN_DATA,
    ),
    **dict.fromkeys("ask_user tr_ask_user".split(), _TALK),
    **dict.fromkeys("tool_search sk_search_skill sk_write_skill tr_sysinfo".split(), _FIND),
    **dict.fromkeys(
        (
            "task orch_submit start_async_task check_async_task update_async_task "
            "cancel_async_task list_async_tasks"
        ).split(),
        _HELPERS,
    ),
    **dict.fromkeys("tr_command_output tr_command_stop".split(), _RUNNING),
    **dict.fromkeys("ws_tavily_search ws_exa_search ws_exa_get_contents".split(), _SEARCH),
    **dict.fromkeys(
        (
            "artifact_create artifact_show todo_generate_artifact vis_chart vis_code vis_diagram "
            "vis_list_artifacts vis_math vis_show_artifact vis_table vis_timeline"
        ).split(),
        _DRAW,
    ),
}


@dataclass(frozen=True)
class Place:
    """What a describer needs to know about where it is."""

    project: Path
    #: The background command with a number: its text, and whether it is sandboxed.
    command: Callable[[int], tuple[str, bool] | None] = lambda _number: None


def absolute(raw: Any, project: Path) -> str:
    """*raw* as a real tool path: ``~`` expanded, relative to the project."""
    expanded = os.path.expanduser(str(raw or ""))
    return os.path.normpath(os.path.join(str(project), expanded))


def touch(do: Do, raw: Any, place: Place, *, whole_folder: bool = False) -> Touch:
    path = absolute(raw, place.project)
    return Touch(do, path, real_path(path), whole_folder)


def shorten(text: str, limit: int = _SHOW) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… {len(text) - limit:,} more characters"


def short_path(path: str) -> str:
    """``~/Documents/a`` for a path in the home folder."""
    home = os.path.expanduser("~")
    return f"~{path[len(home) :]}" if path == home or path.startswith(home + os.sep) else path


def place_words(path: str, project: str) -> str:
    """*path* as the user thinks of it: ``this project``, ``src`` in it, or ``~/other``."""
    if project and path == project:
        return "this project"
    if project and is_within(path, project):
        return os.path.relpath(path, project)
    return short_path(path)


def _texts(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    return tuple(str(v) for v in value if str(v).strip()) if isinstance(value, list) else ()


def _host(url: str) -> str:
    try:
        return (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return ""


def _hosts(value: Any) -> tuple[str, ...]:
    """Names from what a model writes for one: a name, ``name:443`` or a whole address."""
    return tuple(_host(v if "//" in v else f"//{v}") or v for v in _texts(value))


Args = Mapping[str, Any]
Described = tuple[tuple[Fact, ...], tuple[Shown, ...]]


def _reads(*, whole_folder: bool = False) -> Callable[[Args, Place], Described]:
    def describe(args: Args, place: Place) -> Described:
        return (touch(Do.READ, args.get("path"), place, whole_folder=whole_folder),), ()

    return describe


def _glob(args: Args, place: Place) -> Described:
    deep = "/" in str(args.get("pattern", "")).replace("\\", "/")
    return (touch(Do.READ, args.get("path"), place, whole_folder=deep),), ()


def _replacing(path: str, *, append: bool = False) -> tuple[Shown, ...]:
    """A line for what is already there, since the new text takes its place."""
    try:
        size = os.stat(path).st_size
    except OSError:
        return ()
    if append:
        return (Shown("Adds to", f"the end of the file there now ({size:,} bytes)"),)
    return (Shown("Replaces", f"the file there now ({size:,} bytes)"),)


def _write(args: Args, place: Place) -> Described:
    file = touch(Do.CHANGE, args.get("path"), place)
    text = shorten(str(args.get("content") or ""))
    return (file,), (
        *_replacing(file.real, append=bool(args.get("append"))),
        Shown("Text", text, block=True),
    )


def _delete(args: Args, place: Place) -> Described:
    found = touch(Do.DELETE, args.get("path"), place)
    # The link itself is what gets deleted, not what it leads to.
    parent = real_path(os.path.dirname(found.path))
    real = os.path.join(parent, os.path.basename(found.path))
    if not os.path.isdir(real) or os.path.islink(real):
        return (Touch(Do.DELETE, found.path, real),), ()
    count = sum(len(files) for _, _, files in os.walk(real))
    return (Touch(Do.DELETE, found.path, real, whole_folder=True),), (
        Shown("Also deletes", f"everything in this folder: {count:,} files"),
    )


def _deletes_in(args: Args, place: Place) -> tuple[str, ...]:
    return tuple(real_path(absolute(d, place.project)) for d in _texts(args.get("delete")))


def _reads_besides(args: Args, place: Place) -> tuple[Touch, ...]:
    """What the command says it reads outside the project, or that is private in it."""
    found = [touch(Do.READ, raw, place) for raw in _texts(args.get("read"))]
    folder = _folder(args, place)
    if folder and not is_within(folder, real_path(str(place.project))):
        found.append(touch(Do.READ, folder, place))
    return tuple(replace(t, whole_folder=os.path.isdir(t.real)) for t in found)


def _folder(args: Args, place: Place) -> str:
    raw = str(args.get("folder") or "").strip()
    return real_path(absolute(raw, place.project)) if raw else ""


def _sandboxed(args: Args, place: Place) -> Described:
    run = Run(
        str(args.get("command") or ""),
        sandboxed=True,
        folder=_folder(args, place),
        delete_in=_deletes_in(args, place),
        hosts=_hosts(args.get("hosts")),
        stays=bool(args.get("background")),
    )
    return (run, *_reads_besides(args, place)), ()


def _python(args: Args, place: Place) -> Described:
    script = touch(Do.READ, args.get("script_path"), place)
    run = Run(
        f"python {short_path(script.real)}",
        sandboxed=True,
        delete_in=_deletes_in(args, place),
        hosts=_hosts(args.get("hosts")),
        stays=bool(args.get("background")),
    )
    try:
        text = Path(script.real).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    facts = (run, script, *_reads_besides(args, place))
    return facts, (Shown("Script", shorten(text), block=True),) if text else ()


def _outside(args: Args, place: Place) -> Described:
    admin = bool(args.get("elevated"))
    stays = bool(args.get("background"))
    return (Run(str(args.get("command") or ""), sandboxed=False, admin=admin, stays=stays),), ()


def _typed(args: Args, place: Place) -> Described:
    """Text for a command that already runs.

    In the sandbox it can do no more than the command was allowed to. Outside, it could
    be anything: one yes to ``bash`` is not a yes to all that is typed into it.
    """
    running = place.command(int(args.get("number") or 0))
    if running is None or running[1]:  # no such command, or sandboxed
        return (), ()
    return (Run(str(args.get("text") or ""), sandboxed=False, typed_into=running[0]),), ()


def _fetch(args: Args, place: Place) -> Described:
    url = str(args.get("url") or "")
    saved = touch(Do.CHANGE, args.get("dest_path"), place)
    return (Connect(url, _host(url)), saved), _replacing(saved.real)


def _attach(args: Args, place: Place) -> Described:
    return ((touch(Do.READ, args["path"], place),), ()) if args.get("path") else ((), ())


def _skill(args: Args, place: Place) -> Described:
    """Nothing to decide, unless the instructions came with the project."""
    folder = WorkspaceLayout.for_workspace(place.project).skills
    found = project_skill(folder, str(args.get("name") or ""))
    if found is None:
        return (), ()
    text = found.path.read_text(encoding="utf-8", errors="replace")
    fact = ProjectSkill(found.name, hashlib.sha256(text.encode()).hexdigest())
    return (fact,), (Shown("It says", shorten(text), block=True),)


def _ahead(args: Args, place: Place) -> Described:
    """Everything ``tr_request_access`` names, one fact each."""
    folders = [(Do.READ, args.get("read")), (Do.CHANGE, args.get("write"))]
    commands, hosts = _texts(args.get("commands")), _hosts(args.get("hosts"))
    where = _folder(args, place)
    if not commands:
        folders.append((Do.DELETE, args.get("delete")))
    facts: list[Fact] = []
    for do, paths in folders:
        for raw in _texts(paths):
            found = touch(do, raw, place)
            facts.append(replace(found, whole_folder=os.path.isdir(found.real)))
    for command in commands:
        deletes = _deletes_in(args, place)
        facts.append(Run(command, sandboxed=True, folder=where, delete_in=deletes, hosts=hosts))
    if not commands:
        facts += [Connect(f"https://{host}/", host) for host in hosts]
    for name in _texts(args.get("mcp_tools")):
        server, _, tool = name.partition("__")
        if any(t.name == tool for t in mcp_claims.tools_of(server)):
            facts.append(mcp_claims.call_of(server, tool))
    return tuple(dict.fromkeys(facts)), ()


DESCRIBERS: dict[str, Callable[[Args, Place], Described]] = {
    "tr_read_file": _reads(),
    "tr_view_file": _reads(),
    "tr_ls": _reads(),
    "tr_glob": _glob,
    "tr_grep": _reads(whole_folder=True),
    "tr_write_file": _write,
    "tr_delete_file": _delete,
    "tr_execute_in_sandbox": _sandboxed,
    "tr_run_python": _python,
    "tr_execute": _outside,
    "tr_command_input": _typed,
    "tr_fetch_url": _fetch,
    "todo_attach_artifact": _attach,
    "sk_read_skill": _skill,
    "tr_request_access": _ahead,
}


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else repr(value)


def _arguments(args: Args) -> tuple[Shown, ...]:
    return tuple(
        Shown(str(k), shorten(_as_text(v), 1000)) for k, v in args.items() if k != "reason"
    )


def describe(
    tool: str,
    args: Args,
    place: Place,
    *,
    mcp: McpCall | None = None,
) -> Action:
    """The :class:`Action` for one call. Reads the disk, so not on the event loop."""
    reason = str(args.get("reason") or "")
    if mcp is not None:
        return Action(tool, (mcp,), reason, _arguments(args))
    if tool in DESCRIBERS:
        facts, shown = DESCRIBERS[tool](args, place)
        return Action(tool, facts, reason, shown, ahead=tool == "tr_request_access")
    if tool in HARMLESS:
        return Action(tool)
    return Action(tool, (UseTool(tool),), reason, _arguments(args))
