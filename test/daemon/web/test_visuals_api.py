"""Rendered visuals across every chat, over HTTP.

Run:  .venv/bin/python -m pytest test/daemon/web/test_visuals_api.py
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import httpx

from yuyutsava.daemon.web.app import create_app
from yuyutsava.daemon.web.app_deps import AppDeps
from yuyutsava.daemon.web.services.stream_service import WebHub
from yuyutsava.visuals.store_unified import sqlite_visual_store
from yuyutsava.visuals.types import RenderResult

PNG = b"\x89PNG\r\n\x1a\n"


class _Store:
    async def put_event_payload(self, **_kw) -> None: ...


def _result(title: str) -> RenderResult:
    return RenderResult(
        image_bytes=PNG, mime="image/png", kind="chart", title=title, width=1, height=1, source="s"
    )


class RecentVisuals(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.store = sqlite_visual_store(self.dir / "state.db")
        app = create_app(
            WebHub(store=_Store()), host="127.0.0.1", deps=AppDeps(visual_store=self.store)
        )
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        self.addAsyncCleanup(self.client.aclose)

    async def test_lists_every_chat_newest_first_and_says_which_chat(self) -> None:
        first = await self.store.save(_result("a"), "chat-1", out_dir=self.dir)
        second = await self.store.save(_result("b"), "chat-2", out_dir=self.dir)
        res = await self.client.get("/v1/visuals")
        self.assertEqual(res.status_code, 200)
        rows = res.json()
        self.assertEqual([r["visual_id"] for r in rows], [second.visual_id, first.visual_id])
        self.assertEqual([r["thread_id"] for r in rows], ["chat-2", "chat-1"])
        self.assertEqual(rows[0]["url"], f"/visuals/{second.visual_id}")

    async def test_limit_is_respected(self) -> None:
        for name in "abc":
            await self.store.save(_result(name), "chat-1", out_dir=self.dir)
        res = await self.client.get("/v1/visuals?limit=2")
        self.assertEqual(len(res.json()), 2)

    async def test_the_list_does_not_shadow_one_visual(self) -> None:
        rec = await self.store.save(_result("a"), "chat-1", out_dir=self.dir)
        res = await self.client.get(f"/v1/visuals/{rec.visual_id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, PNG)


if __name__ == "__main__":
    unittest.main()
