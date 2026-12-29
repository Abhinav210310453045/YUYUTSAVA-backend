"""A watched call whose model fails: who is asked, what is tried, and when it ends.

The calls are plain functions and the waits take no time. The same thing through real
SDKs and a real agent is in ``test/llm/fake_wire/test_rescue_on_the_wire.py``.
"""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest import mock

from google.api_core import exceptions as google

from yuyutsava.llm import rescue
from yuyutsava.llm.config.loader import load_text
from yuyutsava.llm.desk import Answer, Desk, Do, Seat
from yuyutsava.llm.failures import ModelGaveUp
from yuyutsava.llm.quirks import retrying
from yuyutsava.llm.rescue import Calls, Rescue
from yuyutsava.llm.suggest import Need, Suggestion
from yuyutsava.llm.target import target_for

CONFIG = load_text(
    'version = 1\n[defaults]\nmodel = "vertex/hydrogen"\n'
    '[providers.vertex]\ntype = "vertex"\nproject = "p"\nlocation = "global"\n'
    'auth = { method = "access_token", token = "secret:k" }\n'
)
BUSY = google.ResourceExhausted("429 quota")
REFUSED = google.PermissionDenied("It needs a paid billing account.")
FLASH = Suggestion("vertex/flash", "Flash", "worked 4 minutes ago")
NEON = Suggestion("vertex/neon", "Neon", "not tried yet")


def _pin(reference: str) -> Any:
    return SimpleNamespace(target=target_for(CONFIG, reference, secrets={}, unavailable={}))


class _Hangs:
    """A call that goes nowhere until it is cancelled."""


class _Suggester:
    def __init__(self) -> None:
        self.needs: list[Need] = []
        self.own, self.others = [FLASH], [FLASH, NEON]

    def set_up(self, need: Need) -> list[Suggestion]:
        self.needs.append(need)
        return self.own

    def available(self, _need: Need) -> list[Suggestion]:
        return self.others


class _Rescuing(unittest.IsolatedAsyncioTestCase):
    """Each model has a script: errors to raise, ``_Hangs``, and past its end, an answer."""

    def setUp(self) -> None:
        self.scripts: dict[str, list[Any]] = {}
        self.made: list[str] = []
        self.dropped: list[str] = []
        self.remembered: list[str] = []
        self.screen: list[dict[str, Any]] = []
        #: What the user does each time the screen changes.
        self.user: Callable[[dict[str, Any]], Answer | None] = lambda _case: None
        self.suggester = _Suggester()
        self.desk = Desk()
        self.waits: list[int] = []

        def wait_before(attempt: int, _trouble: Any) -> float:
            self.waits.append(attempt)
            return 0.0

        for patched in (
            mock.patch.object(rescue, "wait_before", wait_before),
            mock.patch.object(retrying, "_asleep", mock.AsyncMock()),
        ):
            patched.start()
            self.addCleanup(patched.stop)

    async def tell(self, case: dict[str, Any]) -> None:
        self.screen.append(case)
        answer = self.user(case)
        if answer is not None:
            self.desk.answer("t", case["case"], answer)

    async def make(self, pin: Any) -> str:
        name = pin.target.model
        self.made.append(name)
        script = self.scripts.get(name, [])
        step = script.pop(0) if script else None
        if step is _Hangs:
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                self.dropped.append(name)
                raise
        if step is not None:
            raise step
        return f"{name} answers"

    async def remember(self, reference: str) -> None:
        self.remembered.append(reference)

    def rescue(self, seat: Seat, model: str = "vertex/hydrogen") -> Rescue:
        calls = Calls(
            make=self.make,
            move=lambda _pin_, reference: _pin(reference),
            remember=self.remember,
            need=lambda pin, trouble: Need(pin.target, trouble),
            suggester=self.suggester,
        )
        return Rescue(seat, calls, _pin(model))

    async def run_one(self) -> str:
        with self.desk.attended("t", self.tell) as seat:
            return await asyncio.wait_for(self.rescue(seat).run(), 5)

    def states(self) -> list[str]:
        seen = [case["state"] for case in self.screen]
        return [state for i, state in enumerate(seen) if i == 0 or seen[i - 1] != state]


class WhenNothingIsWrong(_Rescuing):
    async def test_nothing_is_shown(self) -> None:
        self.assertEqual(await self.run_one(), "hydrogen answers")
        self.assertEqual((self.made, self.screen), (["hydrogen"], []))

    async def test_a_bug_is_not_a_models_failure(self) -> None:
        self.scripts["hydrogen"] = [ValueError("bad tool schema")]
        with self.assertRaisesRegex(ValueError, "bad tool schema"):
            await self.run_one()
        self.assertEqual(self.screen, [])


class WhileTheUserDecides(_Rescuing):
    async def test_the_same_model_is_tried_again_and_its_answer_closes_the_prompt(self) -> None:
        self.scripts["hydrogen"] = [BUSY, BUSY, BUSY]
        self.assertEqual(await self.run_one(), "hydrogen answers")
        self.assertEqual(self.states(), ["asking", "over"])
        self.assertEqual(self.screen[-1]["outcome"], "answered")
        self.assertEqual(self.waits, [0, 1, 2])
        self.assertEqual(self.remembered, [])

    async def test_the_prompt_opens_with_something_to_offer(self) -> None:
        self.scripts["hydrogen"] = [BUSY]
        await self.run_one()
        first = self.screen[0]
        self.assertEqual(first["title"], "Hydrogen is busy")
        self.assertTrue(first["text"].endswith("Your message is safe."), first["text"])
        self.assertTrue(first["can_wait"])
        self.assertEqual(first["suggestions"][0], FLASH.wire())

    async def test_more_to_choose_from_joins_below(self) -> None:
        self.scripts["hydrogen"] = [BUSY, _Hangs]
        self.user = lambda case: None if case["searching"] else Answer(Do.STOP)
        with self.assertRaises(ModelGaveUp):
            await self.run_one()
        labels = [each["label"] for each in self.screen[-1]["suggestions"]]
        self.assertEqual(labels, ["Flash", "Neon"])

    async def test_a_refusal_is_not_tried_again_by_itself(self) -> None:
        self.scripts["hydrogen"] = [REFUSED]
        task = asyncio.create_task(self.run_one())
        await asyncio.sleep(0.05)
        self.assertEqual(self.made, ["hydrogen"])
        self.assertIsNone(self.screen[-1]["next_try"])
        self.assertFalse(self.screen[-1]["can_wait"])
        self.assertIn("It needs a paid billing account.", self.screen[-1]["text"])
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_it_stops_trying_after_a_while_and_the_prompt_stays(self) -> None:
        self.scripts["hydrogen"] = [BUSY, BUSY]
        with mock.patch.object(rescue, "_KEEP_TRYING_SEC", 0.0):
            task = asyncio.create_task(self.run_one())
            await asyncio.sleep(0.05)
        self.assertEqual(self.made, ["hydrogen"])
        self.assertEqual(self.screen[-1]["state"], "asking")
        self.assertTrue(self.desk.answer("t", self.screen[-1]["case"], Answer(Do.KEEP)))
        self.assertEqual(await task, "hydrogen answers")


class KeepTrying(_Rescuing):
    async def test_takes_one_line_until_it_answers(self) -> None:
        self.scripts["hydrogen"] = [BUSY] * 4
        self.user = lambda case: Answer(Do.KEEP) if case["state"] == "asking" else None
        self.assertEqual(await self.run_one(), "hydrogen answers")
        self.assertEqual(self.states(), ["asking", "trying", "over"])

    async def test_on_a_refusal_tries_now_and_asks_again(self) -> None:
        self.scripts["hydrogen"] = [REFUSED, REFUSED]
        said = [Answer(Do.KEEP), Answer(Do.STOP)]
        self.user = lambda case: said[case["tries"]] if case["state"] == "asking" else None
        with self.assertRaises(ModelGaveUp):
            await self.run_one()
        self.assertEqual(self.made, ["hydrogen", "hydrogen"])
        self.assertEqual(self.states(), ["asking", "trying", "asking", "over"])


class AnotherModel(_Rescuing):
    def picks(self, reference: str, *, when: str = "asking") -> None:
        picked: list[bool] = []

        def user(case: dict[str, Any]) -> Answer | None:
            if case["state"] == when and not picked:
                picked.append(True)
                return Answer(Do.USE, reference)
            return None

        self.user = user

    async def test_carries_on_the_same_call_and_is_kept(self) -> None:
        self.scripts["hydrogen"] = [REFUSED]
        self.picks("vertex/flash")
        self.assertEqual(await self.run_one(), "flash answers")
        self.assertEqual(self.made, ["hydrogen", "flash"])
        self.assertEqual(self.states(), ["asking", "switching", "over"])
        self.assertEqual(self.screen[-1]["outcome"], "switched")
        self.assertEqual(self.screen[-1]["model"], {"ref": "vertex/flash", "label": "Flash"})
        self.assertEqual(self.remembered, ["vertex/flash"])

    async def test_that_cannot_be_kept_still_answers(self) -> None:
        self.scripts["hydrogen"] = [REFUSED]
        self.picks("vertex/flash")
        broken = mock.AsyncMock(side_effect=OSError("disk full"))
        with mock.patch.object(self, "remember", broken):
            self.assertEqual(await self.run_one(), "flash answers")
        self.assertEqual(self.screen[-1]["outcome"], "switched")

    async def test_does_not_wait_for_a_try_that_hangs(self) -> None:
        self.scripts["hydrogen"] = [BUSY, _Hangs]
        self.user = lambda case: (
            Answer(Do.USE, "vertex/flash") if case["trying"] and case["state"] == "asking" else None
        )
        self.assertEqual(await self.run_one(), "flash answers")
        self.assertEqual(self.dropped, ["hydrogen"])

    async def test_clicked_twice_is_asked_once(self) -> None:
        self.scripts = {"hydrogen": [REFUSED], "flash": [_Hangs]}
        self.user = lambda case: (
            Answer(Do.USE, "vertex/flash") if case["state"] in ("asking", "switching") else None
        )
        task = asyncio.create_task(self.run_one())
        await asyncio.sleep(0.05)
        self.assertEqual(self.made, ["hydrogen", "flash"])
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_that_fails_too_is_the_one_asked_about(self) -> None:
        self.scripts = {"hydrogen": [REFUSED], "flash": [REFUSED]}
        self.picks("vertex/flash")
        task = asyncio.create_task(self.run_one())
        await asyncio.sleep(0.05)
        self.assertEqual(self.screen[-1]["title"], "Your account can't use Flash")
        self.assertEqual(self.screen[-1]["state"], "asking")
        self.assertEqual(self.suggester.needs[-1].target.model, "flash")
        self.assertEqual(self.remembered, [])
        self.desk.answer("t", self.screen[-1]["case"], Answer(Do.USE, "vertex/neon"))
        self.assertEqual(await task, "neon answers")
        self.assertEqual(self.remembered, ["vertex/neon"])

    async def test_that_does_not_exist_leaves_the_prompt_up(self) -> None:
        self.scripts["hydrogen"] = [REFUSED]
        self.picks("nowhere/x")
        task = asyncio.create_task(self.run_one())
        await asyncio.sleep(0.05)
        self.assertEqual(self.screen[-1]["state"], "asking")
        self.desk.answer("t", self.screen[-1]["case"], Answer(Do.USE, "vertex/flash"))
        self.assertEqual(await task, "flash answers")


class Stop(_Rescuing):
    async def test_ends_the_turn_and_everything_it_started(self) -> None:
        self.scripts["hydrogen"] = [BUSY, _Hangs]
        self.user = lambda case: Answer(Do.STOP) if case["trying"] else None
        with self.assertRaises(ModelGaveUp) as caught:
            await self.run_one()
        self.assertEqual(caught.exception.words.title, "Hydrogen is busy")
        self.assertEqual(self.screen[-1]["outcome"], "stopped")
        self.assertEqual(self.dropped, ["hydrogen"])

    async def test_holds_for_the_rest_of_the_turn(self) -> None:
        """An agent whose helper was stopped is told the helper failed, and would carry on."""
        self.scripts["hydrogen"] = [REFUSED]
        self.user = lambda _case: Answer(Do.STOP)
        with self.desk.attended("t", self.tell) as seat:
            for _ in range(2):
                with self.assertRaises(ModelGaveUp):
                    await self.rescue(seat).run()
        self.assertEqual(self.made, ["hydrogen"])

    async def test_cancelling_the_turn_takes_the_prompt_away(self) -> None:
        self.scripts["hydrogen"] = [BUSY, _Hangs]
        task = asyncio.create_task(self.run_one())
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.screen[-1]["state"], "over")
        self.assertEqual(self.dropped, ["hydrogen"])
        self.assertEqual(asyncio.all_tasks(), {asyncio.current_task()})


class SeveralHelpersAtOnce(_Rescuing):
    async def test_share_one_prompt_and_its_answer(self) -> None:
        self.scripts["hydrogen"] = [REFUSED] * 3
        self.user = lambda case: (
            Answer(Do.USE, "vertex/flash") if case["state"] == "asking" else None
        )
        with self.desk.attended("t", self.tell) as seat:
            answers = await asyncio.gather(*(self.rescue(seat).run() for _ in range(3)))
        self.assertEqual(answers, ["flash answers"] * 3)
        self.assertEqual(len({case["case"] for case in self.screen}), 1)


class TheDesk(_Rescuing):
    async def test_an_answer_to_a_prompt_that_is_gone_changes_nothing(self) -> None:
        self.scripts["hydrogen"] = [BUSY]
        await self.run_one()
        self.assertFalse(self.desk.answer("t", self.screen[0]["case"], Answer(Do.STOP)))

    async def test_a_screen_that_cannot_show_it_does_not_stop_the_call(self) -> None:
        self.scripts["hydrogen"] = [BUSY, BUSY]
        broken = mock.AsyncMock(side_effect=RuntimeError("socket closed"))
        with self.desk.attended("t", broken) as seat:
            self.assertEqual(await self.rescue(seat).run(), "hydrogen answers")

    async def test_nobody_is_watching_once_the_turn_is_over(self) -> None:
        with self.desk.attended("t", self.tell):
            self.assertIsNotNone(self.desk.seat("t"))
        self.assertIsNone(self.desk.seat("t"))


if __name__ == "__main__":
    unittest.main()
