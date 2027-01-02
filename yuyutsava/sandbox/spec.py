"""What one sandboxed command may touch, before any operating system comes into it.

Built from the permit of the call (:func:`spec_for`), so the sandbox and the
question the user answered cannot disagree. Each system then enforces the same
description in its own way (:mod:`~yuyutsava.sandbox.seatbelt`,
:mod:`~yuyutsava.sandbox.bubblewrap`, :mod:`~yuyutsava.sandbox.docker`).

The model, everywhere:

- The **scratch folder**: anything.
- The **project**: read and change files, but not delete or rename them, except in
  the folders the user allowed. Renaming counts because it removes the old name,
  and replaces what has the new one.
- **Files other programs run later** (``.git``, editor settings): read only, unless
  the user allowed deleting there.
- **Private files and this program's own settings**: not even visible.
- The rest of the home folder: hidden, except where programs are installed.
- The **network**: only the websites the user allowed, through
  :mod:`~yuyutsava.sandbox.proxy`.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from yuyutsava.config.env import env_int
from yuyutsava.config.network import DEFAULT_DAEMON_PORT
from yuyutsava.permissions import Permit
from yuyutsava.permissions.facts import Do, Touch
from yuyutsava.permissions.zones import ZoneMap, is_within, own_files, real_path
from yuyutsava.platform import host_profile
from yuyutsava.storage.paths import WorkspaceLayout, state_dir

#: What a command keeps of this process's environment. A list of what to keep: a
#: list of what to drop would miss the next key somebody exports.
_ENV_KEPT = frozenset(
    "PATH LANG LANGUAGE TERM COLORTERM TZ USER LOGNAME SHELL COLUMNS LINES CI NO_COLOR "
    "FORCE_COLOR JAVA_HOME GOROOT VIRTUAL_ENV CONDA_PREFIX CONDA_DEFAULT_ENV NODE_ENV "
    "DEVELOPER_DIR SDKROOT HOMEBREW_PREFIX HOMEBREW_CELLAR HOMEBREW_REPOSITORY "
    "NVM_DIR NVM_BIN PYENV_ROOT PYENV_VERSION RBENV_ROOT RUSTUP_HOME VOLTA_HOME "
    "SystemRoot SystemDrive ComSpec PATHEXT WINDIR".split()
)

#: Where version managers keep themselves when nothing says so. A command has
#: another home folder and would look there.
_TOOL_HOMES = {
    "RUSTUP_HOME": ".rustup",
    "PYENV_ROOT": ".pyenv",
    "NVM_DIR": ".nvm",
    "RBENV_ROOT": ".rbenv",
    "VOLTA_HOME": ".volta",
}

#: Folders in a home folder that hold programs, not the user's own files.
_PROGRAM_FOLDERS = (
    ".nvm .volta .pyenv .rbenv .asdf .goenv .jenv .sdkman .bun .deno .rustup .cargo/bin "
    ".local/bin .local/lib .local/pipx .local/share/uv .local/share/mise .local/share/fnm "
    ".local/share/pnpm .local/share/pypoetry .npm-global .dotnet .m2/repository go/bin "
    "Library/pnpm miniconda3 anaconda3 miniforge3 mambaforge"
).split()


@dataclass(frozen=True)
class Spec:
    """One command's world. Every path is real: links already followed."""

    project: str
    cwd: str
    #: Anything goes here.
    scratch: tuple[str, ...]
    #: Besides the scratch folder: where deleting and renaming are allowed.
    delete_in: tuple[str, ...]
    #: Names that are read-only wherever they are in the project (``.git``).
    protected_names: tuple[str, ...]
    #: Names that are hidden wherever they are (``.env``), and those that are not.
    hidden_names: tuple[str, ...]
    shown_names: tuple[str, ...]
    #: Files and folders in the project that are hidden: our own settings.
    hidden: tuple[str, ...]
    #: Readable besides the project: programs, and what the user allowed.
    readable: tuple[str, ...]
    #: Hidden names and folders the user allowed for this command.
    revealed: tuple[str, ...]
    hosts: tuple[str, ...]
    #: Whether it may also talk to servers on this computer.
    loopback: bool
    home: str
    env: Mapping[str, str] = field(default_factory=dict)


#: Hosts that mean "a server on this computer".
_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})


def _program_folders(path_value: str) -> tuple[str, ...]:
    """Where the programs on the user's ``PATH`` and this one's own Python live."""
    home = os.path.expanduser("~")
    found = [os.path.join(home, f) for f in _PROGRAM_FOLDERS]
    found += [d for d in path_value.split(os.pathsep) if d and is_within(d, home) and d != home]
    found += [sys.prefix, sys.base_prefix, os.path.dirname(os.path.realpath(sys.executable))]
    real = [real_path(f) for f in found if os.path.isdir(f)]
    # `~` itself on the PATH, or a folder above it, would open everything.
    return tuple(dict.fromkeys(f for f in real if not is_within(real_path(home), f)))


@lru_cache(maxsize=1)
def _git_identity() -> dict[str, str]:
    """The user's name for commits, which git would look for in their real home."""
    found: dict[str, str] = {}
    git = shutil.which("git")
    for key, names in (
        ("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")),
        ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL")),
    ):
        if git is None:
            break
        try:
            done = subprocess.run(  # noqa: S603
                [git, "config", "--global", key], capture_output=True, text=True, timeout=5
            )
        except (OSError, subprocess.TimeoutExpired):
            break
        if value := done.stdout.strip():
            found.update(dict.fromkeys(names, value))
    return found


def _mac_tools(path: str) -> dict[str, str]:
    """The Mac's developer tools themselves, before the stand-ins in ``/usr/bin``.

    A stand-in (``git``, ``cc``, ``make``) finds the real one through a cache that is
    not in the sandbox, and complains on every call. The cache stays out: a command
    that could write it would choose which program the user's own ``git`` starts.
    """
    if sys.platform != "darwin":
        return {}
    try:
        tools = os.readlink("/var/db/xcode_select_link")
    except OSError:
        tools = "/Library/Developer/CommandLineTools"
    programs = os.path.join(tools, "usr", "bin")
    if not os.path.isdir(programs):
        return {}
    folders = [p for p in path.split(os.pathsep) if p]
    at = folders.index("/usr/bin") if "/usr/bin" in folders else len(folders)
    found = {"PATH": os.pathsep.join([*folders[:at], programs, *folders[at:]])}
    sdk = os.path.join(tools, "SDKs", "MacOSX.sdk")
    if os.path.isdir(sdk) and "SDKROOT" not in os.environ:
        found["SDKROOT"] = sdk
    return found


def _caches(home: str) -> dict[str, str]:
    """Where tools keep what they remember between runs: not in the project.

    They save it by renaming, so there it would fail, and pytest would leave the
    half-made folder behind.
    """
    found = {
        "RUFF_CACHE_DIR": os.path.join(home, ".ruff_cache"),
        "MYPY_CACHE_DIR": os.path.join(home, ".mypy_cache"),
    }
    # In Docker on Windows the path is another one, and this holds it inside a text.
    if not host_profile().is_windows:
        found["PYTEST_ADDOPTS"] = f"-o cache_dir={shlex.quote(os.path.join(home, '.pytest_cache'))}"
    return found


def environment(home: str, tmp: str) -> dict[str, str]:
    """What the command is told: no keys, a home folder of its own."""
    env = {k: v for k, v in os.environ.items() if k in _ENV_KEPT or k.startswith("LC_")}
    real_home = os.path.expanduser("~")
    for name, folder in _TOOL_HOMES.items():
        path = os.path.join(real_home, folder)
        if name not in env and os.path.isdir(path):
            env[name] = path
    return {
        **env,
        **_mac_tools(env.get("PATH", "")),
        **_git_identity(),
        "HOME": home,
        "USERPROFILE": home,
        "TMPDIR": tmp,
        "TMP": tmp,
        "TEMP": tmp,
        # Python saves these by renaming, which the project does not allow.
        "PYTHONPYCACHEPREFIX": os.path.join(home, ".pycache"),
        **_caches(home),
        "YUYUTSAVA_SANDBOX": "1",
    }


def deletable(spec: Spec) -> list[str]:
    """Where Landlock lets a command delete.

    It counts for everything below a folder, also for what is mounted there. So the
    system's temporary folders, which are the command's own and empty, are left out
    when the project is in one of them.
    """
    temporary = [t for t in ("/tmp", "/dev/shm") if not is_within(spec.project, t)]
    return [*spec.scratch, *spec.delete_in, *temporary]


def own_ports() -> tuple[int, ...]:
    """The ports this program itself listens on.

    It asks no password from programs on the same computer, so a command that
    reached one could answer the questions about itself. No permission opens them.
    """
    found = {env_int("YUYUTSAVA_DAEMON_PORT", None, DEFAULT_DAEMON_PORT), DEFAULT_DAEMON_PORT}
    for name in ("daemon.json", "async_host.json"):
        try:
            text = (state_dir() / name).read_text(encoding="utf-8")
        except OSError:
            continue
        found.update(int(port) for port in re.findall(r"://[^/\s\"]*:(\d{1,5})", text))
    return tuple(sorted(found))


def _hidden_folders(zones: ZoneMap) -> tuple[str, ...]:
    """What a project that is a whole home folder would otherwise show."""
    private = [f for rule in zones.private_rules() for f in rule.folders]
    ours = [*zones.own_in_project, *own_files(), real_path(str(state_dir()))]
    return tuple(f for f in (*private, *ours) if is_within(f, zones.project))


def spec_for(permit: Permit, layout: WorkspaceLayout, cwd: Path) -> Spec:
    """The world for the command *permit* allows. Makes its home and temp folders."""
    zones: ZoneMap = permit.zones
    run = permit.run
    home, tmp = layout.tmp / "home", layout.tmp / "run"
    for folder in (home, tmp, *(() if run.folder else (cwd,))):
        folder.mkdir(parents=True, exist_ok=True)
    if not cwd.is_dir():
        raise NotADirectoryError(f"there is no folder {cwd}")
    reads = tuple(f.real for f in permit.action.facts if isinstance(f, Touch) and f.do is Do.READ)
    # Only the scratch folder itself: a command may start in the project.
    scratch = tuple(dict.fromkeys(zones.scratch))
    private = zones.private_rules()
    later = zones.runs_later_rules()
    env = environment(str(home), str(tmp))
    return Spec(
        project=zones.project,
        cwd=real_path(str(cwd)),
        scratch=scratch,
        delete_in=tuple(d for d in run.delete_in if not any(is_within(d, s) for s in scratch)),
        protected_names=tuple(n for rule in later for n in rule.names),
        # Certificates are public and everywhere in installed packages; a program
        # that cannot read its own cannot open a secure connection.
        hidden_names=tuple(n for rule in private for n in rule.names if n != "*.pem"),
        shown_names=tuple(n for rule in private for n in rule.exceptions),
        hidden=_hidden_folders(zones),
        readable=(*_program_folders(env.get("PATH", "")), *reads),
        revealed=reads,
        hosts=tuple(h for h in run.hosts if h not in _LOCAL),
        loopback=any(h in _LOCAL for h in run.hosts),
        home=real_path(str(home)),
        env=env,
    )
