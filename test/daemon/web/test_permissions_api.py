"""The app's list of what agents may do: read it, take one back, set the level.

Run:  .venv/bin/python -m pytest test/daemon/web/test_permissions_api.py
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from test.support.permissions import PermissionCase
from yuyutsava.daemon.web.app import create_app
from yuyutsava.daemon.web.app_deps import AppDeps
from yuyutsava.daemon.web.auth import AuthSettings
from yuyutsava.daemon.web.services.stream_service import WebHub
from yuyutsava.permissions.store import access_store


class PermissionsApi(PermissionCase):
    def _ask(self, method: str, path: str, body: Any = None) -> httpx.Response:
        app = create_app(
            WebHub(store=object()),
            host="127.0.0.1",
            deps=AppDeps(auth=AuthSettings(), workspace=self.project),
        )

        async def _go() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
                return await c.request(method, f"/v1{path}", json=body)

        return asyncio.run(_go())

    def test_a_saved_yes_is_listed_and_can_be_taken_back(self) -> None:
        self.person.answer = "project"
        self.call("tr_read_file", path=str(self.secret))
        listed = self._ask("GET", "/permissions").json()
        (file,) = listed["files"]
        self.assertEqual((file["scope"], file["about"]), ("project", str(self.project)))
        (rule,) = file["rules"]
        self.assertEqual(rule["says"], f"read files in {self.private}")

        left = self._ask("DELETE", f"/permissions/{rule['id']}").json()
        self.assertEqual(left["files"], [])
        self.questions()
        self.person.answer = "reject"
        self.call("tr_read_file", path=str(self.secret))
        self.assertEqual(self.questions(), 1, "another process still had it in memory")
        self.assertEqual(self._ask("DELETE", "/permissions/nope").status_code, 404)

    def test_the_level_counts_for_the_next_call(self) -> None:
        self.assertEqual(self._ask("GET", "/permissions").json()["level"], "standard")
        changed = self._ask("PUT", "/permissions/level", {"level": "read_only"}).json()
        self.assertEqual(changed["level"], "read_only")
        self.assertEqual(self.call("tr_write_file", path="a", content="x")["status"], "denied")
        self.assertEqual(self._ask("PUT", "/permissions/level", {"level": "all"}).status_code, 422)

    def test_nothing_here_can_allow_anything(self) -> None:
        for method in ("POST", "PUT", "PATCH"):
            self.assertIn(self._ask(method, "/permissions", {}).status_code, (404, 405))
        self.assertEqual(access_store().files(), [])


if __name__ == "__main__":
    import unittest

    unittest.main()
