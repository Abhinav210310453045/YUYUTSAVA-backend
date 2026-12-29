"""A reloaded chat carries the pictures and artifacts its live turns showed.

`GET /sessions/{id}/messages` replays the transcript. What a tool made
attaches to the assistant prose that follows it — or to a text-less bubble of
its own when that turn had no prose — as the live `image` and `artifact` events
did. Which tools count is each package's own rule (`IMAGE_EVENT`,
`ARTIFACT_EVENT`), the ones the graph driver applies, so the live stream and the
replay cannot disagree.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from yuyutsava.daemon.web.routers import sessions as router


def _record(artifact_id: str) -> str:
    return json.dumps({"status": "ok", "artifact_id": artifact_id, "url": f"/a/{artifact_id}"})


def _row(seq: int, type_: str, content: str, name: str | None = None) -> SimpleNamespace:
    data = {"content": content}
    if name is not None:
        data["name"] = name
    return SimpleNamespace(seq=seq, type=type_, created_ts=float(seq), content={"data": data})


class _Transcript:
    def __init__(self, rows):
        self._rows = rows

    async def list_messages(self, thread_id):
        return self._rows


def _history(rows) -> list[dict]:
    session = SimpleNamespace(thread_id="t1", origin="chat")
    store = SimpleNamespace(get=mock.AsyncMock(return_value=session))
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(voice_store=None, transcript_store=_Transcript(rows))
        )
    )
    out = asyncio.run(asyncio.wait_for(router.get_session_messages("s1", request, store=store), 10))
    return out["messages"]


def _ids(message: dict) -> list[str]:
    return [a["artifact_id"] for a in message.get("artifacts", [])]


class ArtifactsFollowTheirTurn(unittest.TestCase):
    def test_both_artifact_tools_attach_to_the_next_prose(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "make two"),
                _row(2, "tool", _record("art_a"), name="artifact_create"),
                _row(3, "tool", _record("art_b"), name="artifact_show"),
                _row(4, "ai", "here they are"),
            ]
        )
        self.assertEqual([m["text"] for m in msgs], ["make two", "here they are"])
        self.assertEqual(_ids(msgs[1]), ["art_a", "art_b"])

    def test_a_turn_without_prose_gets_its_own_bubble(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "make one"),
                _row(2, "tool", _record("art_a"), name="artifact_create"),
                _row(3, "human", "thanks"),
            ]
        )
        self.assertEqual([(m["role"], m["text"]) for m in msgs][1], ("assistant", ""))
        self.assertEqual(_ids(msgs[1]), ["art_a"])

    def test_another_tool_with_an_artifact_shaped_result_is_not_an_artifact(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "go"),
                _row(2, "tool", _record("art_x"), name="fs_read_file"),
                _row(3, "ai", "done"),
            ]
        )
        self.assertNotIn("artifacts", msgs[1])

    def test_a_failed_artifact_call_attaches_nothing(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "go"),
                _row(2, "tool", '{"status": "error", "error": "nope"}', name="artifact_create"),
                _row(3, "ai", "that failed"),
            ]
        )
        self.assertNotIn("artifacts", msgs[1])


def _picture(visual_id: str, mime: str) -> str:
    return json.dumps(
        {"status": "ok", "visual_id": visual_id, "url": f"/visuals/{visual_id}", "mime": mime}
    )


class PicturesFollowTheirTurn(unittest.TestCase):
    def test_a_chart_and_a_diagram_attach_to_the_next_prose(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "show me"),
                _row(2, "tool", _picture("vis_a", "image/png"), name="vis_chart"),
                _row(3, "tool", _picture("vis_b", "text/vnd.mermaid"), name="vis_diagram"),
                _row(4, "ai", "here they are"),
                _row(5, "human", "thanks"),
                _row(6, "ai", "any time"),
            ]
        )
        self.assertEqual(
            [(i["visual_id"], i["mime"]) for i in msgs[1]["images"]],
            [("vis_a", "image/png"), ("vis_b", "text/vnd.mermaid")],
        )
        self.assertNotIn("artifacts", msgs[1])
        self.assertNotIn("images", msgs[3])

    def test_a_picture_and_an_artifact_of_one_turn_stay_together(self) -> None:
        msgs = _history(
            [
                _row(1, "human", "both"),
                _row(2, "tool", _picture("vis_a", "image/png"), name="vis_chart"),
                _row(3, "tool", _record("art_a"), name="artifact_create"),
            ]
        )
        self.assertEqual([len(msgs[1]["images"]), len(msgs[1]["artifacts"])], [1, 1])

    def test_listing_pictures_shows_none(self) -> None:
        body = json.dumps({"status": "ok", "artifacts": [{"visual_id": "vis_a"}]})
        msgs = _history(
            [
                _row(1, "human", "what have you made?"),
                _row(2, "tool", body, name="vis_list_artifacts"),
                _row(3, "ai", "one chart"),
            ]
        )
        self.assertNotIn("images", msgs[1])


if __name__ == "__main__":
    unittest.main()
