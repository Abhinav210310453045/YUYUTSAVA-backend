"""The adapter: the command it runs, the key it hands over, the tokens it reads.

Needs Harbor, so it runs in Harbor's environment and not with ``pytest`` in ``test/``.
"""

from __future__ import annotations

import asyncio
import shlex
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from harbor.models.agent.context import AgentContext
from yuyutsava_agent import SETTINGS, YuyutsavaAgent, read_usage


class _Environment:
    """A container that remembers what it was told, and does nothing."""

    default_user = None

    def __init__(self) -> None:
        self.has_downloader = True
        self.has_service_account = True
        self.ran: list[tuple[str, dict[str, str]]] = []
        self.uploaded: list[tuple[Path, str]] = []

    async def exec(self, command: str, env: dict[str, str] | None = None, **_: object):
        self.ran.append((command, env or {}))
        missing = (command.startswith("command -v") and not self.has_downloader) or (
            command.startswith("grep") and not self.has_service_account
        )
        return SimpleNamespace(return_code=int(missing), stdout="", stderr="")

    async def upload_file(self, source: Path, target: str) -> None:
        self.uploaded.append((source, target))


class AdapterCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.logs = Path(folder.name)
        self.container = _Environment()

    def _agent(self, model: str = "openai/gpt-6-luna", **options: object) -> YuyutsavaAgent:
        return YuyutsavaAgent(logs_dir=self.logs, model_name=model, **options)


class Installing(AdapterCase):
    def _command(self, **options: object) -> str:
        asyncio.run(self._agent(**options).install(self.container))
        return self.container.ran[-1][0]

    def test_a_pypi_version(self) -> None:
        command = self._command(version="1.0.0")
        self.assertTrue(command.endswith("uv tool install --python 3.12 yuyutsava==1.0.0"))
        self.assertEqual(self.container.uploaded, [])

    def test_a_wheel_from_this_computer(self) -> None:
        wheel = self.logs / "yuyutsava-1.0.0-py3-none-any.whl"
        command = self._command(wheel=str(wheel))
        there = f"/installed-agent/{wheel.name}"
        self.assertEqual(self.container.uploaded, [(wheel.resolve(), there)])
        self.assertTrue(command.endswith(there))

    def test_the_images_own_packages_are_used_only_when_they_have_to_be(self) -> None:
        for has_one in (True, False):
            with self.subTest(has_one=has_one):
                self.container = _Environment()
                self.container.has_downloader = has_one
                self._command()
                asked = any("apt-get" in command for command, _ in self.container.ran)
                self.assertEqual(asked, not has_one)


class Running(AdapterCase):
    def _run(self, task: str, model: str, host: dict[str, str]) -> tuple[str, dict[str, str]]:
        with mock.patch.dict("os.environ", host, clear=True):
            asyncio.run(self._agent(model).run(task, self.container, AgentContext()))
        return self.container.ran[-1]

    def test_the_task_arrives_as_one_piece_with_nobody_to_ask(self) -> None:
        task = "Fix it's $HOME; `rm x`\n--help"
        command, env = self._run(task, "openai/gpt-6-luna", {"OPENAI_API_KEY": "k"})
        words = shlex.split(command)
        self.assertIn("yuyutsava --no-permission-check ", command)
        self.assertEqual(words[words.index("--") + 1], task)
        self.assertIn("</dev/null", words)
        self.assertLessEqual(SETTINGS.items(), env.items())

    def test_the_key_goes_in_the_environment_and_not_the_command(self) -> None:
        host = {"OPENROUTER_API_KEY": "secret", "OPENAI_API_KEY": "another", "HOME": "/me"}
        command, env = self._run("x", "openrouter/openai/gpt-6-luna", host)
        self.assertNotIn("secret", command)
        self.assertEqual(env["LLM_PROVIDER"], "openrouter")
        self.assertEqual(env["OPENROUTER_MODEL"], "openai/gpt-6-luna")
        self.assertEqual(env["OPENROUTER_API_KEY"], "secret")
        self.assertNotIn("another", env.values())  # only the one it needs
        self.assertNotIn("HOME", env)

    def test_gemini_on_google_cloud_signs_in_with_the_lent_file(self) -> None:
        host = {"GOOGLE_APPLICATION_CREDENTIALS": "/me/login.json", "GOOGLE_API_KEY": "another"}
        _, env = self._run("x", "vertex_ai/gemini-3.5-flash", host)
        self.assertEqual(env["LLM_PROVIDER"], "vertex")
        self.assertEqual(env["VERTEX_MODEL"], "gemini-3.5-flash")
        self.assertEqual(env["GOOGLE_APPLICATION_CREDENTIALS"], "/google/login.json")
        self.assertNotIn("another", env.values())

    def test_a_persons_own_google_login_is_refused(self) -> None:
        self.container.has_service_account = False
        with self.assertRaisesRegex(ValueError, "service account"):
            self._run("x", "vertex_ai/gemini-3.5-flash", {})
        self.assertFalse(any("yuyutsava --" in command for command, _ in self.container.ran))

    def test_a_model_it_cannot_use_is_refused(self) -> None:
        for model in ("gpt-6-luna", "nowhere/x", "openai/"):
            with self.subTest(model), self.assertRaisesRegex(ValueError, "provider/name"):
                self._run("x", model, {})


class CountingTokens(AdapterCase):
    def _database(self) -> Path:
        path = self.logs / "home" / "state.db"
        path.parent.mkdir()
        return path

    def test_a_run_cut_off_while_writing_is_still_counted(self) -> None:
        db = sqlite3.connect(self._database())
        self.addCleanup(db.close)  # still open, as when the time ran out
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE llm_usage (input_tokens INT, output_tokens INT, cache_read_tokens INT)"
        )
        db.executemany("INSERT INTO llm_usage VALUES (?, ?, ?)", [(100, 10, 40), (200, 20, 0)])
        db.commit()
        context = AgentContext()
        self._agent().populate_context_post_run(context)
        self.assertEqual(
            (context.n_input_tokens, context.n_cache_tokens, context.n_output_tokens),
            (300, 40, 30),
        )
        self.assertEqual(context.metadata, {"model_calls": 2})

    def test_a_run_that_never_reached_a_model(self) -> None:
        self.assertIsNone(read_usage(self.logs / "home" / "state.db"))
        path = self._database()
        sqlite3.connect(path).close()
        self.assertIsNone(read_usage(path))


if __name__ == "__main__":
    unittest.main()
