#!/usr/bin/env python
"""Build the wheel that goes on PyPI.

    python scripts/build_release.py                      # into dist/
    python scripts/build_release.py --tag v1.1.0         # and the tag must match
    python scripts/build_release.py --compare <python>   # is that install what was tested?

A plain ``uv build`` makes a wheel nobody should install: ``pyproject.toml`` holds
version *ranges*, so each user would get whatever is newest that day, which no test
ever ran (R-BUG-28 was one of those). This builds from a temporary copy in which

* every library is the exact version in ``uv.lock``, the optional features included;
* the libraries are only for the Pythons they are ready for; any other Python installs
  ``uv`` instead, with which ``yuyutsava/launch.py`` gets one that fits;
* the Docker files ``yuyutsava setup --section storage`` starts are inside the
  package, because an installed copy has no checkout to find them in;
* the README's links are whole addresses, because PyPI has no repository to resolve
  them against.

The checkout itself is never changed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Iterable
from pathlib import Path, PurePath

import tomlkit
from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

REPO = Path(__file__).resolve().parent.parent

if __package__ in (None, ""):
    sys.path.insert(0, str(REPO))

from scripts.set_version import versions  # noqa: E402 — found by the line above
from yuyutsava import installed  # noqa: E402 — the same

#: What the wheel is built from; ``_docker`` keeps the layout the compose files expect.
SOURCES = ("yuyutsava", "pyproject.toml", "README.md", "LICENSE", "NOTICE")
DOCKER_FILES = (
    "docker-compose.yml",
    "docker-compose.kroki.yml",
    "scripts/pg-init",
    "clickhouse-config",
)

#: Extras for working on YUYUTSAVA, which a user has no use for.
NOT_PUBLISHED = frozenset({"dev", "streamlit", "launcher"})

#: The oldest Python the package installs on. ``yuyutsava/launch.py`` has to run there.
INSTALLS_ON = ">=3.9"
_FITS = (
    f"python_version >= '{installed.dotted(installed.OLDEST)}' and "
    f"python_version <= '{installed.dotted(installed.NEWEST)}'"
)
_FITS_NOT = (
    f"python_version < '{installed.dotted(installed.OLDEST)}' or "
    f"python_version > '{installed.dotted(installed.NEWEST)}'"
)


class ReleaseError(RuntimeError):
    """Something that would make a bad release."""


def _uv(*args: str) -> str:
    done = subprocess.run(["uv", *args], cwd=REPO, capture_output=True, text=True)
    if done.returncode:
        raise ReleaseError(f"uv {' '.join(args)} failed:\n{done.stderr.strip()}")
    return done.stdout


def locked(extra: str = "") -> list[str]:
    """The exact versions ``uv.lock`` installs, for the base or with one extra."""
    options = ["--extra", extra] if extra else []
    text = _uv(
        "export",
        "--frozen",
        "--no-emit-project",
        "--no-hashes",
        "--no-annotate",
        "--no-header",
        *options,
    )
    return [line.strip() for line in text.splitlines() if line.strip()]


def only(lines: Iterable[str], marker: str) -> list[str]:
    """*lines* of requirements, wanted only where *marker* holds as well."""
    found = [Requirement(line) for line in lines]
    for need in found:
        need.marker = Marker(f"({need.marker}) and ({marker})" if need.marker else marker)
    return [str(need) for need in found]


def pin(pyproject: str) -> str:
    """*pyproject* with every range replaced by what the lock installs, where it fits."""
    document = tomlkit.parse(pyproject)
    project = document["project"]
    base = locked()
    uv = [line for line in locked("launcher") if line not in set(base)]
    project["requires-python"] = INSTALLS_ON
    listed = only(base, _FITS) + only(uv, _FITS_NOT)
    project["dependencies"] = tomlkit.item(listed).multiline(True)
    features = project["optional-dependencies"]
    for extra in list(features):
        if extra in NOT_PUBLISHED:
            del features[extra]
        else:
            more = [line for line in locked(extra) if line not in set(base)]
            python = installed.PYTHON_FOR.get(extra)
            if python is None:
                listed = only(more, _FITS)
            else:
                here = f"python_version == '{installed.dotted(python)}'"
                listed = only(more, here) + only(uv, here.replace("==", "!="))
            features[extra] = tomlkit.item(listed).multiline(True)
    return tomlkit.dumps(document)


def absolute_links(readme: str, version: str, repository: str) -> str:
    """*readme* with each link into the repository written out in full, at this version."""

    def whole(found: re.Match[str]) -> str:
        bang, text, target = found.groups()
        if re.match(r"[a-z]+:|#", target):
            return found.group(0)
        where = "raw" if bang else ("tree" if target.endswith("/") else "blob")
        return f"{bang}[{text}]({repository}/{where}/v{version}/{target})"

    return re.sub(r"(!?)\[([^\]]*)\]\(([^)\s]+)\)", whole, readme)


def _tracked(paths: Iterable[str]) -> list[Path]:
    """The files git knows under *paths*, so nothing private or generated is shipped."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *paths],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [Path(name) for name in listed.split("\0") if name and (REPO / name).is_file()]


def _missing(files: Iterable[PurePath]) -> list[str]:
    """Which of ``DOCKER_FILES`` *files* has nothing of, however the system writes a path."""
    have = [f.as_posix() for f in files]
    return [p for p in DOCKER_FILES if not any(f == p or f.startswith(f"{p}/") for f in have)]


def prepare(target: Path, version: str) -> None:
    """Write the release's source tree into *target*."""

    def copy(files: Iterable[Path], into: Path) -> None:
        for name in files:
            (into / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, into / name)

    copy(_tracked(SOURCES), target)
    docker = _tracked(DOCKER_FILES)
    if missing := _missing(docker):
        raise ReleaseError(f"not found: {', '.join(missing)}")
    copy(docker, target / "yuyutsava" / "_docker")

    project = target / "pyproject.toml"
    text = project.read_text(encoding="utf-8")
    repository = tomllib.loads(text)["project"]["urls"]["Repository"]
    project.write_text(pin(text), encoding="utf-8")
    readme = target / "README.md"
    readme.write_text(
        absolute_links(readme.read_text(encoding="utf-8"), version, repository), encoding="utf-8"
    )


def released_version(tag: str = "") -> str:
    """The version to build, once everything that names one agrees."""
    found = versions()
    if len(set(found.values())) != 1:
        raise ReleaseError(f"the versions differ: {found}. Run scripts/set_version.py")
    version = next(iter(found.values()))
    if tag and tag != f"v{version}":
        raise ReleaseError(f"the tag is {tag} but the version is {version}")
    notes(version)
    return version


def notes(version: str) -> str:
    """What CHANGELOG.md says about *version*; a test release uses the final one's."""
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    final = version.partition("rc")[0]
    found = re.search(
        rf"^## \[{re.escape(final)}\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)", text, re.M | re.S
    )
    if found is None:
        raise ReleaseError(f"CHANGELOG.md has no section for {final}")
    return found.group(1).strip() + "\n"


def build(out: Path, tag: str = "") -> Path:
    """The wheel, in *out*."""
    version = released_version(tag)
    with tempfile.TemporaryDirectory(prefix="yuyutsava-release-") as folder:
        source = Path(folder)
        prepare(source, version)
        _uv("build", "--wheel", "--out-dir", str(out.resolve()), str(source))
    wheel = out / f"yuyutsava-{version}-py3-none-any.whl"
    _check(wheel)
    return wheel


def _check(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        meta = next(n for n in names if n.endswith(".dist-info/METADATA"))
        text = archive.read(meta).decode("utf-8")
    loose = [
        line
        for line in re.findall(r"^Requires-Dist: (.+)$", text, re.M)
        if not str(Requirement(line).specifier).startswith("==")
    ]
    if loose:
        raise ReleaseError(f"not pinned: {', '.join(loose)}")
    for wanted in ("licenses/LICENSE", "licenses/NOTICE", "_docker/docker-compose.yml"):
        if not any(n.endswith(wanted) for n in names):
            raise ReleaseError(f"the wheel has no {wanted}")
    if stray := [n for n in names if re.search(r"(^|/)\.env|secrets\.toml|\.pem$", n)]:
        raise ReleaseError(f"the wheel holds private files: {', '.join(stray)}")


def compare(python: str) -> list[str]:
    """How the libraries installed beside *python* differ from ``uv.lock``."""
    lock = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))
    tested: dict[str, set[str]] = {}
    for package in lock["package"]:
        tested.setdefault(package["name"], set()).add(package.get("version", ""))
    found = json.loads(_uv("pip", "list", "--python", python, "--format", "json"))
    return [
        f"{item['name']} {item['version']} (tested: {', '.join(tested.get(name) or ['none'])})"
        for item in found
        if (name := canonicalize_name(item["name"])) != "yuyutsava"
        and item["version"] not in tested.get(name, set())
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "dist", help="where the wheel goes")
    parser.add_argument("--tag", default="", help="the git tag being released; it must match")
    parser.add_argument("--notes", action="store_true", help="print this version's changelog")
    parser.add_argument("--compare", metavar="PYTHON", help="check an install against uv.lock")
    args = parser.parse_args(argv)
    try:
        if args.compare:
            differences = compare(args.compare)
            print("\n".join(differences) or "every library is the version that was tested")
            return 1 if differences else 0
        if args.notes:
            print(notes(released_version(args.tag)), end="")
            return 0
        wheel = build(args.out, args.tag)
    except ReleaseError as exc:
        print(f"build_release: {exc}", file=sys.stderr)
        return 1
    print(f"built {wheel} ({wheel.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
