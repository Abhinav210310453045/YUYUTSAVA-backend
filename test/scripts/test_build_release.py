"""What goes on PyPI is what was tested, whole, and holds nothing private."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import tomllib
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

import yaml
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from test.support.paths import REPO

_spec = importlib.util.spec_from_file_location(
    "build_release", REPO / "scripts" / "build_release.py"
)
subject = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(subject)


class TheSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.tree = Path(cls._tmp.name)
        before = (REPO / "pyproject.toml").read_bytes()
        subject.prepare(cls.tree, "9.9.9")
        assert (REPO / "pyproject.toml").read_bytes() == before, "the checkout was changed"
        cls.project = tomllib.loads((cls.tree / "pyproject.toml").read_text())["project"]

    def test_every_library_is_one_exact_version_features_included(self) -> None:
        features = self.project["optional-dependencies"]
        for line in [*self.project["dependencies"], *sum(features.values(), [])]:
            with self.subTest(line):
                self.assertRegex(str(Requirement(line).specifier), r"^==[^,*]+$")

    def test_every_feature_a_message_can_name_is_there_and_ours_are_not(self) -> None:
        features = set(self.project["optional-dependencies"])
        named = set()
        for path in (REPO / "yuyutsava").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            named |= set(re.findall(r"add_command\([\"'](\w+)[\"']\)|_EXTRA = \"(\w+)\"", text))
        wanted = {a or b for a, b in named}
        self.assertGreaterEqual(wanted, {"voice", "visuals", "vertex", "hotkeys"})
        self.assertEqual(wanted - features, set())
        self.assertFalse(features & subject.NOT_PUBLISHED)

    def test_a_python_without_builds_gets_uv_and_nothing_else(self) -> None:
        self.assertIn("3.9.6", SpecifierSet(self.project["requires-python"]))
        voice = self.project["optional-dependencies"]["voice"]
        for version, base, with_voice in (
            ("3.9", {"uv"}, {"uv"}),
            ("3.15", {"uv"}, {"uv"}),
            ("3.13", None, {"uv"}),
            ("3.11", None, None),
        ):
            for lines, wanted in (
                (self.project["dependencies"], base),
                (voice, with_voice),
            ):
                on = {"python_version": version, "python_full_version": f"{version}.0"}
                needs = [Requirement(line) for line in lines]
                names = {n.name for n in needs if n.marker is None or n.marker.evaluate(on)}
                with self.subTest(version, wanted=wanted):
                    if wanted is None:
                        self.assertNotIn("uv", names)
                        self.assertGreater(len(names), 10)
                    else:
                        self.assertEqual(names, wanted)

    def test_linux_needs_no_compiler(self) -> None:
        linux = {"sys_platform": "linux", "platform_machine": "x86_64", "python_version": "3.12"}
        names = {
            r.name
            for r in map(Requirement, self.project["dependencies"])
            if r.marker is None or r.marker.evaluate(linux)
        }
        self.assertFalse(names & {"evdev", "pynput"})

    def test_the_docker_files_find_what_they_mount(self) -> None:
        docker = self.tree / "yuyutsava" / "_docker"
        for name in ("docker-compose.yml", "docker-compose.kroki.yml"):
            services = yaml.safe_load((docker / name).read_text())["services"]
            for service in services.values():
                for mount in service.get("volumes", []):
                    source = mount.split(":")[0]
                    if source.startswith("."):
                        with self.subTest(source):
                            self.assertTrue((docker / source).exists())

    def test_they_are_found_when_windows_writes_the_paths(self) -> None:
        files = [PureWindowsPath(f) for f in subject._tracked(subject.DOCKER_FILES)]
        self.assertEqual(subject._missing(files), [])
        without = [f for f in files if "pg-init" not in f.parts]
        self.assertEqual(subject._missing(without), ["scripts/pg-init"])

    def test_the_readme_has_no_link_pypi_cannot_open(self) -> None:
        readme = (self.tree / "README.md").read_text()
        self.assertEqual(re.findall(r"\]\((?![a-z]+:|#)([^)]+)\)", readme), [])
        self.assertIn("/raw/v9.9.9/docs/assets/app-home.png", readme)

    def test_nothing_private_or_generated_is_copied(self) -> None:
        names = {p.name for p in self.tree.rglob("*")}
        self.assertFalse(names & {".env", "secrets.toml", "__pycache__", "mcp_config.json"})


class WhatStopsARelease(unittest.TestCase):
    def test_a_tag_that_is_not_the_version(self) -> None:
        with self.assertRaisesRegex(subject.ReleaseError, "the tag is v0.0.1"):
            subject.released_version("v0.0.1")

    def test_files_that_disagree_on_the_version(self) -> None:
        with mock.patch.object(subject, "versions", return_value={"a": "1.0.0", "b": "1.0.1"}):
            with self.assertRaisesRegex(subject.ReleaseError, "differ"):
                subject.released_version()

    def test_a_version_the_changelog_does_not_mention(self) -> None:
        with self.assertRaisesRegex(subject.ReleaseError, "no section for 77.0.0"):
            subject.notes("77.0.0")

    def test_a_test_release_uses_the_final_ones_notes(self) -> None:
        self.assertEqual(subject.notes("1.0.0rc1"), subject.notes("1.0.0"))
        self.assertNotIn("## [", subject.notes("1.0.0"))


if __name__ == "__main__":
    unittest.main()
