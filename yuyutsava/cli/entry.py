"""The ``yuyutsava`` command: something on screen first, then the rest.

Loading the CLI (LangChain, deepagents, the provider SDKs) takes over a second
before it can print anything. This module is all the command imports first: it
starts the start-up line (:mod:`yuyutsava.cli.startup_status`) for a run that
opens a chat, then loads :mod:`yuyutsava.cli.cli` and hands over. Other
commands (``models``, ``daemon``, ``--help``) start with no line, and
``--version`` is answered here without loading anything else.
"""

from __future__ import annotations

import importlib
import io
import sys
import warnings

from yuyutsava.cli.startup_status import status
from yuyutsava.config.installation import product_version, start_problem
from yuyutsava.platform.terminal import prepare


def main() -> int:
    """Console-script entry point (``pyproject.toml`` → ``yuyutsava``)."""
    _write_utf8()
    redraws = prepare()
    # LangChain says this on Python 3.14 at every start. It is about its own older
    # models, which nothing here uses.
    warnings.filterwarnings("ignore", message="Core Pydantic V1 functionality")
    if sys.argv[1:2] in (["--version"], ["-V"]):
        print(f"yuyutsava {product_version()}")
        return 0
    if problem := start_problem():
        print(problem, file=sys.stderr)
        return 1
    if opens_a_chat(sys.argv[1:]):
        status.start("Starting YUYUTSAVA…", redraws=redraws)
    try:
        # Before the CLI: its colours are chosen as it is imported, and the
        # setting for them may be in a file.
        importlib.import_module("yuyutsava.config.settings_file").load_settings()
        cli = importlib.import_module("yuyutsava.cli.cli")
        return cli.main()
    finally:
        status.done()


def _write_utf8() -> None:
    """Let output saved to a file or piped hold any character.

    Windows gives those the machine's old code page, where printing a ``✓`` or an
    answer in Hindi raises instead. A console is UTF-8 already.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and stream.encoding.lower() != "utf-8":
            stream.reconfigure(encoding="utf-8")


#: Flags that print something and leave, with no chat to start.
_NO_CHAT = frozenset(
    {"-h", "--help", "--list-sessions", "--delete-session", "--print-tools", "--list-scenarios"}
)


def opens_a_chat(argv: list[str]) -> bool:
    """Whether *argv* opens the chat: ``yuyutsava`` alone, or ``yuyutsava chat …``."""
    if not argv:
        return True
    return argv[0] == "chat" and not _NO_CHAT & set(argv)


__all__ = ["main", "opens_a_chat"]
