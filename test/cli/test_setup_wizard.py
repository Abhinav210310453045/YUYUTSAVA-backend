"""The setup wizard, driven by scripts of answers — and its terminal prompter by a fake terminal.

Nothing calls a provider: listing models is a double that answers as a provider
would, so every branch — found logins, a provider typed by hand, a login that
fails — runs here.
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from test.support.prompter import ESC, Script
from yuyutsava.cli.render.ansi_wrap import strip_ansi
from yuyutsava.cli.setup_wizard.flow import Services, SetupWizard
from yuyutsava.cli.setup_wizard.prompter import GoBack, Option, TerminalPrompter
from yuyutsava.llm.config.detect import Finding
from yuyutsava.llm.config.leftovers import Leftover
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.store import ConfigStore
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.platform.user_presence import PresenceNotConfirmed


def _lists(*ids: str, problem: str = "") -> Callable[[Any], Discovery]:
    def discover(access):
        if problem:
            return Discovery(access.provider, problem=problem, fix="do the thing")
        models = tuple(DiscoveredModel(id=i, availability=Availability.AVAILABLE) for i in ids)
        return Discovery(access.provider, models=models)

    return discover


class _Wizard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.store = ConfigStore(self.dir / "models.toml", self.dir / "secrets.toml")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def wizard(
        self, script, *, found=(), discover=_lists("m1"), environ=None, leftovers=(), missing=""
    ) -> SetupWizard:
        return SetupWizard(
            script,
            Services(
                store=self.store,
                detect=lambda: list(found),
                discover=discover,
                environ=environ or {},
                missing=lambda kind: missing if kind == "vertex" else "",
                leftovers=lambda: list(leftovers),
            ),
        )

    def config(self):
        return load_text(self.store.read().text)

    def secrets(self) -> str:
        path = self.dir / "secrets.toml"
        return path.read_text() if path.exists() else ""


GROQ_FOUND = Finding(
    name="groq",
    type="groq",
    origin="your current setup (LLM_PROVIDER=groq)",
    connection={"type": "groq", "auth": {"method": "api_key", "key": "env:GROQ_API_KEY"}},
    model="llama-3.3-70b-versatile",
)


class AFirstRunWithASetupFound(_Wizard):
    def found(self, *answers: Any, **more: Any) -> Script:
        script = Script("Groq", *answers)
        written = self.wizard(
            script,
            found=[GROQ_FOUND],
            discover=_lists("llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
            environ={"GROQ_API_KEY": "gsk-1"},
            **more,
        ).setup()
        self.assertTrue(written)
        self.assertEqual(script.answers, [])
        return script

    def test_is_three_answers_provider_key_and_model(self) -> None:
        script = self.found(True, "groq/llama-3.3-70b-versatile")
        config = self.config()
        self.assertEqual(len(script.questions), 3)
        self.assertEqual(config.defaults.model, "groq/llama-3.3-70b-versatile")
        self.assertEqual(config.providers["groq"].auth.key, "secret:groq")
        self.assertIn('groq = "gsk-1"', self.secrets())
        self.assertEqual(config.tasks, {})
        self.assertIn("2 ready", script.screen)

    def test_what_is_on_the_computer_comes_first_in_the_list(self) -> None:
        script = self.found(True, "groq/llama-3.3-70b-versatile")
        first = script.lines[script.lines.index(f"? {script.questions[0]}") + 1]
        self.assertIn("found on this computer", first)

    def test_a_key_is_not_copied_without_a_yes(self) -> None:
        self.found(False, "groq/llama-3.3-70b-versatile")
        self.assertEqual(self.config().providers["groq"].auth.key, "env:GROQ_API_KEY")
        self.assertEqual(self.secrets(), "")

    def test_what_it_did_not_ask_is_named_with_its_command(self) -> None:
        script = self.found(True, "groq/llama-3.3-70b-versatile")
        self.assertIn("`yuyutsava models add`", script.screen)

    def test_leftovers_are_named_and_nothing_is_removed(self) -> None:
        left = (
            Leftover("LLM_PROVIDER", "setting", (Path("/p/.env"),)),
            Leftover("GROQ_MODEL", "setting", ()),  # the shell's: nothing to tidy
        )
        script = self.found(True, "groq/llama-3.3-70b-versatile", leftovers=left)
        self.assertIn(
            "LLM_PROVIDER in /p/.env", script.screen.replace(str(Path("/p/.env")), "/p/.env")
        )
        self.assertIn("`yuyutsava models clean-env`", script.screen)
        self.assertNotIn("GROQ_MODEL", script.screen)


class WhenAKeyChangeIsRefused(_Wizard):
    """With the presence check on and refused, the wizard says so and goes on."""

    def test_an_imported_key_stays_in_the_environment(self) -> None:
        self.store.models_path.write_text(
            'version = 1\n[defaults]\nmodel = "l/m"\n[providers.l]\ntype = "ollama"\n'
            "[security]\nrequire_user_presence = true\n"
        )
        refused = mock.Mock()
        refused.confirm.side_effect = PresenceNotConfirmed("Touch ID was cancelled or refused")
        self.store = ConfigStore(
            self.dir / "models.toml", self.dir / "secrets.toml", presence=lambda: refused
        )
        script = Script("Groq", True, "groq/llama-3.3-70b-versatile")
        written = self.wizard(
            script,
            found=[GROQ_FOUND],
            discover=_lists("llama-3.3-70b-versatile"),
            environ={"GROQ_API_KEY": "gsk-1"},
        ).setup()
        self.assertTrue(written)
        self.assertEqual(self.config().providers["groq"].auth.key, "env:GROQ_API_KEY")
        self.assertEqual(self.secrets(), "")
        self.assertIn("keeps reading it from GROQ_API_KEY", script.screen)


class SettingsTheModelRunsWithToday(_Wizard):
    def test_are_kept_on_an_alias_offered_as_the_default(self) -> None:
        found = Finding(
            name="vertex",
            type="vertex",
            origin="your current setup (LLM_PROVIDER=vertex)",
            connection={
                "type": "vertex",
                "project": "p",
                "location": "global",
                "auth": {"method": "adc"},
            },
            model="gemini-3.5-flash",
            model_settings={"thinking": {"budget": 1024}},
        )
        script = Script(found, lambda options: options[0].value)
        self.assertTrue(self.wizard(script, found=[found]).setup())
        config = self.config()
        self.assertEqual(config.defaults.model, "gemini-3.5-flash")
        self.assertEqual(config.models["gemini-3.5-flash"].thinking.budget, 1024)


class AProviderByHand(_Wizard):
    def test_a_google_region_that_is_not_listed_is_typed(self) -> None:
        script = Script("Google Vertex AI", "p-1", "", " Asia-South1", "adc", "vertex/m1")
        self.wizard(script).setup()
        (vertex,) = self.config().providers.values()
        self.assertEqual(vertex.location, "asia-south1")

    def test_asks_only_what_the_type_needs_and_keeps_a_failed_login_on_request(self) -> None:
        script = Script(
            "Google Vertex AI",  # named for you: no name is asked
            "p-1",  # project
            "global",  # location, from the list
            "adc",  # login
            "keep",  # the login check failed: keep it anyway
            "",  # the model: type one
            "gemini-3.5-flash",
        )
        self.assertTrue(self.wizard(script, discover=_lists(problem="no gcloud login")).setup())
        config = self.config()
        vertex = config.providers["vertex"]
        self.assertEqual(
            (vertex.project, vertex.location, vertex.auth.method), ("p-1", "global", "adc")
        )
        self.assertEqual(config.defaults.model, "vertex/gemini-3.5-flash")
        self.assertFalse(any(q.startswith("Name") for q in script.questions))
        self.assertIn("no gcloud login", script.screen)

    def test_a_typed_key_goes_to_secrets_and_the_login_check_can_use_it(self) -> None:
        seen = {}

        def discover(access):
            seen["key"] = access.secret("secret:anthropic")
            return _lists("claude-haiku-4-5")(access)

        script = Script("Anthropic", "sk-ant-1", "anthropic/claude-haiku-4-5")
        self.assertTrue(self.wizard(script, discover=discover).setup())
        self.assertEqual(seen["key"], "sk-ant-1")
        self.assertEqual(self.config().providers["anthropic"].auth.key, "secret:anthropic")
        self.assertNotIn("sk-ant-1", self.store.read().text)

    def test_enter_without_a_key_asks_again_and_checks_nothing(self) -> None:
        script = Script("Groq", "", "gsk-1", "groq/m1")
        self.assertTrue(self.wizard(script).setup())
        self.assertIn("Nothing was pasted", script.screen)
        self.assertEqual(script.screen.count("Checking your login"), 1)

    def test_every_model_it_lists_can_be_chosen(self) -> None:
        many = [f"m{n}" for n in range(300)]
        script = Script("Groq", "gsk-1", "groq/m299")
        self.assertTrue(self.wizard(script, discover=_lists(*many)).setup())
        self.assertEqual(self.config().defaults.model, "groq/m299")

    def test_one_this_install_cannot_use_yet_says_what_to_add_before_asking_for_keys(self) -> None:
        script = Script("Google Vertex AI", "Anthropic", "sk-1", "anthropic/m1")
        add = 'uv tool install --force "yuyutsava[vertex]"'
        self.assertTrue(self.wizard(script, missing=add).setup())
        self.assertIn(f"    {add}", script.said)
        self.assertEqual(set(self.config().providers), {"anthropic"})
        self.assertFalse([q for q in script.questions if "project" in q.lower()])

    def test_a_dropped_provider_leaves_nothing_to_write(self) -> None:
        script = Script("Groq", "gsk-x", "drop")
        self.assertFalse(self.wizard(script, discover=_lists(problem="401")).setup())
        self.assertFalse((self.dir / "models.toml").exists())
        self.assertNotIn("gsk-x", self.secrets())  # its key goes with it


class GoingBack(_Wizard):
    def test_from_the_key_to_the_provider(self) -> None:
        script = Script("Groq", ESC, "Anthropic", "sk-1", "anthropic/m1")
        self.assertTrue(self.wizard(script).setup())
        self.assertEqual(set(self.config().providers), {"anthropic"})

    def test_from_the_model_to_the_provider_and_the_key_goes_too(self) -> None:
        script = Script("Groq", "gsk-x", ESC, "Anthropic", "sk-1", "anthropic/m1")
        self.assertTrue(self.wizard(script).setup())
        self.assertEqual(set(self.config().providers), {"anthropic"})
        self.assertNotIn("gsk-x", self.secrets())


class LeavingEarly(_Wizard):
    def test_writes_no_models_toml(self) -> None:
        class Interrupted(Script):
            def choose(self, *_args: Any, **_options: Any) -> Any:
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.wizard(Interrupted()).setup()
        self.assertFalse((self.dir / "models.toml").exists())


class AddingToAnExistingFile(_Wizard):
    def test_adds_a_provider_and_leaves_the_default_alone(self) -> None:
        (self.dir / "models.toml").write_text(
            '# mine\nversion = 1\n[defaults]\nmodel = "local/qwen3:8b"\n'
            '[providers.local]\ntype = "ollama"\n',
            encoding="utf-8",
        )
        script = Script("Groq", "gsk-x", False)
        self.assertTrue(self.wizard(script).add())
        config = self.config()
        self.assertEqual(set(config.providers), {"local", "groq"})
        self.assertEqual(config.defaults.model, "local/qwen3:8b")
        self.assertIn("# mine", self.store.read().text)

    def test_a_taken_name_gets_another(self) -> None:
        (self.dir / "models.toml").write_text(
            'version = 1\n[defaults]\nmodel = "groq/x"\n[providers.groq]\ntype = "ollama"\n',
            encoding="utf-8",
        )
        script = Script("Groq", "gsk-x", False)
        self.assertTrue(self.wizard(script).add())
        self.assertIn("groq-2", self.config().providers)
        self.assertTrue(any("saved as groq-2" in line for line in script.said))


class TheTerminalPrompter(unittest.TestCase):
    """The prompt_toolkit side, on a fake terminal: keys in, answers out."""

    def _answers(self, keys: str, ask: Callable[[TerminalPrompter], Any]) -> Any:
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text(keys)
            with mock.patch.dict(os.environ, {"YUYUTSAVA_THEME": "dark"}):
                return ask(TerminalPrompter())

    def test_choose_moves_with_the_arrow_keys(self) -> None:
        options = [Option("a", "first"), Option("b", "second"), Option("c", "third")]
        picked = self._answers("\x1b[B\r", lambda ui: ui.choose("which?", options))
        self.assertEqual(picked, "b")

    def test_ask_returns_the_default_on_enter(self) -> None:
        self.assertEqual(
            self._answers("\r", lambda ui: ui.ask("where?", default="global")), "global"
        )

    def test_esc_goes_back_only_where_there_is_somewhere_to_go(self) -> None:
        options = [Option("a", "first"), Option("b", "second")]
        for ask in (
            lambda ui: ui.choose("which?", options, back=True),
            lambda ui: ui.ask("where?", back=True),
            lambda ui: ui.secret("key", back=True),
        ):
            with self.assertRaises(GoBack):
                self._answers("\x1b", ask)
        self.assertEqual(self._answers("\x1b\r", lambda ui: ui.choose("which?", options)), "a")

    def test_an_answered_list_leaves_one_line_that_says_the_answer(self) -> None:
        options = [Option("a", "On this computer"), Option("b", "In a Postgres database")]
        with contextlib.redirect_stderr(io.StringIO()) as shown:
            self._answers("\x1b[B\r", lambda ui: ui.choose("where?", options, name="Storage"))
        said = strip_ansi(shown.getvalue()).strip()
        self.assertEqual(said, "Storage: In a Postgres database")

    def test_a_secret_is_read(self) -> None:
        self.assertEqual(self._answers("sk-1\r", lambda ui: ui.secret("key")), "sk-1")


if __name__ == "__main__":
    unittest.main()
