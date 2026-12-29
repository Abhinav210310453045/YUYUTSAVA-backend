"""Which model is offered when one fails, and which never is."""

from __future__ import annotations

import time
import unittest
from dataclasses import replace
from typing import Any
from unittest import mock

from yuyutsava.llm import suggest
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.discovery import Availability, DiscoveredModel, Discovery
from yuyutsava.llm.health import ModelHealth
from yuyutsava.llm.suggest import Need, Suggester
from yuyutsava.llm.target import ModelTarget, access_for, target_for
from yuyutsava.llm.trouble import Kind, Trouble

CONFIG = load_text(
    """
version = 1
[defaults]
model = "hydrogen"
[tasks]
compaction = "groq/llama"
[providers.vertex]
type = "vertex"
project = "p"
location = "global"
auth = { method = "access_token", token = "secret:k" }
[providers.groq]
type = "groq"
auth = { method = "api_key", key = "secret:k" }
[providers.ollama]
type = "ollama"
[models.hydrogen]
provider = "vertex"
id = "gemini-4-hydrogen"
[models.neon]
provider = "vertex"
id = "gemini-4-neon"
[models.qwen]
provider = "ollama"
id = "qwen3:4b"
"""
)
HYDROGEN, NEON = "vertex/gemini-4-hydrogen", "vertex/gemini-4-neon"
LLAMA, QWEN = "groq/llama", "ollama/qwen3:4b"


def _listed(model: str, state: Availability = Availability.AVAILABLE, **more: Any):
    return DiscoveredModel(id=model, availability=state, **more)


class _Models:
    def __init__(self) -> None:
        self.windows: dict[str, int] = {}

    def references(self) -> list[str]:
        return ["hydrogen", "neon", "qwen", "groq/llama"]

    def accesses(self) -> list[Any]:
        return [access_for(CONFIG, name, secrets={}, unavailable={}) for name in CONFIG.providers]

    def resolve(self, reference: str) -> ModelTarget:
        return target_for(CONFIG, reference, secrets={}, unavailable={})

    def window(self, target: ModelTarget) -> int:
        window = self.windows.get(target.reference, 1_000_000)
        if window < 0:
            raise RuntimeError("cannot log in")
        return window


class _Suggesting(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.models = _Models()
        self.health = ModelHealth()
        self.suggester = Suggester(self.models, self.health)
        self.lists: dict[str, Discovery] = {}
        self.asked: list[str] = []

        def discover(access: Any) -> Discovery:
            self.asked.append(access.provider)
            return self.lists.get(access.provider, Discovery(access.provider, problem="no"))

        patched = mock.patch.object(suggest, "discover", discover)
        patched.start()
        self.addCleanup(patched.stop)

    def need(self, kind: Kind = Kind.BUSY, **more: Any) -> Need:
        return Need(self.models.resolve("hydrogen"), Trouble(kind), **more)

    def set_up(self, kind: Kind = Kind.BUSY, **more: Any) -> list[str]:
        return [each.reference for each in self.suggester.set_up(self.need(kind, **more))]


class FromTheUsersOwn(_Suggesting):
    async def test_the_one_that_worked_last_comes_first(self) -> None:
        self.assertEqual(self.set_up(), ["neon", "qwen", "groq/llama"])
        await self.health.worked(LLAMA)
        self.assertEqual(self.set_up(), ["groq/llama", "neon", "qwen"])

    async def test_never_one_that_refused_lately(self) -> None:
        await self.health.failed(NEON, Trouble(Kind.REFUSED))
        self.assertEqual(self.set_up(), ["qwen", "groq/llama"])

    async def test_one_that_was_busy_comes_last(self) -> None:
        await self.health.failed(NEON, Trouble(Kind.BUSY))
        self.assertEqual(self.set_up(), ["qwen", "groq/llama", "neon"])

    def test_no_model_of_a_provider_that_cannot_be_reached(self) -> None:
        self.assertEqual(self.set_up(Kind.LOGIN), ["qwen", "groq/llama"])
        # No internet, most likely: the one on this computer first.
        self.assertEqual(self.set_up(Kind.OFFLINE), ["qwen", "groq/llama"])

    def test_only_one_the_chat_fits_in(self) -> None:
        self.models.windows = {QWEN: 32_000}
        self.assertEqual(self.set_up(tokens=50_000), ["neon", "groq/llama"])
        self.models.windows = {NEON: 2_000_000, QWEN: 32_000}
        self.assertEqual(self.set_up(Kind.TOO_LONG, window=1_000_000), ["neon"])

    def test_not_one_that_cannot_log_in(self) -> None:
        self.models.windows = {NEON: -1}
        self.assertEqual(self.set_up(), ["qwen", "groq/llama"])

    async def test_each_says_why(self) -> None:
        await self.health.worked(LLAMA)
        later = time.time() + 240
        with mock.patch.object(suggest.time, "time", lambda: later):
            said = {each.reference: each for each in self.suggester.set_up(self.need())}
        self.assertEqual(said["groq/llama"].note, "worked 4 minutes ago · Groq")
        self.assertEqual(said["neon"].note, "not tried yet")
        self.assertEqual(said["neon"].label, "Gemini 4 Neon")
        self.assertEqual(said["qwen"].note, "not tried yet · runs on this computer")


class FromWhatTheLoginsCanCall(_Suggesting):
    def _available(self, kind: Kind = Kind.BUSY) -> list[str]:
        return [each.reference for each in self.suggester.available(self.need(kind))]

    def test_full_sized_chat_models_newest_first(self) -> None:
        self.lists["vertex"] = Discovery(
            "vertex",
            models=(
                _listed("gemini-3.5-flash-lite"),
                _listed("gemini-3-flash-preview"),
                _listed("claude-opus-5"),
                _listed("gemini-3.5-flash"),
                _listed("gemini-4-hydrogen"),
                _listed("gemini-nano-banana-3"),
                _listed("text-embedding-005"),
                _listed("gemini-3.5-pro"),
                _listed("gemini-tiny", tools=False),
            ),
        )
        self.assertEqual(
            self._available(),
            [
                "vertex/gemini-3.5-flash",
                "vertex/gemini-3.5-pro",
                "vertex/gemini-3-flash-preview",
                "vertex/gemini-3.5-flash-lite",
                "vertex/claude-opus-5",
            ],
        )

    def test_only_what_the_account_can_call_now(self) -> None:
        self.lists["vertex"] = Discovery(
            "vertex",
            models=(
                _listed("gemini-a", Availability.NOT_IN_REGION, note="it is at global"),
                _listed("gemini-b", Availability.NEEDS_QUOTA),
                _listed("gemini-c", Availability.UNKNOWN, note="enable it first"),
                _listed("gemini-d", Availability.UNKNOWN),
            ),
        )
        self.assertEqual(self._available(), ["vertex/gemini-d"])

    def test_a_dated_copy_is_not_a_second_model(self) -> None:
        models = (_listed("llama-4"), _listed("llama-4-2026-01-09"), _listed("qwen-3-20260101"))
        self.lists["groq"] = Discovery("groq", models=models)
        self.assertEqual(self._available(), ["groq/llama-4", "groq/qwen-3-20260101"])

    async def test_not_one_that_failed_lately(self) -> None:
        self.lists["groq"] = Discovery("groq", models=(_listed("a"), _listed("b")))
        await self.health.failed("groq/a", Trouble(Kind.BUSY))
        self.assertEqual(self._available(), ["groq/b"])

    def test_a_provider_out_of_reach_is_not_asked(self) -> None:
        self._available(Kind.LOGIN)
        self.assertEqual(self.asked, ["groq", "ollama"])

    def test_a_list_is_asked_for_once(self) -> None:
        self.lists["groq"] = Discovery("groq", models=(_listed("a"),))
        self._available()
        self.asked.clear()
        self.assertEqual(self._available(), ["groq/a"])
        self.assertNotIn("groq", self.asked)

    def test_a_provider_that_breaks_costs_only_its_own_models(self) -> None:
        self.lists["groq"] = Discovery("groq", models=(_listed("a"),))
        listing = suggest.discover

        def discover(access: Any) -> Discovery:
            if access.provider == "vertex":
                raise RuntimeError("no network")
            return listing(access)

        with mock.patch.object(suggest, "discover", discover):
            self.assertEqual(self._available(), ["groq/a"])


class OneModelInTwoPlaces(_Suggesting):
    """A provider can refuse a model in one location and serve it in another."""

    async def test_each_has_its_own_record(self) -> None:
        moved = _moved("neon", "us")
        self.models.resolve = lambda ref: (
            moved if ref == "neon-us" else _Models.resolve(self.models, ref)
        )
        self.models.references = lambda: ["neon", "neon-us"]
        self.assertEqual(moved.served_as, "vertex/gemini-4-neon@us")
        await self.health.failed(NEON, Trouble(Kind.REFUSED))
        need = Need(self.models.resolve("neon"), Trouble(Kind.REFUSED))
        offered = self.suggester.set_up(need)
        self.assertEqual(
            [(s.reference, s.label) for s in offered],
            [("neon-us", "Gemini 4 Neon in United States")],
        )


def _moved(alias: str, location: str) -> ModelTarget:
    target = target_for(CONFIG, alias, secrets={}, unavailable={})
    return replace(target, entry=target.entry.model_copy(update={"location": location}))


if __name__ == "__main__":
    unittest.main()
