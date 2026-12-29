"""``tr_glob``: what a pattern matches, what a search never wanders into, and order."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from yuyutsava.agents.task_runner.executor import execute_glob
from yuyutsava.agents.task_runner.file_tree import matching

_FILES = (
    "readme.md",
    "src/app.py",
    "src/web/app.py",
    "src/web/page.html",
    "node_modules/pkg/index.js",
    "node_modules/pkg/setup.py",
    "src/web/node_modules/deep/x.py",
    ".venv/lib/site.py",
    "dist/bundle.js",
    ".github/ci.yml",
    ".yuyutsava/dump.py",
)


class _Tree(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for age, name in enumerate(_FILES):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
            os.utime(path, (1_000_000 - age, 1_000_000 - age))

    def found(self, pattern: str, root: str = ".") -> list[str]:
        base = self.root / root
        return sorted(p.relative_to(base).as_posix() for p in matching(base, pattern))


class WhatAPatternMatches(_Tree):
    def test_a_star_stays_in_its_folder(self) -> None:
        self.assertEqual(self.found("*.md"), ["readme.md"])
        self.assertEqual(self.found("*.py"), [])
        self.assertEqual(self.found("src/*/app.py"), ["src/web/app.py"])

    def test_two_stars_cross_folders(self) -> None:
        self.assertEqual(self.found("**/*.py"), ["src/app.py", "src/web/app.py"])
        self.assertEqual(self.found("web/**/*.html"), ["src/web/page.html"])

    def test_ending_in_two_stars_means_everything_below(self) -> None:
        self.assertIn("src/web/page.html", self.found("src/**"))
        self.assertEqual(self.found("**"), self.found("**/*"))

    def test_nothing_is_listed_twice(self) -> None:
        found = self.found("**/src/**/*.py")
        self.assertEqual(found, sorted(set(found)))

    def test_hidden_files_count(self) -> None:
        self.assertEqual(self.found("**/*.yml"), [".github/ci.yml"])

    def test_a_link_to_a_parent_does_not_loop(self) -> None:
        try:
            (self.root / "src/up").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("this system does not let us make links")
        self.assertEqual(self.found("**/*.py"), ["src/app.py", "src/web/app.py"])


class WhatItNeverWandersInto(_Tree):
    def test_packages_and_build_output_are_found_by_name(self) -> None:
        self.assertEqual(self.found("**/*.js"), [])
        self.assertEqual(self.found("dist/*.js"), ["dist/bundle.js"])
        self.assertEqual(self.found("node_modules/**/*.js"), ["node_modules/pkg/index.js"])

    def test_or_by_searching_from_inside(self) -> None:
        self.assertEqual(self.found("**/*.js", root="node_modules"), ["pkg/index.js"])

    def test_the_folder_itself_is_still_listed(self) -> None:
        self.assertIn("node_modules", self.found("*"))
        self.assertNotIn(".yuyutsava", self.found("*"))


class ItStaysInTheFolderItWasAllowed(_Tree):
    async def test_a_pattern_cannot_climb_out(self) -> None:
        """Only the folder is checked against the user's permissions."""
        for pattern in ("../*", "web/../../*", str(self.root / "*")):
            with self.subTest(pattern=pattern), self.assertRaisesRegex(ValueError, "leaves"):
                await execute_glob(self.root / "src", pattern)

    async def test_a_malformed_pattern_says_what_to_write(self) -> None:
        for pattern, hint in (("", "use '\\*'"), ("**.py", "'\\*\\*/\\*.py'")):
            with self.subTest(pattern=pattern), self.assertRaisesRegex(ValueError, hint):
                await execute_glob(self.root, pattern)


class TheOrder(_Tree):
    async def test_newest_first_so_the_cap_cuts_the_oldest(self) -> None:
        os.utime(self.root / "src/web/page.html", (2_000_000, 2_000_000))
        result = await execute_glob(self.root, "**/*", 2)
        self.assertEqual([e["name"] for e in result["entries"]], ["page.html", "readme.md"])
        self.assertTrue(result["has_more"])
        self.assertEqual(result["total"], len(self.found("**/*")))

    async def test_folders_come_after_files(self) -> None:
        kinds = [e["type"] for e in (await execute_glob(self.root, "**/*"))["entries"]]
        self.assertEqual(kinds, sorted(kinds, key=lambda kind: kind == "dir"))


if __name__ == "__main__":
    unittest.main()
