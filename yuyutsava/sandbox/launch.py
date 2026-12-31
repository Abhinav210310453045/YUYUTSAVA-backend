"""One allowed command, ready to start: what to run, where, and what lasts as long as it.

A sandbox prepares a :class:`Launch` in a ``with`` block. Whoever started the command
stays in the block until it has ended, whether that is seconds later (``tr_execute``) or
when the chat closes (a server in the background): the gate to the websites it may reach
is open for that long, and what it left behind is looked at when the block ends.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


def _nothing_to_say(_out: str, _err: str, _code: int) -> str:
    return ""


@dataclass
class Launch:
    """See the module."""

    argv: list[str]
    env: dict[str, str]
    cwd: str
    #: Stay open in the command (POSIX).
    pass_fds: tuple[int, ...] = ()
    #: Whether what it left running is stopped when it ends.
    stop_leftovers: bool = True
    #: Set by whoever ran it once it has ended by itself. Otherwise the sandbox stops
    #: what the command's own process cannot.
    finished: bool = False
    #: What the clean-up has to tell the agent, there once the block has ended.
    notes: list[str] = field(default_factory=list)
    #: From its output, its errors and its exit code: what to ask for, when the sandbox
    #: is likely why it failed.
    explain: Callable[[str, str, int], str] = _nothing_to_say
    #: Moves files out of the project that other programs would run, and says which. It
    #: is done when the block ends; a command that stays has it done now and then too,
    #: or such a file could sit there for hours. Reads the disk.
    look_after: Callable[[], list[str]] = list


__all__ = ["Launch"]
