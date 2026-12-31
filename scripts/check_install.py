#!/usr/bin/env python
"""Install a built wheel the way a user does, on several Pythons, and start it.

    python scripts/check_install.py dist/yuyutsava-1.1.0-py3-none-any.whl
    python scripts/check_install.py <wheel> --python 3.13 --extra voice

``--version`` proves little: 1.0.0rc5 printed it on Python 3.13 and then refused to
start. So each install also keeps something on disk (``config check``) and gets as far
as wanting a model, which loads the whole program. Nothing is called and nothing of the
user's is touched: the tools, the command and the state folder are temporary.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PYTHONS = ("3.11", "3.12", "3.13", "3.14")
NO_MODEL = "No AI model is set up yet"


def _run(command: list[str], env: dict[str, str], *, ends: int = 0) -> str:
    done = subprocess.run(
        command, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    said = done.stdout + done.stderr
    if done.returncode != ends:
        raise SystemExit(f"{' '.join(command)}\nended with {done.returncode}, not {ends}:\n{said}")
    return said


def check(wheel: Path, python: str, extra: str) -> None:
    """Install *wheel* on *python* and start it; ends the program when it does not."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
        env |= {
            "UV_TOOL_DIR": f"{folder}/tools",
            "UV_TOOL_BIN_DIR": f"{folder}/bin",
            "YUYUTSAVA_HOME": f"{folder}/home",
            "PYTHON_DOTENV_DISABLED": "1",
        }
        env.pop("LLM_PROVIDER", None)
        target = f"yuyutsava[{extra}] @ {wheel.resolve().as_uri()}" if extra else str(wheel)
        _run(["uv", "tool", "install", "--python", python, target], env)
        command = shutil.which("yuyutsava", path=f"{folder}/bin")  # .exe on Windows
        if command is None:
            raise SystemExit(f"the install on {python} left no yuyutsava command")
        kept = _run([command, "config", "check"], env)
        if "kept on this computer" not in kept:
            raise SystemExit(f"it did not say where chats are kept:\n{kept}")
        said = _run([command, "hello"], env, ends=2)
        if NO_MODEL not in said or "Traceback" in said or "Warning" in said:
            raise SystemExit(f"it did not start cleanly on {python}:\n{said}")
    print(f"ok  Python {python}{f' with {extra}' if extra else ''}")


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--python", action="append", help=f"default: {', '.join(PYTHONS)}")
    parser.add_argument("--extra", default="", help="an optional feature to install too")
    args = parser.parse_args()
    for python in args.python or PYTHONS:
        check(args.wheel, python, args.extra)
    return 0


if __name__ == "__main__":
    sys.exit(main())
