"""The sandbox on Linux and in WSL2: ``bubblewrap``, which needs no administrator.

The command gets a file system of its own, made of what it may see: the system's
programs read-only, an empty home folder, the project, the scratch folder. What is
not mounted does not exist for it. It has its own processes and no network.

Mounts can make the project read-only or not. Landlock then takes away deleting in
it (:mod:`~yuyutsava.sandbox.inside`). On a kernel without Landlock the project is
read-only until the user allows changing it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from yuyutsava.permissions.zones import is_within
from yuyutsava.platform.process import run_capture
from yuyutsava.sandbox import inside, relay
from yuyutsava.sandbox.in_project import Found, look, set_aside_planted
from yuyutsava.sandbox.proxy import WebGate
from yuyutsava.sandbox.spec import Spec, deletable

_INSTALL_IT = (
    "Install it with your package manager, for example `sudo apt install bubblewrap`, and "
    "start YUYUTSAVA again."
)
_LET_IT_WORK = (
    "Ubuntu 23.10 and later forbid this to every program until you allow it. How: "
    "https://github.com/Abhinav210310453045/YUYUTSAVA-backend/blob/main/docs/guides/"
    "permissions.md#ubuntu"
)


def how_to_get_it() -> str:
    """What to do about :func:`missing`."""
    return _LET_IT_WORK if shutil.which("bwrap") else _INSTALL_IT


_SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/opt", "/nix", "/snap")

#: The port the relay listens on in the sandbox, whose network is its own.
_PORT = 3128


@lru_cache(maxsize=1)
def missing() -> str:
    """Why there is no sandbox here; empty when there is one."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return "The sandbox for commands needs a small program, bubblewrap."
    probe = [bwrap, "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "true"]
    try:
        done = subprocess.run(probe, capture_output=True, text=True, timeout=10)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"bubblewrap does not start: {exc}"
    if done.returncode:
        return f"bubblewrap is installed but not allowed to work here: {done.stderr.strip()[:200]}"
    return ""


@lru_cache(maxsize=1)
def can_forbid_deleting() -> bool:
    return sys.platform == "linux" and inside.landlock_version() >= 1


def _system_mounts() -> list[str]:
    out: list[str] = []
    for path in _SYSTEM:
        if os.path.islink(path):
            out += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            out += ["--ro-bind", path, path]
    return out + ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]


def _protected_mounts(spec: Spec, found: Found) -> list[str]:
    """What stays read-only in the project, whatever folder may be deleted in."""
    out: list[str] = []
    for path in found.protected:
        if not any(is_within(d, path) for d in spec.delete_in):
            out += ["--ro-bind", path, path]
        elif os.path.basename(path) == ".git":
            # `git commit` needs `.git`. Nothing needs to plant a hook in it.
            guarded = [os.path.join(path, name) for name in ("hooks", "config")]
            out += [part for g in guarded if os.path.exists(g) for part in ("--ro-bind", g, g)]
    return out


def mounts(spec: Spec, found: Found, *, landlock: bool) -> list[str]:
    """The ``bwrap`` options for one command's file system, wide first, narrow last."""
    out = _system_mounts()
    for path in spec.readable:
        if os.path.exists(path) and not any(is_within(path, s) for s in _SYSTEM):
            out += ["--ro-bind", path, path]
    out += ["--bind" if landlock else "--ro-bind", spec.project, spec.project]
    for path in filter(os.path.exists, spec.delete_in):
        out += ["--bind", path, path]
    out += _protected_mounts(spec, found)
    for path in found.hidden:
        out += ["--tmpfs", path] if os.path.isdir(path) else ["--ro-bind", "/dev/null", path]
    for path in spec.revealed:
        if is_within(path, spec.project):
            out += ["--ro-bind", path, path]
    for path in spec.scratch:
        os.makedirs(path, exist_ok=True)
        out += ["--bind", path, path]
    # Our own helper, which then starts the command.
    helper = str(Path(inside.__file__).resolve())
    out += ["--ro-bind", helper, helper]
    # Last, for nothing can be mounted after it: the folders above were made in an
    # empty root. A file written there would seem saved and be gone afterwards.
    return [*out, "--remount-ro", "/"]


async def run(
    spec: Spec, gate: WebGate, command: list[str], timeout: int
) -> tuple[bytes, bytes, int]:
    landlock = can_forbid_deleting()
    found = await asyncio.to_thread(look, spec)
    script = str(Path(inside.__file__).resolve())
    ours, theirs = socket.socketpair()
    asked = {
        "delete": deletable(spec) if landlock else None,
        "relay": theirs.fileno(),
        "port": _PORT,
    }
    python = os.path.realpath(sys.executable)
    argv = [
        shutil.which("bwrap") or "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        *mounts(spec, found, landlock=landlock),
        *("--chdir", spec.cwd),
        *(python, "-I", script, json.dumps(asked), *command),
    ]
    reader, writer = await asyncio.open_connection(sock=ours)
    carrying = asyncio.create_task(relay.carry(reader, writer, gate.port))
    try:
        out, err, code = await run_capture(
            argv,
            cwd=spec.cwd,
            env={**spec.env, **gate.env(_PORT)},
            timeout=timeout,
            stop_leftovers=True,
            pass_fds=(theirs.fileno(),),
        )
    finally:
        theirs.close()
        carrying.cancel()
        writer.close()
        planted = await asyncio.to_thread(set_aside_planted, spec, found)
    if planted:
        err += (
            f"\n[sandbox] {', '.join(planted)} runs in other programs later, so it was moved "
            "to the scratch folder. Write such a file with tr_write_file, which asks."
        ).encode()
    return out, err, code
