"""Files on a message, over the real routes and socket: upload, send, reopen, remove.

The store is real, in a temporary folder; the conversation is the shared fake.
"""

from __future__ import annotations

import io
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient
from langchain_core.messages import message_to_dict
from PIL import Image

from test.support.converse import FakeConversationManager
from test.support.ws import collect_until
from yuyutsava.attachments.store import attachment_store
from yuyutsava.daemon.web.app import create_app
from yuyutsava.daemon.web.app_deps import AppDeps
from yuyutsava.daemon.web.routers import sessions as session_routes
from yuyutsava.daemon.web.services.stream_service import WebHub
from yuyutsava.llm.quirks.attached_files import message_with_files


class _RecordingStore:
    async def put_event_payload(self, **kw) -> None: ...
    async def put_proposal(self, p) -> None: ...
    async def put_decision(self, **kw) -> None: ...


def png(colour: str = "red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (20, 10), colour).save(out, "PNG")
    return out.getvalue()


class AttachmentCase(unittest.TestCase):
    def setUp(self) -> None:
        room = tempfile.TemporaryDirectory()
        self.addCleanup(room.cleanup)
        patch = mock.patch.dict("os.environ", {"YUYUTSAVA_BLOBS_DIR": room.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = Path(room.name) / "attachments"
        self.manager = FakeConversationManager()
        app = create_app(
            WebHub(store=_RecordingStore()),
            host="127.0.0.1",
            deps=AppDeps(conversation_manager=self.manager),
        )
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def upload(self, name: str = "a.png", data: bytes | None = None) -> dict:
        sent = {"file": (name, png() if data is None else data)}
        answer = self.client.post("/attachments", files=sent)
        self.assertEqual(answer.status_code, 201, answer.text)
        file = answer.json()
        deadline = time.monotonic() + 20
        while file["state"] == "working" and time.monotonic() < deadline:
            time.sleep(0.05)
            file = self.client.get(f"/attachments/{file['id']}").json()
        return file


class Uploading(AttachmentCase):
    def test_a_picture_is_ready_and_can_be_shown(self) -> None:
        file = self.upload("my shot.png")
        self.assertEqual(
            (file["state"], file["kind"], file["name"]), ("ready", "image", "my shot.png")
        )
        self.assertNotIn("path", file)
        shown = self.client.get(f"/attachments/{file['id']}/file")
        self.assertEqual((shown.headers["content-type"], shown.content), ("image/png", png()))

    def test_a_sound_can_be_heard_as_it_was_or_as_it_is_sent(self) -> None:
        sound = io.BytesIO()
        with wave.open(sound, "wb") as out:
            out.setparams((2, 2, 48_000, 0, "NONE", ""))
            out.writeframes(bytes(48_000 * 4 * 40))
        url = f"/attachments/{self.upload('a.wav', sound.getvalue())['id']}/file"
        types = [self.client.get(url + q).headers["content-type"] for q in ("", "?copy=true")]
        self.assertIn("wav", types[0])
        self.assertEqual(types[1], "audio/mpeg")

    def test_a_file_no_model_takes_says_why(self) -> None:
        file = self.upload("notes.txt", b"hello")
        self.assertEqual(file["state"], "failed")
        self.assertIn("Only images", file["problem"])

    def test_removing_one_deletes_it(self) -> None:
        file = self.upload(data=png("blue"))
        self.assertEqual(self.client.delete(f"/attachments/{file['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/attachments/{file['id']}").status_code, 404)
        self.assertFalse((self.folder / file["id"]).exists())

    def test_one_over_the_limit_leaves_nothing_behind(self) -> None:
        with mock.patch("yuyutsava.daemon.web.routers.attachments.MAX_ATTACHMENT_BYTES", 10):
            answer = self.client.post("/attachments", files={"file": ("a.png", png())})
        self.assertEqual(answer.status_code, 413)
        self.assertEqual(list((self.folder / ".incoming").iterdir()), [])


class Sending(AttachmentCase):
    def turn(self, frame: dict) -> list[dict]:
        with self.client.websocket_connect("/ws/converse") as ws:
            ws.receive_json()
            ws.send_json({"type": "user_text", **frame})
            return collect_until(ws, "turn_end")

    def test_the_turn_gets_the_file_and_viewers_are_told(self) -> None:
        file = self.upload()
        frames = self.turn({"text": "look", "files": [{"id": file["id"], "name": "mine.png"}]})
        started = next(f for f in frames if f["type"] == "turn_start")
        self.assertEqual(
            started["files"],
            [{"id": file["id"], "kind": "image", "name": "mine.png", "tokens": 1200}],
        )
        (given,) = self.manager.turn_files[0]
        self.assertEqual((given.name, given.kind), ("mine.png", "image"))

    def test_a_file_can_go_without_words(self) -> None:
        file = self.upload()
        self.turn({"text": "", "files": [{"id": file["id"], "name": "a.png"}]})
        self.assertEqual(self.manager.turn_texts, [""])

    def test_a_file_that_is_gone_stops_the_message_and_says_so(self) -> None:
        frames = self.turn({"text": "look", "files": [{"id": "0" * 32, "name": "a.png"}]})
        self.assertIn("Attach it again", frames[0]["message"])
        self.assertEqual(self.manager.turn_texts, [])

    def test_a_sent_file_stays_until_its_chat_is_deleted(self) -> None:
        file = self.upload()
        self.turn({"text": "look", "files": [{"id": file["id"], "name": "a.png"}]})
        self.client.delete(f"/attachments/{file['id']}")
        self.assertTrue((self.folder / file["id"]).exists())
        self.assertEqual(attachment_store().release("cli-123"), 1)
        self.assertFalse((self.folder / file["id"]).exists())


class Reopening(AttachmentCase):
    def test_the_history_shows_the_file_and_not_its_line(self) -> None:
        pointer = attachment_store().get(self.upload()["id"]).pointer()
        rows = [
            SimpleNamespace(
                type="human",
                content=message_to_dict(message_with_files(text, [pointer], id=str(n))),
                seq=n,
                created_ts=0.0,
            )
            for n, text in enumerate(("look at this", ""))
        ]
        history = session_routes._transcript_history(rows)
        self.assertEqual([m["text"] for m in history], ["look at this", ""])
        self.assertEqual([m["files"][0]["name"] for m in history], ["a.png", "a.png"])


if __name__ == "__main__":
    unittest.main()
