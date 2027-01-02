#!/usr/bin/env python
"""Set YUYUTSAVA's version in every file that holds it.

    python scripts/set_version.py 1.1.0
    python scripts/set_version.py 1.1.0rc1
    python scripts/set_version.py --check     # do they all agree?

Python writes a test release ``1.1.0rc1`` and npm writes it ``1.1.0-rc.1``;
this writes each file its own way. The rules for choosing the number are in
CONTRIBUTING.md (Branching and pull requests).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:rc(\d+))?")
_NPM_VERSION = re.compile(r"(\d+\.\d+\.\d+)(?:-rc\.(\d+))?")


def npm_version(version: str) -> str:
    """``1.1.0rc1`` as npm writes it: ``1.1.0-rc.1``."""
    found = _VERSION.fullmatch(version)
    if found is None:
        raise ValueError(f"{version!r} is not a version: use 1.1.0, or 1.1.0rc1 for a test release")
    base = ".".join(found.group(1, 2, 3))
    return f"{base}-rc.{found.group(4)}" if found.group(4) else base


def _from_npm(version: str) -> str:
    found = _NPM_VERSION.fullmatch(version)
    if found is None:
        return version
    return f"{found.group(1)}rc{found.group(2)}" if found.group(2) else found.group(1)


def versions(repo: Path = REPO) -> dict[str, str]:
    """``{file: version}`` for every file that holds one, all written Python's way."""
    lock = tomllib.loads((repo / "uv.lock").read_text(encoding="utf-8"))
    app = json.loads((repo / "electron-app/package.json").read_text(encoding="utf-8"))
    app_lock = json.loads((repo / "electron-app/package-lock.json").read_text(encoding="utf-8"))
    project = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return {
        "pyproject.toml": project["version"],
        "uv.lock": next(p["version"] for p in lock["package"] if p["name"] == project["name"]),
        "electron-app/package.json": _from_npm(app["version"]),
        "electron-app/package-lock.json": _from_npm(app_lock["version"]),
        'electron-app/package-lock.json (packages."")': _from_npm(
            app_lock["packages"][""]["version"]
        ),
    }


def _replace(path: Path, pattern: str, version: str, *, count: int = 1) -> None:
    """Change only the version's own characters, so the rest of the file stays as it is."""
    text = path.read_text(encoding="utf-8")
    changed, found = re.subn(pattern, rf"\g<1>{version}\g<2>", text, count=count, flags=re.M)
    if found != count:
        raise SystemExit(f"{path}: expected its version in {count} place(s), found {found}")
    path.write_text(changed, encoding="utf-8")


def set_version(version: str, repo: Path = REPO) -> None:
    app_version = npm_version(version)  # refuses a malformed one before anything is written
    name = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["name"]
    _replace(repo / "pyproject.toml", r'^(version = ")[^"]*(")', version)
    _replace(repo / "uv.lock", rf'^(name = "{re.escape(name)}"\nversion = ")[^"]*(")', version)
    _replace(repo / "electron-app/package.json", r'^(  "version": ")[^"]*(")', app_version)
    # npm writes its own version twice, before any dependency's.
    _replace(
        repo / "electron-app/package-lock.json", r'^(\s+"version": ")[^"]*(")', app_version, count=2
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", nargs="?", help="for example 1.1.0, or 1.1.0rc1")
    parser.add_argument("--check", action="store_true", help="only say whether the files agree")
    args = parser.parse_args()
    if not args.check:
        if not args.version:
            parser.error("say which version, for example 1.1.0")
        try:
            set_version(args.version)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
    found = versions()
    for file, version in found.items():
        print(f"{version:<10} {file}")
    if len(set(found.values())) != 1:
        print("These should all be the same version.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
