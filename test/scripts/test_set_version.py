"""Every file that holds the version holds the same one, and one command changes them all."""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from test.support.paths import REPO

_spec = importlib.util.spec_from_file_location("set_version", REPO / "scripts" / "set_version.py")
set_version = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(set_version)

FILES = (
    "pyproject.toml",
    "uv.lock",
    "electron-app/package.json",
    "electron-app/package-lock.json",
)


class OneVersion(unittest.TestCase):
    def test_every_file_agrees(self) -> None:
        found = set_version.versions()
        self.assertEqual(len(set(found.values())), 1, found)

    def test_setting_it_changes_all_of_them_and_nothing_else(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "electron-app").mkdir()
            for name in FILES:
                shutil.copy(REPO / name, repo / name)
            set_version.set_version("7.8.9rc2", repo)
            self.assertEqual(set(set_version.versions(repo).values()), {"7.8.9rc2"})
            self.assertIn('"version": "7.8.9-rc.2"', (repo / FILES[2]).read_text())
            for name, lines in zip(FILES, (1, 1, 1, 2), strict=True):
                before = (REPO / name).read_text().splitlines()
                after = (repo / name).read_text().splitlines()
                changed = sum(a != b for a, b in zip(before, after, strict=True))
                self.assertEqual(changed, lines, name)

    def test_a_malformed_version_changes_nothing(self) -> None:
        for bad in ("1.0", "v1.0.0", "1.0.0-simple-cli"):
            with self.subTest(bad), self.assertRaises(ValueError):
                set_version.npm_version(bad)


if __name__ == "__main__":
    unittest.main()
