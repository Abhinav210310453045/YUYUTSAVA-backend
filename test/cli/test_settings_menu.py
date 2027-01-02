"""The settings menu keeps close to a hundred settings out of the way.

What must hold: the first screen is short, a topic shows only what people change,
typing finds everything else, a change is saved at once, and leaving never loses
or alters anything.
"""

from __future__ import annotations

import os
import unittest
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from yuyutsava.cli.commands.config import resolved
from yuyutsava.cli.picker import BACK, Row, pick
from yuyutsava.cli.settings_menu import TOPICS, SettingsMenu
from yuyutsava.config.catalog import config_groups, group
from yuyutsava.config.checks import Check
from yuyutsava.config.source import env_source, settings_source


class Answers:
    """A screen that answers from a list: a row's label, ``BACK``, or typed text."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.screens: list[tuple[str, list[Row]]] = []
        self.found: list[Row] = []
        self.said: list[str] = []

    def _next(self) -> Any:
        if not self.answers:
            raise KeyboardInterrupt  # the person walks away
        return self.answers.pop(0)

    def pick(
        self, title: str, rows: list[Row], *, find: list[Row] | None = None, selected: Any = None
    ) -> Any:
        self.screens.append((title, rows))
        self.found = find or []
        answer = self._next()
        if answer is BACK:
            return BACK
        return next(r.value for r in [*rows, *self.found] if r.label == answer)

    def ask(self, question: str) -> str:
        self.said.append(question)
        return self._next()

    secret = ask

    def say(self, text: str = "", *, tone: str = "") -> None:
        self.said.append(text)


class _Menu(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"YUYUTSAVA_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.home = Path(tmp.name)
        for found in config_groups():
            for var in found.vars:
                if var.key != "YUYUTSAVA_HOME":
                    os.environ.pop(var.key, None)
        self.models = 0
        self.checked: list[str] = []

    def go(self, *answers: Any, check: Callable[[str], Check] | None = None) -> Answers:
        screen = Answers(*answers)

        def set_up_models() -> None:
            self.models += 1

        def works(name: str) -> Check:
            self.checked.append(name)
            return Check(name)

        menu = SettingsMenu(
            screen, resolve=resolved, set_up_models=set_up_models, check=check or works
        )
        self.assertEqual(menu.run(), 0)
        return screen

    def saved(self) -> dict[str, str]:
        return settings_source().values()


class ItIsShort(_Menu):
    def test_the_first_screen_is_a_handful_of_topics_and_says_none_is_needed(self) -> None:
        title, rows = self.go().screens[0]
        self.assertLessEqual(len(rows), 9)
        self.assertIn("optional", title)

    def test_a_topic_shows_only_what_people_change(self) -> None:
        for slug in TOPICS:
            with self.subTest(slug):
                rows = self.go(group(slug).title).screens[1][1]
                self.assertLessEqual(len(rows), 8)

    def test_the_rest_of_a_topic_is_one_step_away_and_back_returns(self) -> None:
        screen = self.go(
            "Speech",
            next(r.label for r in self.go("Speech").screens[1][1] if r.label.startswith("More")),
            BACK,
            BACK,
        )
        few, everything, few_again = (rows for _, rows in screen.screens[1:4])
        self.assertGreater(len(everything), len(few))
        self.assertEqual(len(few), len(few_again))

    def test_every_group_can_be_reached(self) -> None:
        first = {r.value for r in self.go().screens[0][1]}
        more = {r.value for r in self.go("More settings").screens[1][1]}
        self.assertEqual({g.slug for g in config_groups()} - first - more, set())

    def test_what_would_do_nothing_is_not_shown(self) -> None:
        labels = [r.label for r in self.go("More settings", "Storage").screens[2][1]]
        self.assertNotIn("Postgres DSN", labels)


class ChangingOne(_Menu):
    def test_a_key_is_saved_at_once_and_never_shown(self) -> None:
        screen = self.go("Web search", "Tavily API key", "tvly-secret")
        self.assertEqual(self.saved(), {"TAVILY_API_KEY": "tvly-secret"})
        shown = " ".join([*screen.said, *(f"{r.now}" for _, rows in screen.screens for r in rows)])
        self.assertNotIn("tvly-secret", shown)
        self.assertFalse(env_source().exists)
        self.assertEqual(self.checked, [], "checking a search key costs a credit")

    def test_enter_and_back_change_nothing(self) -> None:
        self.go("Web search", "Tavily API key", "", BACK, "Terminal", "Terminal colours", BACK)
        self.assertEqual(self.saved(), {})

    def test_a_switch_and_a_choice_are_picked_not_typed(self) -> None:
        self.go("Terminal", "Show replies as steady typing", "Off", "Terminal colours", "Light")
        self.assertEqual(self.saved(), {"YUYUTSAVA_REPL_SMOOTH": "0", "YUYUTSAVA_THEME": "light"})

    def test_going_back_to_the_default_removes_it(self) -> None:
        self.go("Terminal", "Terminal colours", "Light")
        self.go("Terminal", "Terminal colours", "Use the default")
        self.assertEqual(self.saved(), {})

    def test_a_key_can_be_removed(self) -> None:
        self.go("Web search", "Tavily API key", "tvly-1")
        self.go("Web search", "Tavily API key", "Remove it")
        self.assertEqual(self.saved(), {})

    def test_a_number_has_to_be_one(self) -> None:
        label = "Longest command in the app (seconds)"
        screen = self.go("Running commands", label, "ten", "600")
        self.assertIn("  That needs to be a number.", screen.said)
        self.assertEqual(self.saved(), {"YUYUTSAVA_BASH_TIMEOUT": "600"})

    def test_something_found_by_typing_is_changed_the_same_way(self) -> None:
        self.go("Typing speed (characters a second)", "90")
        self.assertEqual(self.saved(), {"YUYUTSAVA_REPL_SMOOTH_CPS": "90"})

    def test_a_shell_value_that_wins_is_said(self) -> None:
        with mock.patch.dict(os.environ, {"YUYUTSAVA_THEME": "dark"}):
            screen = self.go("Terminal", "Terminal colours", "Light")
        self.assertTrue(any("Your shell also sets" in line for line in screen.said))

    def test_what_does_not_work_yet_is_said_with_what_to_do(self) -> None:
        def down(name: str) -> Check:
            self.assertEqual(
                os.environ["YUYUTSAVA_KROKI_URL"], "http://here:1", "checks the new one"
            )
            return Check("Kroki", problem="does not answer", fix="Start it.")

        screen = self.go(
            "More settings", "Diagrams", "Diagram service", "http://here:1", check=down
        )
        self.assertIn("  Kroki: does not answer", screen.said)
        self.assertIn("  Start it.", screen.said)

    def test_models_open_their_own_setup(self) -> None:
        self.go("Models")
        self.assertEqual(self.models, 1)


class ThePicker(unittest.TestCase):
    ROWS = [Row("a", "Apple"), Row("b", "Banana"), Row("c", "Cherry")]

    def press(self, keys: str, **options: Any) -> Any:
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text(keys)
            return pick("Fruit", self.ROWS, **options)

    def test_arrows_and_enter(self) -> None:
        self.assertEqual(self.press("\x1b[B\r"), "b")
        self.assertEqual(self.press("\x1b[A\r"), "c", "up from the first is the last")

    def test_it_starts_where_it_was(self) -> None:
        self.assertEqual(self.press("\r", selected="c"), "c")

    def test_typing_finds_in_everything(self) -> None:
        extra = [*self.ROWS, Row("z", "Zebra", words="YUYUTSAVA_STRIPES")]
        self.assertEqual(self.press("stripes\r", find=extra), "z")

    def test_enter_on_no_match_does_nothing_and_backspace_recovers(self) -> None:
        self.assertEqual(self.press("banq\r\x7f\r"), "b")

    def test_ctrl_c_leaves(self) -> None:
        with self.assertRaises(KeyboardInterrupt):
            self.press("\x03")

    def test_escape_goes_back(self) -> None:
        self.assertIs(self.press("\x1b"), BACK)


if __name__ == "__main__":
    unittest.main()
