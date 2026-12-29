"""The app's views of background work and recent logs, over HTTP.

Run:  .venv/bin/python -m pytest test/daemon/web/test_background_tasks_api.py
"""

from __future__ import annotations

import asyncio
import logging
import unittest

import httpx

from test.async_subagents.fake_host import FakeHost
from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror
from yuyutsava.async_subagents.watcher import AsyncTaskHealthWatcher
from yuyutsava.conversation.starters import Starters
from yuyutsava.daemon.log_bridge import LogBridge
from yuyutsava.daemon.web.app import create_app
from yuyutsava.daemon.web.app_deps import AppDeps
from yuyutsava.daemon.web.services.stream_service import WebHub


class _Store:
    async def put_event_payload(self, **_kw) -> None: ...


class _Starters:
    async def current(self) -> Starters:
        return Starters(headline="h", starters=["a", "b", "c"], refreshing=True)


def client_for(**deps) -> httpx.AsyncClient:
    app = create_app(WebHub(store=_Store()), host="127.0.0.1", deps=AppDeps(**deps))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


class BackgroundTasks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        index = LaunchIndex()
        index.record("th-1", "T-chat", "ui")
        self.host = FakeHost()
        self.host.run_kwargs = {"input": {"messages": [{"content": "Check GPU prices"}]}}

        async def ask(_prompt):
            return "approve"

        async def sink(_event):
            return None

        self.watcher = AsyncTaskHealthWatcher(
            mirror=AsyncTaskMirror(),
            host_url="http://127.0.0.1:0",
            ask_handler=ask,
            event_sink=sink,
            launch_index=index,
        )
        self.watcher._ctx.client = self.host
        await self.watcher._poller.discover_new_threads()
        self.client = client_for(async_task_watcher=self.watcher)
        self.addAsyncCleanup(self.client.aclose)

    async def test_the_list_says_what_each_task_is_and_where_it_came_from(self) -> None:
        response = await self.client.get("/v1/tasks/background")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["enabled"])
        task = body["tasks"][0]
        self.assertEqual(task["task_id"], "th-1")
        self.assertEqual(task["parent_thread_id"], "T-chat")
        self.assertEqual(task["instruction"], "Check GPU prices")
        self.assertEqual(task["status"], "running")

    async def test_the_list_is_not_read_as_a_task_id(self) -> None:
        """`/tasks/{task_id}` would swallow it if it were declared first."""
        self.assertEqual((await self.client.get("/tasks/background")).status_code, 200)

    async def test_a_task_can_be_stopped_once(self) -> None:
        stopped = await self.client.post("/v1/tasks/background/th-1/cancel")
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(self.host.cancelled, ["r1"])
        again = await self.client.post("/v1/tasks/background/th-1/cancel")
        self.assertEqual(again.status_code, 409)

    async def test_a_stopped_task_can_be_continued_on_another_model(self) -> None:
        running = await self.client.post("/v1/tasks/background/th-1/continue", json={})
        self.assertEqual(running.status_code, 409, "it has not stopped")
        await self.client.post("/v1/tasks/background/th-1/cancel")
        url = "/v1/tasks/background/th-1/continue"
        self.assertEqual((await self.client.post(url, json={"model": "flash"})).status_code, 200)
        self.assertEqual(self.host.resumed[-1]["headers"], {"x-yuyutsava-model": "flash"})
        listed = (await self.client.get("/v1/tasks/background")).json()["tasks"][0]
        self.assertEqual((listed["status"], listed["waiting"]), ("running", ""))
        missing = await self.client.post("/v1/tasks/background/nope/continue", json={})
        self.assertEqual(missing.status_code, 404)

    async def test_stopping_something_unknown(self) -> None:
        response = await self.client.post("/v1/tasks/background/nope/cancel")
        self.assertEqual(response.status_code, 404)


class BackgroundTasksOff(unittest.IsolatedAsyncioTestCase):
    async def test_the_list_says_so_rather_than_failing(self) -> None:
        async with client_for() as client:
            response = await client.get("/v1/tasks/background")
        self.assertEqual(response.json(), {"enabled": False, "tasks": []})

    async def test_stopping_is_refused(self) -> None:
        async with client_for() as client:
            response = await client.post("/v1/tasks/background/x/cancel")
        self.assertEqual(response.status_code, 503)


class Logs(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        class Hub:
            async def broadcast(self, _item) -> None: ...

        self.bridge = LogBridge(Hub())
        self.bridge._recent.extend(
            [
                ("INFO", "yuyutsava.a", "one", 1.0),
                ("WARNING", "yuyutsava.b", "two", 2.0),
                ("DEBUG", "yuyutsava.c", "three", 3.0),
            ]
        )
        self.client = client_for(log_bridge=self.bridge)
        self.addAsyncCleanup(self.client.aclose)

    async def _messages(self, query: str = "") -> list[str]:
        response = await self.client.get(f"/v1/logs{query}")
        self.assertEqual(response.status_code, 200)
        return [line["message"] for line in response.json()["lines"]]

    async def test_oldest_first(self) -> None:
        self.assertEqual(await self._messages(), ["one", "two", "three"])

    async def test_a_level_means_that_and_above(self) -> None:
        self.assertEqual(await self._messages("?level=warning"), ["two"])

    async def test_a_limit_keeps_the_latest(self) -> None:
        self.assertEqual(await self._messages("?limit=2"), ["two", "three"])

    async def test_no_web_channel_means_no_lines(self) -> None:
        async with client_for() as client:
            self.assertEqual((await client.get("/v1/logs")).json(), {"lines": []})

    async def test_the_drain_keeps_a_copy(self) -> None:
        logger = logging.getLogger("yuyutsava.test.recent")
        logger.setLevel(logging.INFO)
        bridge = LogBridge(self.bridge._hub, logger_name="yuyutsava.test.recent")
        bridge.install()
        logger.info("kept")
        for _ in range(40):
            if bridge.recent():
                break
            await asyncio.sleep(0.05)
        await bridge.aclose()
        self.assertEqual(bridge.recent()[0]["message"], "kept")


class Starter(unittest.IsolatedAsyncioTestCase):
    async def test_the_home_reads_them(self) -> None:
        async with client_for(starter_service=_Starters()) as client:
            response = await client.get("/v1/starters")
        self.assertEqual(
            response.json(), {"headline": "h", "starters": ["a", "b", "c"], "refreshing": True}
        )
