"""What is said aloud when the model fails partway through a spoken turn.

The turn is a script of events and the voice says back what it was given, so the clip
that is kept can be read.
"""

from __future__ import annotations

import base64
import contextlib
import unittest
from types import SimpleNamespace
from typing import Any

from yuyutsava.core.streaming import StreamEvent
from yuyutsava.daemon.web.services.converse_session import SpeakingState, SpokenReply

BUSY = {
    "case": "c1",
    "state": "asking",
    "title": "Gemini 4 Hydrogen is busy",
    "can_wait": True,
}


class _Voice:
    async def synthesize(self, text: str) -> tuple[bytes, int]:
        return text.encode(), 16_000

    def set_speaking(self, _speaking: bool) -> None: ...


class SpokenTrouble(unittest.IsolatedAsyncioTestCase):
    async def turn(self, *events: tuple[str, dict[str, Any]]) -> tuple[list[str], str]:
        """What was said aloud, and the clip that was kept."""
        said: list[str] = []
        kept: list[str] = []

        def emit(frame: dict[str, Any]) -> None:
            if frame["type"] == "audio_chunk":
                said.append(base64.b64decode(frame["pcm"]).decode())

        async def run_turn(_text: str, *, on_event: Any, **_kw: Any) -> None:
            for kind, data in events:
                await on_event(StreamEvent(kind, data))

        async def sink(_event: StreamEvent) -> None: ...

        async def persist(*, pcm: bytes | None, **_kw: Any) -> None:
            kept.append((pcm or b"").decode())

        @contextlib.asynccontextmanager
        async def metered(_run: Any):
            yield

        plumbing = SimpleNamespace(
            origin="voice",
            convo=SimpleNamespace(run_turn=run_turn),
            event_sink=lambda _run: sink,
            ask_handler=lambda _run: None,
            meter_frames=metered,
        )
        reply = SpokenReply(
            SimpleNamespace(text="hi", files=(), emit=emit),
            voice=_Voice(),
            state=SpeakingState(),
            plumbing=plumbing,
            persist=persist,
        )
        await reply.run()
        return said, "".join(kept)

    async def test_is_one_sentence_and_not_part_of_the_reply(self) -> None:
        said, kept = await self.turn(
            ("model_trouble", BUSY),
            ("model_trouble", {**BUSY, "tries": 1}),
            ("model_trouble", {**BUSY, "state": "over"}),
            ("token", {"text": "It is sunny today."}),
            ("final", {"text": "It is sunny today."}),
        )
        self.assertEqual(
            said,
            [
                "Gemini 4 Hydrogen is busy. I'll keep trying, or you can choose another model "
                "on the screen.",
                "It is sunny today.",
            ],
        )
        self.assertEqual(kept, "It is sunny today.")

    async def test_does_not_promise_to_wait_for_what_waiting_cannot_fix(self) -> None:
        said, _ = await self.turn(
            ("model_trouble", {**BUSY, "title": "Your account can't use X", "can_wait": False}),
        )
        self.assertEqual(
            said, ["Your account can't use X. You can choose another model on the screen."]
        )

    async def test_the_model_chosen_instead_failing_too_is_said(self) -> None:
        said, _ = await self.turn(
            ("model_trouble", BUSY), ("model_trouble", {**BUSY, "title": "Flash is busy"})
        )
        self.assertEqual(len(said), 2)

    async def test_a_reply_that_broke_off_is_not_kept_or_finished(self) -> None:
        said, kept = await self.turn(
            ("token", {"text": "The answer to that is forty"}),
            ("restart", {"node": "model", "ns": ""}),
            ("token", {"text": "The answer is forty two."}),
            ("final", {"text": "The answer is forty two."}),
        )
        self.assertEqual("".join(said), "The answer is forty two.")
        self.assertEqual(kept, "The answer is forty two.")


if __name__ == "__main__":
    unittest.main()
