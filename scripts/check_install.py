#!/usr/bin/env python
"""Install a built wheel the way a user does, on several Pythons, and start it.

    python scripts/check_install.py dist/yuyutsava-1.1.0-py3-none-any.whl
    python scripts/check_install.py <wheel> --python 3.15 --with pip
    python scripts/check_install.py <wheel> --python 3.13 --extra voice

``--version`` proves little: 1.0.0rc5 printed it on Python 3.13 and then refused to
start. So each install also keeps something on disk (``config check``) and gets as far
as wanting a model, which loads the whole program.

Where YUYUTSAVA has to get a Python of its own (``yuyutsava/launch.py``), it is also
started without the internet, twice at once, over a half-made environment and from two
folders; and an uninstall must leave the user's own files alone.

Nothing is called and nothing of the user's is touched: the home folder is a temporary
one, with a space in its name.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PYTHONS = ("3.11", "3.12", "3.13", "3.14")
#: The Python an optional feature needs; test_installation keeps it equal to the launcher's.
VOICE = "3.11"
NO_MODEL = "No AI model is set up yet"
KEPT = "kept on this computer"
#: As long as a Windows user name can be, and as long as a path can be there.
WINDOWS_HOME, WINDOWS_PATH = len("C:\\Users\\") + 20, 260


class Computer:
    """A temporary user account, with this one's downloads so that it is quick."""

    def __init__(self, folder: Path) -> None:
        self.home = folder / "Jo Doe"
        self.own = self.home / ".local" / "share" / "yuyutsava"
        self.env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
        for name in ("LLM_PROVIDER", "VIRTUAL_ENV", "YUYUTSAVA_HOME"):
            self.env.pop(name, None)
        for name, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):
            self.env.setdefault(name, self.run(["uv", what, "dir"]).strip())
        self.env |= {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "UV_TOOL_DIR": str(self.home / "tools"),
            "UV_TOOL_BIN_DIR": str(self.home / "bin"),
            "PIPX_HOME": str(self.home / "pipx"),
            "PIPX_BIN_DIR": str(self.home / "bin"),
            "PYTHON_DOTENV_DISABLED": "1",
        }
        self.folders = [self.home / "one", self.home / "two words"]
        #: Where the installing is done: pip leaves things of its own there.
        self.elsewhere = self.home / "elsewhere"
        for made in (*self.folders, self.elsewhere):
            made.mkdir(parents=True)

    def run(
        self, command: list[str], *, ends: int = 0, folder: int | None = None, **env: str
    ) -> str:
        done = subprocess.run(
            command,
            env=self.env | env,
            cwd=self.folders[folder] if folder is not None else getattr(self, "elsewhere", None),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        said = done.stdout + (done.stderr if hasattr(self, "folders") else "")
        if done.returncode != ends:
            raise SystemExit(
                f"{' '.join(command)}\nended with {done.returncode}, not {ends}:\n{said}"
            )
        return said

    def install(self, wheel: Path, python: str, extra: str, tool: str) -> str:
        """Install it, and give the command that starts it."""
        target = f"yuyutsava[{extra}] @ {wheel.as_uri()}" if extra else str(wheel)
        where = self.home / "bin"
        if tool == "uv":
            self.run(["uv", "tool", "install", "--python", python, target])
        elif tool == "pipx":
            self.run(["uv", "python", "install", "--no-bin", python])
            found = self.run(["uv", "python", "find", "--no-project", python]).split("\n")[0]
            self.run(["uvx", "pipx", "install", "--python", found, target])
        else:
            made = self.home / "venv"
            self.run(["uv", "venv", "--seed", "--no-project", "--python", python, str(made)])
            where = made / ("Scripts" if os.name == "nt" else "bin")
            pip = str(where / "python")
            self.run([pip, "-m", "pip", "install", "--disable-pip-version-check", target])
        command = shutil.which("yuyutsava", path=str(where))  # .exe on Windows
        if command is None:
            raise SystemExit(f"the install on {python} left no yuyutsava command")
        return command


def fail(why: str, said: str = "") -> None:
    raise SystemExit(f"{why}\n{said}")


def first_start(computer: Computer, command: str) -> None:
    """The start that gets a Python, when much goes wrong."""
    said = computer.run(
        [command, "config", "check"], folder=0, ends=1, UV_OFFLINE="1", UV_NO_CACHE="1"
    )
    if "Check the internet connection" not in said or "Traceback" in said:
        fail("without the internet it did not say so:", said)
    if made := [p for p in computer.own.iterdir() if (p / "yuyutsava.json").exists()]:
        fail(f"it takes a half-made environment for a finished one: {made}")
    both = [
        subprocess.Popen(
            [command, "config", "check"],
            env=computer.env,
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        for folder in computer.folders
    ]
    says = [p.communicate()[0].decode("utf-8", "replace") for p in both]
    if any(p.returncode for p in both) or not all(KEPT in s for s in says):
        fail("two first starts at once did not both work:", "\n---\n".join(says))
    if sum("getting its own" in s for s in says) != 1:
        fail("two first starts at once did not make one environment:", "\n---\n".join(says))


def own_python(computer: Computer) -> None:
    """The environment it made: one, for this install, with paths Windows can hold."""
    made = [p for p in computer.own.iterdir() if p.is_dir()]
    if len(made) != 1:
        fail(f"there should be one environment: {made}")
    if json.loads((made[0] / "yuyutsava.json").read_text())["version"] not in made[0].name:
        fail(f"it does not say which version it is: {made[0]}")
    home = len(str(computer.home))
    longest = max(len(str(p)) - home for p in made[0].rglob("*")) + WINDOWS_HOME
    if longest >= WINDOWS_PATH:
        fail(f"a path in it would be {longest} long on Windows, where {WINDOWS_PATH} is too long")
    print(f"    its own Python; the longest path on Windows: {longest} of {WINDOWS_PATH}")


def check(wheel: Path, python: str, extra: str = "", tool: str = "uv") -> None:
    """Install *wheel* on *python* and start it; ends the program when it does not."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        computer = Computer(Path(folder))
        command = computer.install(wheel, python, extra, tool)
        fits = python == VOICE if extra == "voice" else python in PYTHONS or python[0] == ">"
        if not fits:
            first_start(computer, command)
        # From here on nothing may be downloaded, from whichever folder it is started.
        for place in (0, 1):
            kept = computer.run([command, "config", "check"], folder=place, UV_OFFLINE="1")
            if KEPT not in kept or "getting its own" in kept:
                fail("it did not say where chats are kept, or got itself ready again:", kept)
        said = computer.run([command, "hello"], folder=0, ends=2, UV_OFFLINE="1")
        if NO_MODEL not in said or "Traceback" in said or "Warning" in said:
            fail(f"it did not start cleanly on {python}:", said)
        if left := [p for place in computer.folders for p in place.iterdir()]:
            fail(f"it left something in the folder it was started from: {left}")
        if fits and computer.own.exists():
            fail(f"it got a Python of its own, and {python} fits")
        if not fits:
            own_python(computer)
        if tool == "uv":
            computer.run(["uv", "tool", "uninstall", "yuyutsava"])
            shutil.rmtree(computer.own, ignore_errors=True)
            if computer.own.exists() or not (computer.home / ".yuyutsava").exists():
                fail("an uninstall left the program, or took the user's own files")
    print(f"ok  Python {python}, {tool}{f', with {extra}' if extra else ''}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--python", action="append", help=f"default: {', '.join(PYTHONS)}")
    parser.add_argument("--extra", default="", help="an optional feature to install too")
    parser.add_argument("--with", dest="tool", default="uv", choices=("uv", "pip", "pipx"))
    args = parser.parse_args()
    wheel = args.wheel.resolve()  # the installs run from another folder
    for python in args.python or PYTHONS:
        try:
            check(wheel, python, args.extra, args.tool)
        except SystemExit as failed:
            if "GITHUB_ACTIONS" in os.environ:  # shown on the run's page, without its log
                print("::error::" + str(failed)[-3000:].replace("%", "%25").replace("\n", "%0A"))
            raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
