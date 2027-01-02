"""How this YUYUTSAVA was installed, and the commands that fit it.

The same code runs from a checkout (``scripts/install.py``), as a uv tool, under
pipx, or in an environment made with pip. Each is updated, repaired and given an
optional feature with a different command, and a command for one does nothing
useful in another. Messages that name one ask here for it.

Standard library only, and cheap: error paths and ``--version`` use it. What the
launcher has to know as well, on any Python, is in :mod:`yuyutsava.installed`.
"""

from __future__ import annotations

import sys
import tomllib
from dataclasses import dataclass
from enum import Enum
from importlib import metadata
from pathlib import Path

from yuyutsava.installed import DIST, PYTHON_FOR, asked_for, dotted, note, sqlite_problem

#: Where this package's parent is: the checkout, or an environment's site-packages.
_ROOT = Path(__file__).resolve().parents[2]

#: One that has everything, for when the user's own does not.
PYTHON = "3.13"


class Kind(Enum):
    """What put this copy here."""

    CHECKOUT = "checkout"
    UV_TOOL = "uv tool"
    PIPX = "pipx"
    PIP = "pip"


@dataclass(frozen=True)
class Installation:
    """One installed copy, and what to type to change it."""

    kind: Kind
    root: Path = _ROOT
    #: Optional features asked for at install time, which a reinstall has to
    #: name again: both uv and pipx otherwise drop them.
    extras: tuple[str, ...] = ()
    #: Installed as one exact version, the way a test release is: uv's own
    #: ``upgrade`` then stays on it.
    pinned: bool = False
    #: What ``pip`` runs on. Not always what this program runs on (`yuyutsava.launch`).
    python: str = sys.executable

    @property
    def is_checkout(self) -> bool:
        return self.kind is Kind.CHECKOUT

    @property
    def run_command(self) -> str:
        """What starts this copy."""
        return f"uv run {DIST}" if self.is_checkout else DIST

    def update_command(self) -> str:
        """Bring this copy up to date."""
        if self.is_checkout:
            return self._install_script()
        if self.pinned:
            return self._install(*self.extras)
        if self.kind is Kind.UV_TOOL:
            return f"uv tool upgrade {DIST}"
        if self.kind is Kind.PIPX:
            return f"pipx upgrade {DIST}"
        return f"{self._pip()} install --upgrade {DIST}"

    def add_command(self, extra: str) -> str:
        """Add the optional feature *extra*, keeping the ones already there."""
        return self._install(*self.extras, extra)

    def repair_command(self) -> str:
        """Install this copy again, as it was."""
        return self._install(*self.extras)

    def _install(self, *extras: str) -> str:
        if self.is_checkout:
            return self._install_script()  # installs every feature
        wanted = ",".join(dict.fromkeys(extras))
        target = f'"{DIST}[{wanted}]"' if wanted else DIST
        if self.kind is Kind.UV_TOOL:
            return f"uv tool install --force {target}"
        if self.kind is Kind.PIPX:
            return f"pipx install --force {target}"
        if wanted and not self._pip_can_add(extras):
            return f"uv tool install --force {target}"
        return f"{self._pip()} install {target}"

    def _pip_can_add(self, extras: tuple[str, ...]) -> bool:
        """Whether it lands where this program runs: pip keeps no record to go by."""
        running = sys.version_info[:2]
        return self.python == sys.executable and all(
            PYTHON_FOR.get(extra, running) == running for extra in extras
        )

    def _install_script(self) -> str:
        return f'python "{self.root / "scripts" / "install.py"}"'

    def _pip(self) -> str:
        return f'"{self.python}" -m pip'


def checkout_root() -> Path | None:
    """The checkout this code runs from, or ``None`` for an installed copy."""
    return _ROOT if (_ROOT / "pyproject.toml").is_file() else None


def installation() -> Installation:
    """How the running copy was installed."""
    if checkout_root() is not None:
        return Installation(Kind.CHECKOUT)
    # In an environment the launcher made, the install is the one it was made for.
    ours = note(Path(sys.prefix))
    prefix = Path(ours.get("prefix", sys.prefix))
    asked = asked_for(prefix)
    if (prefix / "uv-receipt.toml").is_file():
        return Installation(Kind.UV_TOOL, extras=asked.extras, pinned=asked.pinned)
    if (prefix / "pipx_metadata.json").is_file():
        return Installation(Kind.PIPX, extras=asked.extras)
    return Installation(Kind.PIP, python=ours.get("python", sys.executable))


def product_version() -> str:
    """The running version.

    From ``pyproject.toml`` in a checkout: an editable install's own metadata
    stays at whatever the file said on the day it was installed.
    """
    root = checkout_root()
    if root is not None:
        try:
            text = (root / "pyproject.toml").read_text(encoding="utf-8")
            return str(tomllib.loads(text)["project"]["version"])
        except (OSError, ValueError, KeyError):
            pass
    try:
        return metadata.version(DIST)
    except metadata.PackageNotFoundError:
        return "unknown"


def start_problem() -> str:
    """Why this copy cannot start at all and the command that fixes it, or ``""``."""
    problem = sqlite_problem()
    if not problem:
        return ""
    return (
        f"YUYUTSAVA can't start: {problem}. This installs it with a complete Python, and "
        f"keeps your chats and settings:\n\n  {complete_python_command()}"
    )


def complete_python_command() -> str:
    """Install YUYUTSAVA again on a Python that uv brings, which has everything."""
    extras = ",".join(installation().extras)
    target = f'"{DIST}[{extras}]"' if extras else DIST
    named = [dotted(PYTHON_FOR[e]) for e in installation().extras if e in PYTHON_FOR]
    python = named[0] if named else PYTHON
    return f"uv tool install --managed-python --python {python} --force {target}"


__all__ = [
    "DIST",
    "PYTHON",
    "Installation",
    "Kind",
    "checkout_root",
    "complete_python_command",
    "installation",
    "product_version",
    "sqlite_problem",
    "start_problem",
]
