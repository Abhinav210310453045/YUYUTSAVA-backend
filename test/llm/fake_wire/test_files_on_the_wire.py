"""What each provider is really sent when a chat has files, and what the chat stores.

Real SDKs and a real agent, against the local server; nothing reaches a provider.

Run:  .venv/bin/python -m pytest test/llm/fake_wire
"""

from __future__ import annotations

import asyncio
import base64
import json
import pickle
import tempfile
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from test.llm.fake_wire.test_every_route import ROUTES, TURN, Chooser, Models, Wired, shape
from yuyutsava.core.streaming import astream_agent_iter
from yuyutsava.llm.quirks.attached_files import FilePointer, files_field, message_with_files
from yuyutsava.llm.switch import ModelSwitchMiddleware


class FilesOnTheWire(Wired):
    def setUp(self) -> None:
        super().setUp()
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        self.room = Path(room.name)
        self.photo = self.file("image", "photo.png", "image/png")
        self.clip = self.file("video", "clip.mp4", "video/mp4", size=1_000_000)
        self.screenshot = self.file("image", "screen.png", "image/png")
        self.models = Models(self.target_of)
        self.saver = InMemorySaver()

        @tool(response_format="content_and_artifact")
        def ping() -> tuple[str, dict[str, Any]]:
            """Open the screenshot."""
            return "opened", files_field([self.screenshot])

        built = self.target_of(ROUTES["vertex"])
        switch = ModelSwitchMiddleware(
            Chooser(self.models), task="chat", built=built, temperature=0.1
        )
        self.agent = create_agent(
            self.models.pooled(built, temperature=0.1).model,
            [ping],
            middleware=[switch],
            checkpointer=self.saver,
        )

    def file(self, kind: str, name: str, mime: str, size: int = 600) -> FilePointer:
        path = self.room / name
        path.write_bytes(name.encode().ljust(size, b"~"))
        return FilePointer(name, kind, name, str(path), str(path), mime, size, 100)

    def turn(self, route: str, text: str, *files: FilePointer) -> list[dict[str, Any]]:
        """One turn on *route*; the bodies of its requests."""
        self.models.reference = ROUTES[route]
        self.wire.seen.clear()

        async def run() -> list[Any]:
            message = message_with_files(text, files, id=text)
            return [e async for e in astream_agent_iter(self.agent, message, thread_id="files")]

        self.assertEqual(shape(asyncio.run(run())), TURN)
        return [body for _, body in self.wire.seen]

    def times_sent(self, body: dict[str, Any], file: FilePointer) -> int:
        sent = json.dumps(body).replace("-", "+").replace("_", "/")  # Google's alphabet
        return sent.count(base64.b64encode(Path(file.sent).read_bytes()).decode())

    def test_a_file_goes_with_every_step_of_its_own_answer_and_then_not_again(self) -> None:
        for body in self.turn("vertex", "look", self.photo, self.clip):
            self.assertEqual(self.times_sent(body, self.clip), 1)
        later = self.turn("vertex", "thanks")[0]
        self.assertEqual(self.times_sent(later, self.clip), 0)
        self.assertEqual(self.times_sent(later, self.photo), 1)
        self.assertIn("Attached video clip.mp4", json.dumps(later))

    def test_a_chat_with_a_video_moves_to_claude(self) -> None:
        self.turn("vertex", "look", self.photo, self.clip)
        first, second = self.turn("anthropic", "and you?")
        for body in (first, second):
            self.assertEqual(self.times_sent(body, self.clip), 0)
            self.assertEqual(self.times_sent(body, self.photo), 1)
        self.assertEqual(self.times_sent(second, self.screenshot), 1)
        blocks = [m["content"] for m in second["messages"] if isinstance(m["content"], list)]
        kinds = {block["type"] for content in blocks for block in content}
        self.assertLessEqual(kinds, {"text", "image", "thinking", "tool_use", "tool_result"})

    def test_claude_given_a_video_is_told_it_cannot_see_it(self) -> None:
        body = self.turn("anthropic", "look", self.clip)[0]
        self.assertEqual(self.times_sent(body, self.clip), 0)
        self.assertIn("You cannot be sent video", json.dumps(body))

    def test_what_the_agent_opens_reaches_every_route_that_sees(self) -> None:
        for route in ("vertex", "google", "anthropic"):
            with self.subTest(route=route):
                self.assertEqual(self.times_sent(self.turn(route, route)[-1], self.screenshot), 1)

    def test_the_chat_stores_no_bytes(self) -> None:
        self.turn("vertex", "look", self.photo, self.clip)
        for n in range(20):
            self.turn("vertex", f"message {n}")
        stored = pickle.dumps((dict(self.saver.blobs), dict(self.saver.writes)))
        self.assertNotIn(b"~" * 100, stored)
