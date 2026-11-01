"""Chats, artifacts and pins, as the side panel and the gallery change them.

A deleted artifact stays deleted: no sidecar means no gallery row, and its URL
answers 404, which is how a chat that showed it knows to say so. A chat with a turn
running stops before it goes, or the turn would go on writing to what was removed.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from test.support.pg import pg_dsn, requires_pg
from yuyutsava.artifacts import store as artifacts
from yuyutsava.daemon.web.routers import artifacts as artifact_routes
from yuyutsava.daemon.web.routers import sessions as session_routes
from yuyutsava.daemon.web.schemas.session import SessionPatch
from yuyutsava.storage.ids import mint_thread_id
from yuyutsava.storage.models import Session
from yuyutsava.storage.sessions.sqlite_impl import SqliteSessionStore
from yuyutsava.storage.sessions.store import SessionNotFound


class AnArtifact(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patch = mock.patch.object(artifacts, "artifacts_root", lambda: Path(self.dir.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.record = artifacts.create_from_content("html", "<p>hi</p>", title="Page")

    def test_is_gone_from_the_gallery_and_from_disk(self) -> None:
        self.assertTrue(artifacts.delete_record(self.record.artifact_id))
        self.assertEqual(artifacts.list_records(), [])
        self.assertIsNone(artifacts.load_record(self.record.artifact_id))

    def test_that_is_not_there_says_so(self) -> None:
        self.assertFalse(artifacts.delete_record("01NOTHINGHERE"))

    def test_a_path_is_not_an_id(self) -> None:
        self.assertFalse(artifacts.delete_record("../../etc"))

    def test_the_route_answers_404_the_second_time(self) -> None:
        asyncio.run(artifact_routes.delete_artifact(self.record.artifact_id))
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(artifact_routes.delete_artifact(self.record.artifact_id))
        self.assertEqual(caught.exception.status_code, 404)


def _request(**state) -> SimpleNamespace:
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(**state)))


class _AChat:
    """The same behaviour on both stores: the app's real data is on Postgres."""

    store: object
    session: Session
    workspace: Path

    async def _new_session(self, task: str) -> Session:
        return await self.store.create(
            workspace=self.workspace, task=task, thread_id=f"pin_test_{mint_thread_id('ui')}"
        )

    async def _patch(self, **fields) -> None:
        await session_routes.update_session(
            self.session.id, SessionPatch(**fields), _request(), store=self.store
        )

    async def test_can_be_renamed(self) -> None:
        await self._patch(title="  My chat  ")
        self.assertEqual((await self.store.get(self.session.id)).title, "My chat")

    async def test_can_be_pinned_and_unpinned(self) -> None:
        await self._patch(pinned=True)
        self.assertTrue((await self.store.get(self.session.id)).pinned)
        await self._patch(pinned=False)
        self.assertFalse((await self.store.get(self.session.id)).pinned)

    async def test_what_is_left_out_stays(self) -> None:
        await self._patch(title="Named")
        await self._patch(pinned=True)
        session = await self.store.get(self.session.id)
        self.assertEqual((session.title, session.pinned), ("Named", True))

    async def test_can_be_listed_by_its_pin(self) -> None:
        other = await self._new_session("u")
        await self._patch(pinned=True)
        pinned = await self.store.list(workspace=self.workspace, pinned=True)
        unpinned = await self.store.list(workspace=self.workspace, pinned=False)
        self.assertEqual([s.id for s in pinned], [self.session.id])
        self.assertEqual([s.id for s in unpinned], [other.id])

    async def test_that_is_not_there_is_404(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            await session_routes.update_session(
                "nobody", SessionPatch(pinned=True), _request(), store=self.store
            )
        self.assertEqual(caught.exception.status_code, 404)

    async def test_the_store_says_when_there_is_nothing_to_change(self) -> None:
        with self.assertRaises(SessionNotFound):
            await self.store.rename("nobody", "x")

    async def test_stops_its_running_turn_before_it_goes(self) -> None:
        turns = SimpleNamespace(cancel_and_wait=mock.AsyncMock(return_value=True))
        request = _request(conversation_manager=SimpleNamespace(turns=turns))
        await session_routes._stop_turn(request, self.store, self.session.id)
        turns.cancel_and_wait.assert_awaited_once_with(self.session.thread_id)

    async def test_with_no_session_has_nothing_to_stop(self) -> None:
        turns = SimpleNamespace(cancel_and_wait=mock.AsyncMock())
        request = _request(conversation_manager=SimpleNamespace(turns=turns))
        await session_routes._stop_turn(request, self.store, "nobody")
        turns.cancel_and_wait.assert_not_awaited()

    async def test_deleting_it_stops_the_turn_and_only_then_removes_it(self) -> None:
        order: list[str] = []
        stop = mock.AsyncMock(side_effect=lambda *_: order.append("stopped"))

        async def purge(*_args, **_kwargs) -> SimpleNamespace:
            order.append("removed")
            return SimpleNamespace(total_rows=0, voice_blobs_deleted=0)

        request = _request(
            conversation_manager=SimpleNamespace(turns=SimpleNamespace(cancel_and_wait=stop)),
            store=None,
        )
        with mock.patch.object(session_routes, "purge_session", purge):
            await session_routes.delete_session(
                self.session.id, request, self.store, mock.Mock(), mock.Mock()
            )
        self.assertEqual(order, ["stopped", "removed"])


class AChatOnSqlite(_AChat, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.workspace = Path(self.dir.name)
        self.store = SqliteSessionStore(self.workspace / "sessions.db")
        self.session = await self._new_session("t")


@requires_pg
class AChatOnPostgres(_AChat, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        from yuyutsava.storage.backend import StorageSettings
        from yuyutsava.storage.pg import migrations
        from yuyutsava.storage.pg.pool import PgPool
        from yuyutsava.storage.sessions.pg_impl import PgSessionStore

        settings = StorageSettings(backend="postgres", pg_dsn=pg_dsn())
        self.pool = PgPool(settings)
        await self.pool.open()
        await migrations.apply(self.pool)
        self.store = PgSessionStore(settings, pool=self.pool)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.workspace = Path(self.dir.name)
        self.session = await self._new_session("t")

    async def asyncTearDown(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute("DELETE FROM sessions WHERE id LIKE 'pin_test_%%'")
        await self.pool.close()


class OldData(unittest.TestCase):
    def test_a_session_is_unpinned_unless_told(self) -> None:
        self.assertFalse(Session.__dataclass_fields__["pinned"].default)


if __name__ == "__main__":
    unittest.main()
