"""A model's name as people say it. The same cases as the app's ``models.test.js``."""

from __future__ import annotations

import unittest

from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.naming import model_label, runs_here
from yuyutsava.llm.target import target_for

CONFIG = load_text(
    """
version = 1
[defaults]
model = "ollama/a"
[providers.ollama]
type = "ollama"
[providers.far]
type = "ollama"
base_url = "http://10.0.0.7:11434"
[providers.google]
type = "google"
auth = { method = "api_key", key = "secret:k" }
"""
)


class ModelLabel(unittest.TestCase):
    def test_is_what_people_call_the_model(self) -> None:
        for reference, label in (
            ("vertex/gemini-3.5-flash", "Gemini 3.5 Flash"),
            ("vertex/gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"),
            ("openai/gpt-oss-120b-maas@global", "GPT OSS 120B Maas"),
            ("gemini-4-hydrogen", "Gemini 4 Hydrogen"),
            ("flash", "Flash"),
            ("", ""),
        ):
            with self.subTest(reference):
                self.assertEqual(model_label(reference), label)


class RunsHere(unittest.TestCase):
    def test_only_a_server_on_this_computer(self) -> None:
        for reference, here in (("ollama/a", True), ("far/a", False), ("google/a", False)):
            with self.subTest(reference):
                target = target_for(CONFIG, reference, secrets={}, unavailable={})
                self.assertEqual(runs_here(target), here)


if __name__ == "__main__":
    unittest.main()
