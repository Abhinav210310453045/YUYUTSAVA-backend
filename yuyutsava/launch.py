"""The ``yuyutsava`` command, on whatever Python the user has.

YUYUTSAVA's libraries have builds for some Python versions only, and nobody should have
to know which. On a Python that fits, this goes straight on to :mod:`yuyutsava.cli.entry`.
On any other, the package was installed without its libraries but with ``uv``
(``scripts/build_release.py`` marks them so), and this uses it to make an environment that
does fit, with the same version of YUYUTSAVA, and starts that one instead.

There is one such environment for the user's account, in ``~/.local/share/yuyutsava`` on
every system, and every folder uses it. Not in ``AppData``: Python from the Microsoft
Store has its writes there moved elsewhere. Not in ``~/.yuyutsava``: that is private data,
which sandboxed commands cannot see. It has one folder per version, because a program that
is running cannot be deleted on Windows, and must not lose its files anywhere else.

It is made at the first start, for uv and pip run nothing of a package's during an install.

Read by Pythons as old as 3.9, before any library is there. So: the standard library
only, no newer syntax, and of the package only :mod:`yuyutsava.installed`, until the Python
fits.
That is also why what differs on Windows is here and not in :mod:`yuyutsava.platform`.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

from yuyutsava.installed import (
    DIST,
    NEWEST,
    NOTE,
    OLDEST,
    PYTHON_FOR,
    asked_for,
    dotted,
    note,
    sqlite_problem,
)

_WINDOWS = os.name == "nt"
_IN_USE = "in-use"
_ROOT = Path(__file__).resolve().parent.parent


class Need(NamedTuple):
    """Why this Python will not do, and which one will."""

    reason: str
    #: As uv takes it: a version or a range.
    python: str
    #: One that uv brings, for the system's own is not complete.
    managed: bool = False


class NotReady(Exception):
    """The environment could not be made. The message is for the user."""


def need(extras: tuple[str, ...]) -> Need | None:
    """What YUYUTSAVA needs instead of the Python that is running, if anything."""
    running = sys.version_info[:2]
    yours = f"You have Python {dotted(running)}."
    for extra in extras:
        only = PYTHON_FOR.get(extra)
        if only is not None and only != running:
            return Need(f"{yours} With {extra}, YUYUTSAVA needs {dotted(only)}", dotted(only))
    fits = f">={dotted(OLDEST)},<{NEWEST[0]}.{NEWEST[1] + 1}"
    if not OLDEST <= running <= NEWEST:
        return Need(f"{yours} YUYUTSAVA needs {dotted(OLDEST)} to {dotted(NEWEST)}", fits)
    if problem := sqlite_problem():
        return Need(f"{problem[0].upper()}{problem[1:]}", fits, managed=True)
    return None


# -- the environment ---------------------------------------------------------------


def home() -> Path:
    """Where the environments are: one place for the account, the same on every system."""
    return Path.home() / ".local" / "share" / DIST


def _uv() -> str:
    """The ``uv`` that came with this package, or the user's; ``""`` without one."""
    try:
        import uv  # noqa: PLC0415 — installed only where it is needed

        return str(uv.find_uv_bin())
    except (ImportError, AttributeError, OSError):
        return shutil.which("uv") or ""


def _version() -> str:
    from importlib import metadata  # noqa: PLC0415 — slow, and rarely needed

    return metadata.version(DIST)


def _package(extras: tuple[str, ...]) -> str:
    """This very version, as uv takes it: from the file it was installed from, or PyPI."""
    from importlib import metadata  # noqa: PLC0415 — slow, and rarely needed

    name = f"{DIST}[{','.join(extras)}]" if extras else DIST
    try:
        url = json.loads(metadata.distribution(DIST).read_text("direct_url.json") or "{}")
        if "archive_info" in url:
            return f"{name} @ {url['url']}"
    except (ValueError, KeyError, TypeError):
        pass
    return f"{name}=={_version()}"


def _bin(folder: Path, program: str) -> Path:
    return folder / ("Scripts" if _WINDOWS else "bin") / (program + (".exe" if _WINDOWS else ""))


def _folder(wanted: Need, extras: tuple[str, ...]) -> Path:
    """This version's folder, another one for other features. Short: Windows allows a
    path 260 characters, and the libraries take 150."""
    import zlib  # noqa: PLC0415 — rarely needed

    kind = ",".join(sorted(extras)) + ("!" if wanted.managed else "")
    return home() / (_version() + (f"-{zlib.crc32(kind.encode()):08x}" if kind else ""))


def _run(command: list[str], doing: str) -> None:
    """Run one step of uv's, with the seconds counting, for it can take minutes."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PYTHON")}
    redraws = sys.stderr.isatty()
    start = time.monotonic()
    with tempfile.TemporaryFile() as said:
        # From our own folder: uv would obey the settings of a project it is run in.
        step = subprocess.Popen(
            command, cwd=str(home()), env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=said
        )
        try:
            _say(f"  {doing}...", end="" if redraws else "\n")
            while True:
                try:
                    code = step.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    if redraws:
                        _say(f"\r  {doing}... {time.monotonic() - start:.0f} s", end="")
        except BaseException:
            step.kill()
            step.wait()
            raise
        finally:
            if redraws:
                _say("")
        if code:
            said.seek(0)
            raise NotReady(said.read().decode("utf-8", "replace").strip())


def _make(folder: Path, wanted: Need, extras: tuple[str, ...], uv: str) -> None:
    _say(f"{wanted.reason}, so it is getting its own.")
    _say("Yours stays as it is. This happens once and needs the internet.")
    if folder.exists():
        shutil.rmtree(str(folder))  # begun and never finished
    managed = ["--managed-python"] if wanted.managed else []
    _run([uv, "venv", *managed, "--python", wanted.python, str(folder)], "Getting Python")
    python = str(_bin(folder, "python"))
    _run([uv, "pip", "install", "--python", python, _package(extras)], "Getting the libraries")
    owner = {"prefix": sys.prefix, "python": sys.executable, "version": _version()}
    unfinished = folder / (NOTE + ".new")
    unfinished.write_text(json.dumps(owner), encoding="utf-8")
    os.replace(str(unfinished), str(folder / NOTE))


def environment(wanted: Need, extras: tuple[str, ...]) -> Path:
    """The environment that fits, made now if it is not there yet."""
    folder = _folder(wanted, extras)
    if not note(folder):
        uv = _uv()
        if not uv:
            raise NotReady("uv is missing, which gets Python and the libraries.")
        with _alone(wait=True):
            if not note(folder):  # another window may have made it meanwhile
                _make(folder, wanted, extras, uv)
    remove_others(folder)
    return folder


def remove_others(keep: Path | None) -> None:
    """Remove this install's environments besides *keep*, unless one is running."""
    try:
        others = [p for p in home().iterdir() if p.is_dir() and p != keep]
    except OSError:
        return
    if not others:
        return
    with contextlib.suppress(OSError), _alone(wait=False) as mine:
        for folder in others if mine else []:
            owner = note(folder).get("prefix")
            if owner in (None, sys.prefix) or not Path(owner).exists():
                _remove(folder)


def _remove(folder: Path) -> None:
    if _WINDOWS:
        # A folder with a running program in it cannot be renamed, so nothing is half gone.
        gone = folder.with_name(f"{folder.name}.old")
        with contextlib.suppress(OSError):
            if folder != gone and folder.suffix != ".old":
                os.replace(str(folder), str(gone))
                folder = gone
            shutil.rmtree(str(folder), ignore_errors=True)
        return
    import fcntl  # noqa: PLC0415 — not on Windows

    with contextlib.suppress(OSError):
        with open(folder / _IN_USE, "ab") as running:
            fcntl.flock(running, fcntl.LOCK_EX | fcntl.LOCK_NB)
            shutil.rmtree(str(folder), ignore_errors=True)


@contextlib.contextmanager
def _alone(*, wait: bool) -> Iterator[bool]:
    """Be the only one changing the environments; ``False`` if another is and not *wait*.

    The system lets go of the lock when a program ends, however it ends.
    """
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / "lock", "ab") as file:
        told = False
        while not _lock(file):
            if not wait:
                yield False
                return
            if not told:
                _say("Another window is getting YUYUTSAVA ready. Waiting for it.")
                told = True
            time.sleep(0.3)
        yield True


def _lock(file: Any) -> bool:
    try:
        if _WINDOWS:
            import msvcrt  # noqa: PLC0415 — only on Windows

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl  # noqa: PLC0415 — not on Windows

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


#: Open for as long as this program runs; see :func:`_mark_in_use`.
_running: list[Any] = []


def _mark_in_use() -> None:
    """Keep a newer version from deleting the files under this one. Windows does itself."""
    if _WINDOWS:
        return
    import fcntl  # noqa: PLC0415 — not on Windows

    with contextlib.suppress(OSError):
        file = open(Path(sys.prefix) / _IN_USE, "ab")  # noqa: SIM115 — held until the end
        fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        _running.append(file)


# -- starting ----------------------------------------------------------------------


def _hand_over(folder: Path) -> int:
    """Become the YUYUTSAVA in *folder*; on Windows, start it and wait."""
    command = [str(_bin(folder, DIST)), *sys.argv[1:]]
    for name in ("PYTHONHOME", "__PYVENV_LAUNCHER__"):  # they are about this Python
        os.environ.pop(name, None)
    sys.stdout.flush()
    sys.stderr.flush()
    if not _WINDOWS:
        os.execv(command[0], command)
    program = subprocess.Popen(command)
    while True:
        try:
            return program.wait()
        except KeyboardInterrupt:
            continue  # it got the Ctrl+C too, and decides what that means


def _say(text: str, end: str = "\n") -> None:
    sys.stderr.write(text + end)
    sys.stderr.flush()


def _go_on() -> int:
    from yuyutsava.cli.entry import main as start  # noqa: PLC0415 — only a Python that fits

    return start()


def main() -> int:
    """Console-script entry point (``pyproject.toml`` → ``yuyutsava``)."""
    if (_ROOT / "pyproject.toml").is_file():
        return _go_on()  # a checkout: `uv sync` picked its Python
    prefix = Path(sys.prefix)
    if note(prefix):
        _mark_in_use()
        return _go_on()
    extras = asked_for(prefix).extras
    wanted = need(extras)
    if wanted is None:
        remove_others(None)
        return _go_on()
    if wanted.managed and not _uv():
        return _go_on()  # which says what is wrong and the command that fixes it
    if sys.argv[1:2] in (["--version"], ["-V"]):
        sys.stdout.write(f"{DIST} {_version()}\n")
        return 0
    try:
        folder = environment(wanted, extras)
    except KeyboardInterrupt:
        _say("\nStopped. Run yuyutsava again to continue.")
        return 130
    except (NotReady, OSError) as exc:
        _say("\nYUYUTSAVA could not get what it needs. Check the internet connection,")
        _say(f"then run yuyutsava again. What went wrong:\n\n{exc}")
        return 1
    return _hand_over(folder)


if __name__ == "__main__":
    sys.exit(main())
