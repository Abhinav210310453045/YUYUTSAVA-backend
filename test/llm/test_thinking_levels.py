"""The levels people choose from, and what a level means on a model that lacks it.

The owner's rule: the list is fixed, a level a model lacks goes to the nearest it
has, and Max is always that model's highest.
"""

from __future__ import annotations

import unittest
from typing import get_args

from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.config.schema import Level
from yuyutsava.llm.config.secrets import Secret
from yuyutsava.llm.target import ModelTarget, target_for
from yuyutsava.llm.thinking import (
    DEFAULT_LEVEL,
    LEVELS,
    ThinkingFacts,
    ThinkingLevel,
    gemini_style,
    ladder,
    level_named,
    level_of_budget,
    ollama_style,
    openrouter_style,
)

L = ThinkingLevel


class TheLadder(unittest.TestCase):
    def test_max_is_always_the_highest_the_model_has(self) -> None:
        self.assertEqual(ladder(("low", "medium", "high"))[L.MAX], "high")
        self.assertEqual(ladder(("low", "medium", "high", "xhigh", "max"))[L.MAX], "max")
        self.assertEqual(ladder(("low", "high"))[L.MAX], "high")

    def test_a_missing_level_goes_to_the_nearest(self) -> None:
        self.assertEqual(ladder(("low", "high"))[L.MEDIUM], "high")
        self.assertEqual(ladder(("minimal", "medium", "high"))[L.LOW], "medium")
        self.assertEqual(ladder(("high",), off="none")[L.LOW], "high")

    def test_off_is_the_word_that_stops_it(self) -> None:
        self.assertEqual(ladder(("low", "high"), off="none")[L.OFF], "none")

    def test_with_no_such_word_off_is_its_lowest(self) -> None:
        self.assertEqual(ladder(("minimal", "low"))[L.OFF], "minimal")


class Gemini(unittest.TestCase):
    def test_a_resource_prefix_makes_no_difference(self) -> None:
        self.assertEqual(
            gemini_style("publishers/google/models/gemini-3.8-flash").words,
            gemini_style("gemini-3.8-flash").words,
        )

    def test_a_line_google_has_not_listed_yet_still_thinks(self) -> None:
        self.assertTrue(gemini_style("gemini-9-flash").thinks)

    def test_off_is_not_claimed_to_stop_it(self) -> None:
        self.assertFalse(gemini_style("gemini-3.5-flash").stops)
        self.assertFalse(gemini_style("gemini-2.5-pro").stops)
        self.assertTrue(gemini_style("gemini-2.5-flash").stops)


class WhatAProviderSays(unittest.TestCase):
    def test_openrouter_is_fitted_to_the_efforts_a_model_takes(self) -> None:
        style = openrouter_style(
            "google/gemini-3.8-flash",
            ThinkingFacts(efforts=("low", "medium", "high"), mandatory=True),
        )
        self.assertEqual(style.applied(L.MAX), "high")
        self.assertEqual(style.applied(L.OFF), "low")
        self.assertFalse(style.stops)

    def test_a_model_that_says_it_does_not_think_is_sent_nothing(self) -> None:
        self.assertFalse(openrouter_style("x/y", ThinkingFacts(supported=False)).thinks)
        self.assertFalse(ollama_style(ThinkingFacts(supported=False)).thinks)

    def test_openrouter_with_nothing_said_is_sent_its_highest_word(self) -> None:
        self.assertEqual(openrouter_style("x/y").applied(L.MAX), "max")


class TheBudgetWordsOfOldFiles(unittest.TestCase):
    def test_are_read_as_the_nearest_level(self) -> None:
        cases = {0: L.OFF, 2048: L.LOW, 8192: L.MEDIUM, 24_576: L.HIGH, 100_000: L.MAX}
        for tokens, level in cases.items():
            with self.subTest(tokens=tokens):
                self.assertEqual(level_of_budget(tokens), level)


def _target(extra: str = "", defaults: str = "") -> ModelTarget:
    text = (
        f'version = 1\n[defaults]\nmodel = "it"\n{defaults}\n'
        '[providers.p]\ntype = "google"\nauth = { method = "api_key", key = "secret:k" }\n'
        f'[models.it]\nprovider = "p"\nid = "gemini-3.5-flash"\n{extra}'
    )
    return target_for(load_text(text), "it", secrets={"secret:k": Secret("k")}, unavailable={})


class ALevelInTheFile(unittest.TestCase):
    def test_nothing_set_is_medium(self) -> None:
        self.assertEqual(_target().thinking, DEFAULT_LEVEL)
        self.assertEqual(DEFAULT_LEVEL, L.MEDIUM)

    def test_the_default_covers_every_model(self) -> None:
        self.assertEqual(_target(defaults='thinking = "high"').thinking, L.HIGH)

    def test_a_model_of_its_own_beats_the_default(self) -> None:
        target = _target('thinking = { level = "low" }\n', defaults='thinking = "high"')
        self.assertEqual(target.thinking, L.LOW)

    def test_an_old_budget_still_works(self) -> None:
        self.assertEqual(_target("thinking = { budget = 0 }\n").thinking, L.OFF)

    def test_the_file_and_the_enum_agree_on_the_words(self) -> None:
        self.assertEqual(set(get_args(Level)), {level.value for level in LEVELS})

    def test_an_unknown_name_is_no_level(self) -> None:
        self.assertIsNone(level_named("extreme"))


if __name__ == "__main__":
    unittest.main()
