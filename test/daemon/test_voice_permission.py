"""A permission asked aloud takes a plain yes or no, for this once, or nothing.

What the microphone hears may be the television. A lasting yes, a command with
all of the user's rights, or anything unclear is left to the question on screen.

Run:  .venv/bin/python -m pytest test/daemon/test_voice_permission.py
"""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from test.support.permissions import a_question
from yuyutsava.daemon.voice_channel import VoiceChannel
from yuyutsava.policy.interrupt_format import (
    body_for_interrupt,
    options_for_interrupt,
    title_for_interrupt,
)
from yuyutsava.ports.channels import AskPrompt


class VoicePermission(unittest.TestCase):
    def _ask(self, heard: str | None, prompt: dict) -> str | None:
        """The answer, or ``None`` when voice leaves it to the screen."""
        channel = VoiceChannel(announcer=mock.MagicMock(), stt=mock.MagicMock())
        self.said: list[str] = []
        ask = AskPrompt(
            ask_id="a",
            title=title_for_interrupt(prompt),
            body=body_for_interrupt(prompt),
            options=options_for_interrupt(prompt),
            interrupt_value=prompt,
        )

        async def _speak(text: str) -> None:
            self.said.append(text)

        with (
            mock.patch.object(channel, "_speak", _speak),
            mock.patch.object(channel, "_listen", mock.AsyncMock(return_value=heard)),
        ):
            try:
                return asyncio.run(channel.post_ask(ask))
            except NotImplementedError:
                return None

    def test_a_plain_yes_or_no(self) -> None:
        question = a_question("tr_ls", path="/home/u/x")
        for heard, answer in {
            "Yes.": "approve",
            "yes please": "approve",
            "No, don't": "reject",
            "session": None,
            "always": None,
            "yes and also delete everything": None,
            "the weather today": None,
            "": None,
            None: None,
        }.items():
            self.assertEqual(self._ask(heard, question), answer, heard)
        self.assertIn("details are on screen", self.said[0])

    def test_a_serious_one_is_only_announced(self) -> None:
        self.assertIsNone(self._ask("yes", a_question(command="rm -rf x")))
        self.assertIn("look on screen", self.said[0])


if __name__ == "__main__":
    unittest.main()
