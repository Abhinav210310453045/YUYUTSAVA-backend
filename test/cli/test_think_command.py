"""``/think``: the Thinking control in the terminal, for the same setting the app has.

The level is the chat's, so it is written where the app writes it. These check what
a person is told, including the two things a level can mean on a model: a word of
its own, and an Off that cannot really stop it.
"""

from __future__ import annotations

import asyncio
import io
import re
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from yuyutsava.cli.render.console import make_console
from yuyutsava.cli.render.input_broker import InputBroker
from yuyutsava.cli.render.plain import ChatRenderer
from yuyutsava.cli.render.renderer import RichChatRenderer
from yuyutsava.cli.render.tool_format import thought_line
from yuyutsava.cli.think_command import ThinkCommand
from yuyutsava.cli.usage import format_usage
from yuyutsava.core.streaming import StreamEvent
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.target import target_for
from yuyutsava.storage.models import ModelChoice

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

_CONFIG = load_text(
    'version = 1\n[defaults]\nmodel = "p/gemini-3.5-flash"\n'
    '[providers.p]\ntype = "google"\nauth = { method = "api_key", key = "secret:k" }\n'
    '[providers.c]\ntype = "cohere"\nauth = { method = "api_key", key = "secret:k" }\n'
)


def _target(reference: str):
    return target_for(_CONFIG, reference, secrets={"secret:k": Secret("k")}, unavailable={})


class _Models:
    config = _CONFIG

    def __init__(self) -> None:
        self.reloads = 0

    def target(self, task: str):
        return _target("p/gemini-3.5-flash")

    def resolve(self, reference: str):
        return _target(reference)

    def reload(self) -> None:
        self.reloads += 1


class _Sessions:
    def __init__(self, choice: ModelChoice = ModelChoice()) -> None:
        self.choice = choice

    async def get(self, session_id: str):
        return SimpleNamespace(models=self.choice)

    async def set_model_choice(self, session_id: str, choice: ModelChoice) -> None:
        self.choice = choice


class _Store:
    def __init__(self) -> None:
        self.applied: list = []

    def read(self):
        return SimpleNamespace(digest="d")

    def apply(self, edit, *, expected: str) -> None:
        self.applied.append(edit)


def _command(choice: ModelChoice = ModelChoice()) -> tuple[ThinkCommand, _Sessions]:
    sessions = _Sessions(choice)
    return ThinkCommand(models=_Models(), sessions=sessions, store=_Store()), sessions


def _say(command: ThinkCommand, *args: str) -> str:
    lines = asyncio.run(command.run("s1", list(args)))
    return _ANSI.sub("", "\n".join(lines))


class Listing(unittest.TestCase):
    def test_shows_every_level_and_marks_this_chats(self) -> None:
        said = _say(_command()[0])
        for level in ("off", "low", "medium", "high", "max"):
            self.assertIn(level, said)
        self.assertIn("● medium", said)

    def test_says_what_a_level_means_on_this_model(self) -> None:
        said = _say(_command()[0])
        self.assertIn("this model calls it high", said)
        self.assertIn("always thinks a little", said)

    def test_a_model_with_nothing_to_set_says_so(self) -> None:
        said = _say(_command(ModelChoice(model="c/command-r"))[0])
        self.assertIn("takes no thinking setting", said)


class Changing(unittest.TestCase):
    def test_a_level_is_this_chats_from_the_next_message(self) -> None:
        command, sessions = _command()
        self.assertIn("from your next message", _say(command, "high"))
        self.assertEqual(sessions.choice.thinking, "high")

    def test_the_model_stays(self) -> None:
        command, sessions = _command(ModelChoice(model="p/gemini-3.5-flash"))
        _say(command, "high")
        self.assertEqual(sessions.choice.model, "p/gemini-3.5-flash")

    def test_a_word_that_is_no_level_changes_nothing(self) -> None:
        command, sessions = _command()
        self.assertIn("no thinking level", _say(command, "extreme"))
        self.assertEqual(sessions.choice.thinking, "")

    def test_reset_follows_the_file_again(self) -> None:
        command, sessions = _command(ModelChoice(thinking="max"))
        _say(command, "reset")
        self.assertEqual(sessions.choice.thinking, "")

    def test_default_writes_the_file_and_reloads(self) -> None:
        command, _ = _command()
        self.assertIn("by default", _say(command, "default", "high"))
        self.assertEqual(len(command.store.applied), 1)
        self.assertEqual(command.models.reloads, 1)

    def test_toggle_turns_it_off_and_back(self) -> None:
        command, sessions = _command()
        _say(command, "toggle")
        self.assertEqual(sessions.choice.thinking, "off")
        _say(command, "toggle")
        self.assertEqual(sessions.choice.thinking, "")


class TheLine(unittest.TestCase):
    def test_says_how_long_and_how_much(self) -> None:
        line = thought_line({"seconds": 22.0, "tokens": 1240, "exact": True})
        self.assertEqual(line, "Thought for 22s · 1,240 tokens")

    def test_marks_an_estimate(self) -> None:
        line = thought_line({"seconds": 3.0, "tokens": 90, "exact": False})
        self.assertEqual(line, "Thought for 3s · ≈90 tokens")

    def test_a_reopened_or_instant_one_has_no_time_to_show(self) -> None:
        self.assertEqual(thought_line({"tokens": 90}), "Thought · 90 tokens")


class TheRenderers(unittest.TestCase):
    def test_thinking_does_not_split_a_piped_reply(self) -> None:
        async def go(renderer) -> None:
            await renderer.render(StreamEvent("token", {"text": "One "}))
            await renderer.render(StreamEvent("thinking", {"text": "hm"}))
            await renderer.render(StreamEvent("token", {"text": "two"}))

        renderer = ChatRenderer(verbose=False, workspace=Path("/tmp"))
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out):
            asyncio.run(go(renderer))
            asyncio.run(renderer.render(StreamEvent("final", {"text": ""})))
        self.assertIn("One two", _ANSI.sub("", out.getvalue()))

    def test_the_status_line_follows_the_thinking(self) -> None:
        renderer = RichChatRenderer(
            verbose=False,
            workspace=Path("/tmp"),
            console=make_console(file=io.StringIO(), width=100, force_terminal=False),
        )
        renderer.begin_turn()
        asyncio.run(
            renderer.render(StreamEvent("thinking", {"text": "check the log\nnow the test"}))
        )
        self.assertEqual(renderer.status_text(), "Thinking… ≈6 tokens · now the test")

    def test_usage_shows_what_was_spent_thinking(self) -> None:
        row = SimpleNamespace(
            input_tokens=100,
            output_tokens=50,
            est_cost_usd=0.0,
            cache_read_tokens=0,
            thinking_tokens=40,
        )
        self.assertIn("thinking 40", format_usage([row]))


class CtrlT(unittest.TestCase):
    def test_leaves_what_is_being_typed_alone(self) -> None:
        async def go() -> tuple[str, str | None]:
            broker = InputBroker()
            broker.buffer.text = "half a thought"
            broker.send("/think toggle")
            return broker.buffer.text, await broker.read_line()

        self.assertEqual(asyncio.run(go()), ("half a thought", "/think toggle"))


if __name__ == "__main__":
    unittest.main()
