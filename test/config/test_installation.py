"""The command a message gives fits the way this copy was installed."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packaging.specifiers import SpecifierSet

from test.support.paths import REPO
from yuyutsava import installed
from yuyutsava.config import installation as subject
from yuyutsava.config.installation import Installation, Kind, installation


class HowItWasInstalled(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name)
        for patch in (
            mock.patch.object(subject, "checkout_root", return_value=None),
            mock.patch.object(sys, "prefix", str(self.prefix)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_this_checkout(self) -> None:
        mock.patch.stopall()
        self.assertTrue(Installation(Kind.CHECKOUT).is_checkout)
        self.assertIn(
            str(REPO / "scripts" / "install.py"), Installation(Kind.CHECKOUT).add_command("voice")
        )

    def test_a_uv_tool_keeps_the_features_it_already_has(self) -> None:
        (self.prefix / "uv-receipt.toml").write_text(
            '[tool]\nrequirements = [{ name = "yuyutsava", extras = ["vertex"] }]\n'
        )
        found = installation()
        self.assertEqual(found.kind, Kind.UV_TOOL)
        self.assertEqual(found.update_command(), "uv tool upgrade yuyutsava")
        self.assertEqual(
            found.add_command("voice"),
            'uv tool install --force "yuyutsava[vertex,voice]"',
        )
        self.assertEqual(found.add_command("vertex"), found.repair_command())
        self.assertEqual(
            found.add_command("bedrock"),
            'uv tool install --force "yuyutsava[vertex,bedrock]"',
        )

    def test_a_test_release_is_not_told_to_upgrade_which_would_leave_it_there(self) -> None:
        (self.prefix / "uv-receipt.toml").write_text(
            '[tool]\nrequirements = [{ name = "yuyutsava", extras = ["voice"], '
            'specifier = "==1.0.0rc1" }]\n'
        )
        self.assertEqual(
            installation().update_command(),
            'uv tool install --force "yuyutsava[voice]"',
        )

    def test_pipx(self) -> None:
        (self.prefix / "pipx_metadata.json").write_text(
            json.dumps({"main_package": {"package_or_url": "yuyutsava[bedrock]"}})
        )
        found = installation()
        self.assertEqual(found.update_command(), "pipx upgrade yuyutsava")
        self.assertEqual(found.repair_command(), 'pipx install --force "yuyutsava[bedrock]"')

    def test_anything_else_uses_the_python_that_is_running(self) -> None:
        self.assertEqual(
            installation().add_command("visuals"),
            f'"{sys.executable}" -m pip install "yuyutsava[visuals]"',
        )

    def test_pip_on_the_wrong_python_for_a_feature_is_not_suggested(self) -> None:
        with mock.patch.object(sys, "version_info", (3, 13, 0)):
            self.assertEqual(
                installation().add_command("voice"),
                'uv tool install --force "yuyutsava[voice]"',
            )

    def test_in_its_own_environment_it_names_the_install_it_was_made_for(self) -> None:
        own = self.prefix / "own"
        own.mkdir()
        (own / "yuyutsava.json").write_text(
            json.dumps({"prefix": str(self.prefix), "python": "/theirs/python"})
        )
        with mock.patch.object(sys, "prefix", str(own)):
            self.assertEqual(
                installation().update_command(),
                '"/theirs/python" -m pip install --upgrade yuyutsava',
            )
            (self.prefix / "uv-receipt.toml").write_text(
                '[tool]\nrequirements = [{ name = "yuyutsava", extras = ["voice"] }]\n'
            )
            self.assertEqual(installation().update_command(), "uv tool upgrade yuyutsava")
            self.assertEqual(installation().extras, ("voice",))

    def test_a_receipt_that_does_not_read_is_no_features_not_a_crash(self) -> None:
        for text in ("", "[tool]\n", "not toml ["):
            (self.prefix / "uv-receipt.toml").write_text(text)
            with self.subTest(text):
                self.assertEqual(
                    installation().repair_command(),
                    "uv tool install --force yuyutsava",
                )


class TheVersion(unittest.TestCase):
    def test_the_command_prints_it_without_loading_the_cli(self) -> None:
        wanted = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]
        code = (
            "import sys; sys.argv = ['yuyutsava', '--version']\n"
            "from yuyutsava.cli.entry import main\n"
            "assert main() == 0\n"
            "assert 'yuyutsava.cli.cli' not in sys.modules\n"
        )
        done = subprocess.run(
            [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True
        )
        self.assertEqual(done.stdout.strip(), f"yuyutsava {wanted}", done.stderr)


class TheMessages(unittest.TestCase):
    def test_nothing_shown_to_a_user_names_a_command_for_another_install(self) -> None:
        """They were written for a checkout, and useless to anyone who had none."""
        import ast

        wrong = ("pip install", "scripts/install.py", "uv sync", "uv run yuyutsava")
        for path in (REPO / "yuyutsava").rglob("*.py"):
            if path.name in ("installation.py",):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {
                id(node.body[0].value)
                for node in ast.walk(tree)
                if isinstance(
                    node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                )
                and node.body
                and isinstance(node.body[0], ast.Expr)
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if id(node) not in docs:
                        for text in wrong:
                            self.assertNotIn(text, node.value, f"{path}:{node.lineno}")


class ThePythonItNeeds(unittest.TestCase):
    """One range, written in ``pyproject.toml``, and nothing narrower anywhere else."""

    def setUp(self) -> None:
        project = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
        self.range = project["requires-python"]
        self.versions = [f"3.{n}" for n in range(8, 20) if f"3.{n}.5" in SpecifierSet(self.range)]

    def test_every_version_in_it_is_tested_and_installed_on_github(self) -> None:
        ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
        listed = ", ".join(f'"{version}"' for version in self.versions)
        self.assertEqual(ci.count(f"python-version: [{listed}]"), 2)
        started = (REPO / "scripts" / "check_install.py").read_text()
        self.assertIn(f"PYTHONS = ({listed})", started)
        self.assertIn(f'VOICE = "{installed.dotted(installed.PYTHON_FOR["voice"])}"', started)

    def test_the_launcher_goes_by_the_same_range(self) -> None:
        named = [installed.dotted(v) for v in (installed.OLDEST, installed.NEWEST)]
        self.assertEqual(named, [self.versions[0], self.versions[-1]])

    def test_the_install_scripts_ask_for_the_same_range(self) -> None:
        for name in ("install.sh", "install.ps1"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertIn(f'"{self.range}"', text)
            said = f"{self.versions[0]} to {self.versions[-1]}"
            self.assertIn(said, text, f"{name} says another range than it asks for")

    def test_the_readme_has_nobody_name_a_python(self) -> None:
        text = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("uv tool install yuyutsava\n", text)
        self.assertIn(f"{self.versions[0]} to {self.versions[-1]}", text)
        self.assertNotIn("--python", text.partition("## ")[2].partition("Working on")[0])

    def test_the_ones_named_in_commands_are_in_it(self) -> None:
        for version in (subject.PYTHON, *map(installed.dotted, installed.PYTHON_FOR.values())):
            self.assertIn(version, self.versions)


class APythonWithoutSqlite(unittest.TestCase):
    """SQLite is part of Python, except where a system left it out."""

    def test_it_is_said_with_the_command_that_fixes_it(self) -> None:
        with (
            mock.patch.dict(sys.modules, {"sqlite3": None}),
            mock.patch.object(subject, "installation", return_value=Installation(Kind.UV_TOOL)),
        ):
            said = subject.start_problem()
        self.assertIn("came without SQLite", said)
        self.assertIn("uv tool install --managed-python --python 3.13 --force yuyutsava", said)
        self.assertIn("keeps your chats", said)

    def test_one_that_cannot_search_text_is_one_too(self) -> None:
        old = mock.MagicMock()
        old.execute.side_effect = sqlite3.OperationalError("no such module: fts5")
        with mock.patch.object(sqlite3, "connect", return_value=old):
            self.assertIn("cannot search text", subject.sqlite_problem())

    def test_a_complete_one_starts(self) -> None:
        self.assertEqual(subject.start_problem(), "")


class SavedOutput(unittest.TestCase):
    def test_it_can_hold_any_character_on_windows_too(self) -> None:
        # Windows gives a pipe or a file this encoding, which has no "✓".
        old = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        code = (
            "import sys; from yuyutsava.cli import entry; "
            "sys.argv = ['yuyutsava', '--version']; entry.main(); print('✓ नमस्ते')"
        )
        done = subprocess.run([sys.executable, "-c", code], env=old, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("✓ नमस्ते", done.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
