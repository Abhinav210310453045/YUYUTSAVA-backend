"""The command a message gives fits the way this copy was installed."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from packaging.specifiers import SpecifierSet

from test.support.paths import REPO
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
            'uv tool install --python 3.12 --force "yuyutsava[vertex,voice]"',
        )
        self.assertEqual(found.add_command("vertex"), found.repair_command())

    def test_a_test_release_is_not_told_to_upgrade_which_would_leave_it_there(self) -> None:
        (self.prefix / "uv-receipt.toml").write_text(
            '[tool]\nrequirements = [{ name = "yuyutsava", extras = ["voice"], '
            'specifier = "==1.0.0rc1" }]\n'
        )
        self.assertEqual(
            installation().update_command(),
            'uv tool install --python 3.12 --force "yuyutsava[voice]"',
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
            installation().add_command("voice"),
            f'"{sys.executable}" -m pip install "yuyutsava[voice]"',
        )

    def test_a_receipt_that_does_not_read_is_no_features_not_a_crash(self) -> None:
        for text in ("", "[tool]\n", "not toml ["):
            (self.prefix / "uv-receipt.toml").write_text(text)
            with self.subTest(text):
                self.assertEqual(
                    installation().repair_command(),
                    "uv tool install --python 3.12 --force yuyutsava",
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
            if path.name == "installation.py":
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
    def test_every_install_command_names_one_that_is_tested(self) -> None:
        # uv ignores the upper limit: on a Mac with 3.15 the install failed, and on
        # 3.14 it went through on a Python no test had run.
        project = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
        limit = SpecifierSet(project["requires-python"])
        self.assertIn(subject.PYTHON, limit)
        self.assertNotIn(".".join(map(str, subject.TOO_NEW)), limit)
        ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
        self.assertIn(f'"{subject.PYTHON}"', ci)
        for name in ("install.sh", "install.ps1", "README.md"):
            text = (REPO / name).read_text(encoding="utf-8")
            commands = re.findall(r"tool install (?!-e)[^\n`]*yuyutsava", text)
            self.assertGreaterEqual(len(commands), 2, name)
            for command in commands:
                with self.subTest(name, command=command):
                    self.assertIn(f"--python {subject.PYTHON} ", command)

    def test_on_a_newer_one_it_says_how_to_change_it(self) -> None:
        self.assertEqual(subject.python_problem((3, 12)), "")
        uv = Installation(Kind.UV_TOOL, extras=("voice",))
        with mock.patch.object(subject, "installation", return_value=uv):
            said = subject.python_problem((3, 14))
        self.assertIn("Python 3.14", said)
        self.assertIn('uv tool install --python 3.12 --force "yuyutsava[voice]"', said)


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
