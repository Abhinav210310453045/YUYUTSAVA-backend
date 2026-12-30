"""How this YUYUTSAVA was installed, and the commands that fit it.

The same code runs from a checkout (``scripts/install.py``), as a uv tool, under
pipx, or in an environment made with pip. Each is updated, repaired and given an
optional feature with a different command, and a command for one does nothing
useful in another. Messages that name one ask here for it.

Standard library only, and cheap: error paths and ``--version`` use it.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from dataclasses import dataclass
from enum import Enum
from importlib import metadata
from pathlib import Path
from typing import Any

#: The name on PyPI. The only place it is written; everything else reads it here.
DIST = "yuyutsava"

#: Where this package's parent is: the checkout, or an environment's site-packages.
_ROOT = Path(__file__).resolve().parents[2]


#: The Python an install asks uv for. It must be named: uv takes the newest one on
#: the machine and ignores the upper limit in ``requires-python``.
PYTHON = "3.12"
#: The first Python this version was not tested on; the limit in ``pyproject.toml``.
TOO_NEW = (3, 13)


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
            return f"uv tool install --python {PYTHON} --force {target}"
        if self.kind is Kind.PIPX:
            return f"pipx install --force {target}"
        return f"{self._pip()} install {target}"

    def _install_script(self) -> str:
        return f'python "{self.root / "scripts" / "install.py"}"'

    @staticmethod
    def _pip() -> str:
        return f'"{sys.executable}" -m pip'


def checkout_root() -> Path | None:
    """The checkout this code runs from, or ``None`` for an installed copy."""
    return _ROOT if (_ROOT / "pyproject.toml").is_file() else None


def installation() -> Installation:
    """How the running copy was installed."""
    if checkout_root() is not None:
        return Installation(Kind.CHECKOUT)
    prefix = Path(sys.prefix)
    if (prefix / "uv-receipt.toml").is_file():
        asked = _uv_requirement(prefix / "uv-receipt.toml")
        return Installation(
            Kind.UV_TOOL,
            extras=tuple(asked.get("extras", ())),
            pinned=str(asked.get("specifier", "")).startswith("=="),
        )
    if (prefix / "pipx_metadata.json").is_file():
        return Installation(Kind.PIPX, extras=_pipx_extras(prefix / "pipx_metadata.json"))
    return Installation(Kind.PIP)


def _uv_requirement(receipt: Path) -> dict[str, Any]:
    """What uv was asked to install, as its receipt records it."""
    try:
        wanted = tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"]["requirements"]
        return next(r for r in wanted if r["name"] == DIST)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return {}


def _pipx_extras(receipt: Path) -> tuple[str, ...]:
    try:
        spec = json.loads(receipt.read_text(encoding="utf-8"))["main_package"]["package_or_url"]
        found = re.search(r"\[([^\]]+)\]", spec)
    except (OSError, ValueError, KeyError, TypeError):
        return ()
    return tuple(e.strip() for e in found.group(1).split(",")) if found else ()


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


def python_problem(running: tuple[int, int] = sys.version_info[:2]) -> str:
    """What to do when this copy runs on a Python it was not tested on, or ``""``."""
    if running < TOO_NEW:
        return ""
    return (
        f"YUYUTSAVA doesn't work with Python {running[0]}.{running[1]} yet. "
        f"This installs it with {PYTHON}, and keeps your chats and settings:\n\n"
        f"  {installation().repair_command()}"
    )


__all__ = [
    "DIST",
    "PYTHON",
    "TOO_NEW",
    "Installation",
    "Kind",
    "checkout_root",
    "installation",
    "product_version",
    "python_problem",
]
