"""The sandbox in Docker: one container per command, gone when it ends.

A container each, not one kept running, because what a command may touch is
different every time and a container's mounts are fixed when it starts. Stopping a
command is then stopping its container, with everything it started.

On a Mac and Linux files have the same path inside as outside. On Windows they
cannot, so the project is ``/workspace`` there and its state folder ``/yuyutsava``
(:func:`inside_path`).

Docker Desktop's Linux has no Landlock, so deleting cannot be taken away by itself
there: the project is read-only until the user allows a command to change it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import uuid
from pathlib import Path, PurePosixPath

from yuyutsava.config.execution import DockerSettings
from yuyutsava.permissions.zones import is_within
from yuyutsava.platform import host_profile
from yuyutsava.platform.process import run_capture
from yuyutsava.sandbox import inside, relay
from yuyutsava.sandbox.bubblewrap import can_forbid_deleting
from yuyutsava.sandbox.in_project import Found, look, set_aside_planted
from yuyutsava.sandbox.proxy import WebGate
from yuyutsava.sandbox.spec import Spec
from yuyutsava.storage.paths import (
    CONTAINER_STATE_MOUNT,
    CONTAINER_WORKSPACE_MOUNT,
    WorkspaceLayout,
)

logger = logging.getLogger("yuyutsava.sandbox.docker")

#: The folder with the Dockerfile that came with this version.
IMAGE_FOLDER = Path(__file__).resolve().parent

_PORT = 3128
_HELPER = "/yuyutsava-inside.py"

#: Of the command's environment, what is about the command and not this computer.
_ENV_KEPT = (
    "HOME",
    "TMPDIR",
    "TMP",
    "TEMP",
    "PYTHONPYCACHEPREFIX",
    "YUYUTSAVA_SANDBOX",
    "RUFF_CACHE_DIR",
    "MYPY_CACHE_DIR",
    "PYTEST_ADDOPTS",
)


def missing(image: str) -> tuple[str, str]:
    """``(why there is no sandbox, how to get it)``; two empty texts when there is one."""
    docker = shutil.which("docker")
    if docker is None:
        return "Docker is not installed.", "Install Docker, start it, and start YUYUTSAVA again."

    def _said(*args: str) -> str | None:
        """What docker printed, or ``None`` when it failed."""
        try:
            done = subprocess.run([docker, *args], capture_output=True, text=True, timeout=15)  # noqa: S603
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    if _said("info") is None:
        return "Docker is not running.", "Start Docker. Nothing else is needed."
    # Not `image inspect`: Docker Desktop does not find an image by name there until
    # it has run once.
    if not _said("images", "-q", image):
        return (
            f"Docker has no image called {image}.",
            f'Make it once with `docker build -t {image} "{IMAGE_FOLDER}"`.',
        )
    return "", ""


def inside_path(path: str, layout: WorkspaceLayout) -> str:
    """Where *path* is in the container."""
    if not host_profile().is_windows:
        return path
    for root, mount in (
        (str(layout.state), CONTAINER_STATE_MOUNT),
        (str(layout.root), CONTAINER_WORKSPACE_MOUNT),
    ):
        if is_within(path, root):
            rest = Path(os.path.relpath(path, root)).parts
            return str(PurePosixPath(mount, *(p for p in rest if p != ".")))
    return str(PurePosixPath("/mnt", Path(path).name))


def _mounts(spec: Spec, found: Found, layout: WorkspaceLayout, *, landlock: bool) -> list[str]:
    """The ``-v`` options, outer folders first."""
    empty = layout.tmp / "empty"
    empty.touch()
    # By where it goes, the last word winning: Docker takes one mount per place, and
    # puts deeper ones over shallower ones by itself.
    at: dict[str, str] = {}
    empty_folders: list[str] = []

    def mount(source: str, target: str, *, write: bool) -> None:
        place = inside_path(target, layout)
        at[place] = f"{source}:{place}{'' if write else ':ro'}"

    mount(spec.project, spec.project, write=landlock)
    if not landlock:
        for path in spec.delete_in:
            if os.path.exists(path):
                mount(path, path, write=True)
    explicit = [p for p in found.protected if any(is_within(d, p) for d in spec.delete_in)]
    for path in found.protected:
        if path not in explicit:
            mount(path, path, write=False)
    for path in explicit:
        for name in ("hooks", "config"):
            guarded = os.path.join(path, name)
            if os.path.basename(path) == ".git" and os.path.exists(guarded):
                mount(guarded, guarded, write=False)
    for path in found.hidden:
        if os.path.isdir(path):
            empty_folders.append(inside_path(path, layout))
        else:
            mount(str(empty), path, write=False)
    for path in spec.revealed:
        mount(path, path, write=False)
    for path in spec.scratch:
        os.makedirs(path, exist_ok=True)
        mount(path, path, write=True)
    out = [part for volume in at.values() for part in ("-v", volume)]
    return out + [part for folder in empty_folders for part in ("--tmpfs", folder)]


async def run(  # noqa: PLR0913 — one command and everything around it
    spec: Spec,
    gate: WebGate,
    command: list[str],
    timeout: int,
    settings: DockerSettings,
    layout: WorkspaceLayout,
) -> tuple[bytes, bytes, int]:
    docker = shutil.which("docker") or "docker"
    name = f"yuyutsava-{uuid.uuid4().hex[:12]}"
    landlock = can_forbid_deleting()
    found = await asyncio.to_thread(look, spec)
    options = await asyncio.to_thread(_mounts, spec, found, layout, landlock=landlock)
    env = {k: inside_path(v, layout) for k, v in spec.env.items() if k in _ENV_KEPT}
    env |= {k: v for k, v in spec.env.items() if k.startswith("GIT_")}
    web = bool(spec.hosts)
    if web:
        env |= gate.env(_PORT)
    if web or landlock:
        asked = {
            "delete": [inside_path(p, layout) for p in (*spec.scratch, *spec.delete_in)] + ["/tmp"]
            if landlock
            else None,
            "wait": _PORT if web else None,
        }
        helper = str(Path(inside.__file__).resolve())
        options += ["-v", f"{helper}:{_HELPER}:ro"]
        command = ["python3", "-I", _HELPER, json.dumps(asked), *command]
    user = [] if host_profile().is_windows else ["--user", f"{os.getuid()}:{os.getgid()}"]
    argv = [
        *(docker, "run", "--rm", "--init", "--name", name),
        *("--network", "none"),
        *("--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only"),
        *("--tmpfs", "/tmp:rw,exec,size=256m"),
        *("--memory", settings.memory, "--cpus", settings.cpus),
        *("--pids-limit", str(settings.pids_limit)),
        *user,
        *options,
        *("-w", inside_path(spec.cwd, layout)),
        # Names only: the values travel in the client's environment, where the
        # password of the web gate is not in every process list.
        *(part for key in env for part in ("-e", key)),
        settings.image,
        *command,
    ]
    carrying = asyncio.create_task(_carry(docker, name, gate.port)) if web else None
    finished = False
    try:
        out, err, code = await run_capture(argv, env={**os.environ, **env}, timeout=timeout)
        finished = True
    finally:
        if carrying is not None:
            carrying.cancel()
            await asyncio.gather(carrying, return_exceptions=True)
        if not finished:
            # Stopping the client does not stop the container.
            with contextlib.suppress(Exception):
                await run_capture([docker, "rm", "-f", name], timeout=30)
        planted = await asyncio.to_thread(set_aside_planted, spec, found)
    if planted:
        err += (
            f"\n[sandbox] {', '.join(planted)} runs in other programs later, so it was moved "
            "to the scratch folder. Write such a file with tr_write_file, which asks."
        ).encode()
    return out, err, code


async def _carry(docker: str, name: str, gate_port: int) -> None:
    """Hold the pipe to the web gate for as long as the container runs."""
    asked = json.dumps({"port": _PORT})
    for _ in range(100):
        proc = await asyncio.create_subprocess_exec(
            *(docker, "exec", "-i", name, "python3", "-I", _HELPER, asked),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert proc.stdin is not None and proc.stdout is not None  # noqa: S101 — both are PIPE
        try:
            await relay.carry(proc.stdout, proc.stdin, gate_port)
        finally:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        await asyncio.sleep(0.1)  # the container was not up yet
