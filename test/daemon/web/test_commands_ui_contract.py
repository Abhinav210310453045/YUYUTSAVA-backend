"""The chat box's commands and the terminal's stay one list.

A person moves between the two, so a command must mean the same in both, and a new
terminal command must be a decision about the app and not an oversight. Every app
command is a terminal command or is named here as the app's own, and every terminal
command is in the app or is named here as the terminal's own.

The JS is read as text: the names are plain literals by design.

Run:  .venv/bin/python -m pytest test/daemon/web/test_commands_ui_contract.py
"""

from __future__ import annotations

import re
from pathlib import Path

from yuyutsava.cli.commands.chat_repl import SLASH_COMMANDS

JS = Path(__file__).resolve().parents[3] / "electron-app/src/renderer/conversations/commands.js"

#: Views the app has and a terminal does not.
APP_ONLY = {"/tasks", "/todos", "/artifacts", "/inbox", "/history", "/settings"}

#: What only means something in a terminal, or has a control of its own in the app.
TERMINAL_ONLY = {
    "/quit",  # a window has its own way to close
    "/clear",  # the screen, not the conversation
    "/session",  # an id to resume from a shell
    "/detach",  # a file in the app has an x
    "/ring",  # numbered tool output: the app has tool blocks
    "/last",
    "/expand",
    "/asks",  # the app has the Inbox and the popup
    "/approve",
    "/reject",
    "/reply",
    "/subagents",  # Settings
}


def app_commands(source: str) -> set[str]:
    """The ``name`` of every entry in ``COMMANDS``."""
    return set(re.findall(r"name: '(/[\w-]+)'", source))


def terminal_commands() -> set[str]:
    return {command.name for command in SLASH_COMMANDS}


def test_every_app_command_is_a_terminal_command_or_named_as_the_apps_own() -> None:
    strays = app_commands(JS.read_text()) - terminal_commands() - APP_ONLY
    assert not strays, f"not in the terminal and not named as the app's own: {sorted(strays)}"


def test_every_terminal_command_is_in_the_app_or_named_as_the_terminals_own() -> None:
    strays = terminal_commands() - app_commands(JS.read_text()) - TERMINAL_ONLY
    assert not strays, f"not in the app and not named as the terminal's own: {sorted(strays)}"


def test_the_two_lists_of_exceptions_are_still_exceptions() -> None:
    assert not APP_ONLY & terminal_commands()
    assert not TERMINAL_ONLY & app_commands(JS.read_text())


def test_the_check_reads_the_file() -> None:
    assert "/think" in app_commands(JS.read_text())
    assert app_commands("") == set()
