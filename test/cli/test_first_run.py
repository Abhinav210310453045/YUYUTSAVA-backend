"""The first chat on a machine without models.toml offers the setup wizard — once, and only at a terminal."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yuyutsava.cli import cli
from yuyutsava.cli.first_run import (
    offer_setup,
    report_no_model,
    setup_declined_path,
    setup_offer,
    warn_leftovers,
)
from yuyutsava.llm.target import ModelNotSet, SecretMissing


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


class NoModelToTalkTo(unittest.TestCase):
    """Starting a chat without a usable model is a sentence and the command to run."""

    def said(self, exc: Exception, **environ: str) -> str:
        err = io.StringIO()
        with mock.patch.dict(os.environ, environ):
            if not environ:
                os.environ.pop("LLM_PROVIDER", None)
            self.assertEqual(report_no_model(exc, stderr=err), 2)
        return err.getvalue()

    def test_nothing_set_up_names_no_provider(self) -> None:
        self.assertEqual(
            self.said(ModelNotSet("Set GROQ_API_KEY in the environment")),
            "No AI model is set up yet, so YUYUTSAVA can't chat.\n"
            "To set one up, run: yuyutsava setup\n",
        )

    def test_a_half_finished_setup_says_what_is_missing(self) -> None:
        said = self.said(ModelNotSet("Set AZURE_OPENAI_ENDPOINT"), LLM_PROVIDER="azure")
        self.assertIn("Set AZURE_OPENAI_ENDPOINT", said)
        self.assertIn("yuyutsava setup", said)

    def test_a_key_that_is_not_there_says_which(self) -> None:
        self.assertIn("no secret named 'k'", self.said(SecretMissing("no secret named 'k'")))

    def test_every_way_to_start_a_chat_reports_it(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            Path(home, "models.toml").write_text("version = 1\n[defaults\n")
            env = {"YUYUTSAVA_HOME": home, "YUYUTSAVA_SKIP_SETUP": "1"}
            for argv in ([], ["chat"], ["what is on my desk?"]):
                with (
                    self.subTest(argv=argv),
                    mock.patch.dict(os.environ, env),
                    contextlib.redirect_stderr(io.StringIO()) as err,
                ):
                    self.assertEqual(cli.dispatch(argv), 2)
                    self.assertIn("models.toml has 1 problem", err.getvalue())


class TheOffer(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        # A model the environment already names: only then is there a choice to offer.
        working = {"YUYUTSAVA_HOME": str(self.home), "LLM_PROVIDER": "groq", "GROQ_API_KEY": "k"}
        patch = mock.patch.dict(os.environ, working)
        patch.start()
        self.addCleanup(patch.stop)
        self.asked: list[str] = []
        self.ran: list[str] = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def offer(self, answer: str = "now", *, tty: bool = True) -> bool:
        stream = _Tty() if tty else io.StringIO()

        def ask() -> str:
            self.asked.append("asked")
            return answer

        return offer_setup(
            ask=ask, run_setup=lambda: self.ran.append("setup") or 0, stdin=stream, stdout=stream
        )

    def test_at_a_terminal_without_models_toml_it_is_offered_and_run(self) -> None:
        self.offer("now")
        self.assertEqual((self.asked, self.ran), (["asked"], ["setup"]))

    def test_with_nothing_set_up_the_setup_starts_without_asking_first(self) -> None:
        with mock.patch("yuyutsava.cli.first_run.current_setup", return_value=[]):
            self.assertTrue(self.offer())
        self.assertEqual((self.asked, self.ran), ([], ["setup"]))

    def test_never_from_a_script(self) -> None:
        self.offer(tty=False)
        self.assertEqual(self.asked, [])

    def test_never_once_models_toml_exists(self) -> None:
        (self.home / "models.toml").write_text("version = 1\n")
        self.assertFalse(self.offer())  # not offered: the chat's start may warn instead
        self.assertEqual(self.asked, [])

    def test_says_when_it_was_offered_so_the_start_does_not_repeat_it(self) -> None:
        self.assertTrue(self.offer("later"))

    def test_keeping_the_environment_is_remembered(self) -> None:
        self.offer("never")
        self.assertTrue(setup_declined_path().exists())
        self.offer("now")
        self.assertEqual((self.asked, self.ran), (["asked"], []))

    def test_not_now_asks_again_next_time(self) -> None:
        self.offer("later")
        self.offer("later")
        self.assertEqual(self.asked, ["asked", "asked"])
        self.assertFalse(setup_declined_path().exists())

    def test_the_environment_can_turn_it_off(self) -> None:
        with mock.patch.dict(os.environ, {"YUYUTSAVA_SKIP_SETUP": "1"}):
            self.offer()
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()


class TheLeftoverWarning(unittest.TestCase):
    """Once models.toml exists, a chat's start names the model variables still set."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        (self.home / "models.toml").write_text(
            'version = 1\n[defaults]\nmodel = "local/qwen3:8b"\n[providers.local]\ntype = "ollama"\n'
        )
        for patch in (
            mock.patch.dict(os.environ, {"YUYUTSAVA_HOME": str(self.home)}, clear=True),
            mock.patch("yuyutsava.config.env_file.find_dotenv", return_value=""),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def warning(self) -> str:
        out = io.StringIO()
        warn_leftovers(stderr=out)
        return out.getvalue()

    def test_names_them_and_the_file_they_are_in(self) -> None:
        (self.home / ".env").write_text("LLM_PROVIDER=vertex\nTAVILY_API_KEY=t\n")
        said = self.warning()
        self.assertIn("LLM_PROVIDER", said)
        self.assertIn(str(self.home / ".env"), said)
        self.assertNotIn("TAVILY", said)
        self.assertIn("yuyutsava models clean-env", said)
        self.assertNotIn("\x1b", said)  # not a terminal: no colour codes

    def test_says_nothing_when_none_is_set(self) -> None:
        self.assertEqual(self.warning(), "")


class WhatTheOfferSays(unittest.TestCase):
    """A newcomer is told what is in use now and where it is written, in plain words."""

    def test_names_the_model_in_use_and_the_file_it_is_set_in(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp, ".env")
            env.write_text("LLM_PROVIDER=groq\n")
            setting = {"LLM_PROVIDER": "groq", "GROQ_API_KEY": "gsk-1"}
            with mock.patch.dict(os.environ, setting, clear=True):
                offer = setup_offer(os.environ, [env])
        said = " ".join(offer.lines)
        self.assertIn("Groq · llama-3.3-70b-versatile", said)
        self.assertIn(str(env), said)
        labels = [label for _, label, _ in offer.choices]
        # The file by name, not "that .env": a person cannot see what is being
        # pointed at, and there may be two of them.
        self.assertTrue(labels[-1].startswith("No, keep using "))
        self.assertIn(env.name, labels[-1])
        self.assertNotIn("that .env", labels[-1])
        self.assertNotIn("environment", " ".join(labels))
