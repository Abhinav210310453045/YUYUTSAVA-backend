"""
Thin async filesystem and shell executor.

Called exclusively AFTER permission has been granted.
No permission logic lives here — only I/O.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import re
import secrets
import shutil
import socket
import stat
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx

from yuyutsava.agents.task_runner.file_tree import IGNORED_DIRS, matching
from yuyutsava.config.settings_file import without_loaded
from yuyutsava.permissions.zones import SearchFilter
from yuyutsava.platform import host_profile
from yuyutsava.platform.elevation import get_elevation_provider
from yuyutsava.platform.process import run_capture
from yuyutsava.sandbox.launch import Launch


async def execute_read(
    path: Path,
    offset: int = 0,
    limit: int | None = None,
) -> dict:
    """Read *path* and return a dict with content and pagination metadata.

    Args:
        path:   File to read.
        offset: 0-based line number to start from (default 0 = beginning).
        limit:  Maximum number of lines to return.  None = read to EOF.

    Returns a dict with keys:
        content        — the requested text slice (joined lines)
        total_lines    — total lines in the full file
        offset         — echoed back from the request
        returned_lines — number of lines actually returned
        has_more       — True when there are lines after this chunk
    """
    return await asyncio.to_thread(_sync_read_paginated, path, offset, limit)


#: How images, recordings and PDFs begin, where a text file never does.
_MEDIA_STARTS = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"%PDF-", b"RIFF", b"OggS", b"ID3")


async def is_media(path: Path) -> bool:
    """Whether *path* is an image, a recording or a PDF, which has no text to read."""

    def _look() -> bool:
        with path.open("rb") as file:
            head = file.read(12)
        return head.startswith(_MEDIA_STARTS) or head[4:8] == b"ftyp"

    return await asyncio.to_thread(_look)


async def execute_write(path: Path, content: str, *, append: bool = False) -> None:
    """Write *content* to *path*, creating parent directories as needed.

    ``append=True`` appends instead of overwriting (still creating the file
    and its parents when missing) — the ``.yuyutsava`` knowledge files are
    append-only, and a read-modify-write of a whole log would be both slow
    and clobber-prone.
    """
    await asyncio.to_thread(_sync_write, path, content, append)


async def execute_delete(path: Path) -> None:
    """Delete *path* (file or directory tree)."""
    await asyncio.to_thread(_sync_delete, path)


async def execute_list(path: Path, max_entries: int = 500) -> dict:
    """List entries in *path* (real filesystem).

    Returns a dict with keys:
        entries  — list of {name, path, type, size} (capped at max_entries)
        total    — total entry count before capping
        has_more — True when entries were truncated
    """
    return await asyncio.to_thread(_sync_list, path, max_entries)


async def execute_glob(
    root: Path,
    pattern: str,
    max_entries: int = 500,
    *,
    look: SearchFilter | None = None,
) -> dict:
    """Glob *pattern* under *root* (real filesystem).

    Patterns follow :func:`~yuyutsava.agents.task_runner.file_tree.matching`.
    Returns the same shape as ``execute_list``: files first, newest first, so the
    cap cuts the oldest. *look* leaves out what the user was not asked about.
    """
    return await asyncio.to_thread(_sync_glob, root, pattern, max_entries, look)


async def execute_run(
    command: str,
    cwd: Path,
    timeout: int = 120,
    *,
    elevated: bool = False,
) -> dict:
    """
    Run *command* in this host's native shell within *cwd*.

    The shell is chosen by the HostProfile — ``bash -c`` on POSIX,
    ``powershell -Command`` on Windows (never ``cmd.exe``) — so the model's
    OS-native command syntax runs correctly everywhere. We use
    ``create_subprocess_exec`` with an explicit argv (not ``_shell``) so there
    is no second layer of shell-quoting to get wrong.

    When *elevated* is True the command is routed through the platform
    elevation provider (UAC / admin osascript / pkexec) instead. The caller
    MUST have taken fresh CRITICAL consent first — this layer only executes.

    Returns a dict with keys: ``stdout``, ``stderr``, ``exit_code``.
    Raises ``asyncio.TimeoutError`` if the command exceeds *timeout* seconds.
    """
    cwd.mkdir(parents=True, exist_ok=True)

    if elevated:
        res = await get_elevation_provider().run_elevated(command, timeout=timeout)
        return {"stdout": res.stdout, "stderr": res.stderr, "exit_code": res.exit_code}

    return await _on_the_host(host_profile().shell_command(command), cwd, timeout)


async def execute_python(script: Path, cwd: Path, timeout: int = 120) -> dict:
    """Run *script* with this program's own Python, with all of the user's rights."""
    cwd.mkdir(parents=True, exist_ok=True)
    return await _on_the_host([sys.executable, str(script)], cwd, timeout)


@contextlib.asynccontextmanager
async def ready(argv: list[str], cwd: Path) -> AsyncIterator[Launch]:
    """*argv* with all of the user's rights, to be left running (``commands``)."""
    cwd.mkdir(parents=True, exist_ok=True)
    yield Launch(argv, dict(without_loaded(os.environ)), str(cwd), stop_leftovers=False)


async def _on_the_host(argv: list[str], cwd: Path, timeout: int) -> dict:
    # Without this program's own keys: the user allowed a command, not those.
    env = without_loaded(os.environ)
    # run_capture is loop-agnostic: on Windows the daemon runs on a Selector
    # loop (psycopg) that cannot create_subprocess_exec, so it spawns in a
    # worker thread; on POSIX it uses the native asyncio subprocess path.
    stdout_bytes, stderr_bytes, exit_code = await run_capture(
        argv, cwd=str(cwd), timeout=timeout, env=env
    )

    return {
        "stdout": stdout_bytes.decode(errors="replace").strip(),
        "stderr": stderr_bytes.decode(errors="replace").strip(),
        "exit_code": exit_code,
    }


async def execute_grep(
    pattern: str,
    path: Path,
    *,
    context_lines: int = 3,
    case_insensitive: bool = False,
    max_matches: int = 100,
    look: SearchFilter | None = None,
) -> dict:
    """Pure-Python recursive regex search — replaces shelling out to ``grep -rn``.

    Returns a ShellResult-shaped dict (``stdout``/``stderr``/``exit_code``) so
    the tool contract is unchanged. ``stdout`` lines are ``relpath:lineno:text``
    for matches and ``relpath-lineno-text`` for context (mirrors ``grep -n``),
    so returned line numbers still feed ``tr_read_file`` offsets. ``exit_code``
    follows grep: 0 = matches found, 1 = none, 2 = error. *look* leaves out what
    the user was not asked about; ``stderr`` says how much that was.
    """
    return await asyncio.to_thread(
        _sync_grep, pattern, path, context_lines, case_insensitive, max_matches, look
    )


#: ``execute_fetch``'s exit code for a download that is not what was wanted.
FAILED_CHECK = 65

#: A chain longer than this is a loop.
_MAX_REDIRECTS = 10


def _is_public(host: str) -> bool:
    """Whether every address *host* has is on the internet, not on this network."""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
        return all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)
    except (OSError, ValueError):
        return False


async def _open_following(client: httpx.AsyncClient, url: str, headers: dict) -> httpx.Response:
    """GET *url*, following redirects, but never from the internet to this network.

    The user said yes to the address they read. One on the internet that sends
    the request on to a router or a service on this computer is not that address.
    """
    started_public = await asyncio.to_thread(_is_public, httpx.URL(url).host)
    for _ in range(_MAX_REDIRECTS):
        response = await client.send(client.build_request("GET", url, headers=headers), stream=True)
        if response.next_request is None:
            return response
        await response.aclose()
        url = str(response.next_request.url)
        host = response.next_request.url.host
        if started_public and not await asyncio.to_thread(_is_public, host):
            raise ValueError(f"the address leads to {host}, which is not on the internet")
    raise ValueError("too many redirects")


async def execute_fetch(
    url: str,
    dest: Path,
    *,
    user_agent: str,
    timeout: int = 120,
    check: Callable[[str], tuple[bool, str, str | None]] = lambda _path: (True, "", None),
) -> dict:
    """Download *url* to *dest* with httpx — replaces shelling out to ``curl -fSL``.

    Follows redirects, sends a browser User-Agent, streams to disk, retries a
    couple of times on transport errors. Returns a ShellResult-shaped dict:
    ``exit_code`` mirrors curl (0 ok, 22 HTTP error, 7 connect/transport failure)
    or is :data:`FAILED_CHECK`; ``stdout`` is the type *check* found.

    It is written beside *dest* first and takes its place only once *check* is
    content, so a bad download never costs the file that is there now.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": user_agent}
    part = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.part")
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in (1, 2, 3):
                try:
                    failed = await _fetch_once(client, url, part, headers)
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    failed = (7, str(exc) or type(exc).__name__)
                if failed is None:
                    break
                code, said = failed
                if attempt == 3 or (code == 22 and not said.startswith("HTTP 5")):
                    return {"stdout": "", "stderr": said, "exit_code": code}
        ok, why, kind = await asyncio.to_thread(check, str(part))
        if not ok:
            return {"stdout": kind or "", "stderr": why, "exit_code": FAILED_CHECK}
        await asyncio.to_thread(os.replace, part, dest)
        return {"stdout": kind or "", "stderr": "", "exit_code": 0}
    except Exception as exc:  # noqa: BLE001 — surface any client-construction failure
        return {"stdout": "", "stderr": str(exc), "exit_code": 1}
    finally:
        part.unlink(missing_ok=True)


async def _fetch_once(
    client: httpx.AsyncClient, url: str, part: Path, headers: dict
) -> tuple[int, str] | None:
    """One try. ``None`` when *part* holds the file, else ``(exit code, why)``."""
    response = await _open_following(client, url, headers)
    try:
        if response.status_code >= 400:
            return 22, f"HTTP {response.status_code}"
        with part.open("wb") as fh:
            async for chunk in response.aiter_bytes():
                fh.write(chunk)
        return None
    finally:
        await response.aclose()


# ---------------------------------------------------------------------------
# Sync helpers (run inside asyncio.to_thread)
# ---------------------------------------------------------------------------


def _sync_read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _sync_read_paginated(
    path: Path,
    offset: int,
    limit: int | None,
) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    all_lines = text.splitlines(keepends=True)
    total_lines = len(all_lines)

    start = max(0, offset)
    end = total_lines if limit is None else min(start + limit, total_lines)
    slice_lines = all_lines[start:end]
    returned_lines = len(slice_lines)

    return {
        "content": "".join(slice_lines),
        "total_lines": total_lines,
        "offset": start,
        "returned_lines": returned_lines,
        "has_more": (start + returned_lines) < total_lines,
    }


def _sync_write(path: Path, content: str, append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as fh:
        fh.write(content)


def _sync_delete(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _entry_dict(p: Path) -> dict:
    try:
        if p.is_symlink():
            kind, size = "symlink", None
        elif p.is_dir():
            kind, size = "dir", None
        elif p.is_file():
            kind, size = "file", p.stat().st_size
        else:
            kind, size = "other", None
    except OSError:
        kind, size = "other", None
    return {"name": p.name, "path": str(p), "type": kind, "size": size}


def _sync_list(path: Path, max_entries: int) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Path does not exist: {path}")
    if not path.is_dir():
        raise NotADirectoryError(f"Path is not a directory: {path}")
    all_entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    total = len(all_entries)
    sliced = all_entries[:max_entries]
    return {
        "entries": [_entry_dict(p) for p in sliced],
        "total": total,
        "has_more": total > max_entries,
    }


def _sync_glob(
    root: Path, pattern: str, max_entries: int, look: SearchFilter | None = None
) -> dict:
    if not root.exists():
        raise FileNotFoundError(f"Root path does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Root path is not a directory: {root}")
    found = sorted(matching(root, pattern, look), key=_files_newest_first)
    return {
        "entries": [_entry_dict(p) for p in found[:max_entries]],
        "total": len(found),
        "has_more": len(found) > max_entries,
    }


def _files_newest_first(path: Path) -> tuple[bool, float, str]:
    """Sort key: what was worked on last is most likely what is wanted."""
    try:
        info = path.stat()
    except OSError:  # gone since it was listed, or a link to nothing
        return True, 0.0, str(path)
    return stat.S_ISDIR(info.st_mode), -info.st_mtime, str(path)


#: Files over this size are not searched: nobody means a dump or a database.
_GREP_MAX_FILE_BYTES = 5 * 1024 * 1024


def _sync_grep(
    pattern: str,
    path: Path,
    context_lines: int,
    case_insensitive: bool,
    max_matches: int,
    look: SearchFilter | None = None,
) -> dict:
    try:
        rx = re.compile(pattern, re.IGNORECASE if case_insensitive else 0)
    except re.error as exc:
        return {"stdout": "", "stderr": f"invalid regex: {exc}", "exit_code": 2}

    if path.is_file():
        files: list[Path] = [path]
        base = path.parent
    elif path.is_dir():
        files = []
        for root, dirs, names in os.walk(path):
            dirs[:] = [
                d for d in dirs if d not in IGNORED_DIRS and _may_see(look, os.path.join(root, d))
            ]
            files.extend(Path(root) / n for n in names if _may_see(look, os.path.join(root, n)))
        base = path
    else:
        return {"stdout": "", "stderr": f"path not found: {path}", "exit_code": 2}

    out: list[str] = []
    count = 0
    for fp in files:
        if count >= max_matches:
            break
        try:
            if fp.stat().st_size > _GREP_MAX_FILE_BYTES:
                continue
            raw = fp.read_bytes()
            if b"\x00" in raw[:8192]:  # binary sniff — skip
                continue
            lines = raw.decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        rel = os.path.relpath(fp, base)
        for i, line in enumerate(lines):
            if count >= max_matches:
                break
            if rx.search(line):
                lo = max(0, i - context_lines)
                hi = min(len(lines), i + context_lines + 1)
                for j in range(lo, hi):
                    sep = ":" if j == i else "-"
                    out.append(f"{rel}{sep}{j + 1}{sep}{lines[j]}")
                out.append("--")
                count += 1

    while out and out[-1] == "--":
        out.pop()
    left_out = look.left_out if look is not None else 0
    note = f"{left_out} private files or outside links were not searched" if left_out else ""
    return {"stdout": "\n".join(out), "stderr": note, "exit_code": 0 if count else 1}


def _may_see(look: SearchFilter | None, path: str) -> bool:
    return look is None or look.keeps(path, is_link=os.path.islink(path))
