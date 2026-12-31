"""What a background task found comes back whole, and wakes its conversation once."""

from __future__ import annotations

import time
import unittest

from yuyutsava.async_subagents.launch_index import LaunchIndex
from yuyutsava.async_subagents.mirror import AsyncTaskMirror, MirroredTask
from yuyutsava.async_subagents.prompt_policy import BACKGROUND_WORK, BackgroundWorkPolicy
from yuyutsava.async_subagents.results import WHOLE_CHARS, BackgroundResults, artifact_ids
from yuyutsava.policy.builtin.inbox import Inbox
from yuyutsava.policy.types import ModelCall
from yuyutsava.text import is_internal


class _Store:
    def __init__(self) -> None:
        self.kept: dict[str, str] = {}

    async def put(self, thread_id: str, tool_name: str, content: str) -> str:
        self.kept["art_1"] = content
        return "art_1"


class ComingBack(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.mirror, self.launches, self.inbox = AsyncTaskMirror(), LaunchIndex(), Inbox()
        self.store = _Store()
        self.shown: list[tuple[int, bool, str]] = []
        self.results = BackgroundResults(
            self.mirror,
            self.launches,
            self.inbox,
            store=self.store,
            on_result=lambda rec, task, ok, reply: self.shown.append((rec.number, ok, reply)),
        )

    async def start(self, *names: str, turn: int = 1) -> None:
        now = time.time()
        for name in names:
            self.launches.record(name, "chat", "cli", batch=turn)
            await self.mirror.upsert(
                MirroredTask(name, "general-purpose", "g", f"look into {name}", "running", now, now)
            )

    async def finish(self, name: str, reply: str, *, ok: bool = True) -> None:
        task = await self.mirror.set_status(name, "success" if ok else "error", summary=reply)
        await self.results(task, ok, reply)

    def told(self) -> list[str]:
        return [a.message.content for a in self.inbox.take("chat")]

    async def test_three_started_together_are_one_wake_up(self) -> None:
        await self.start("a", "b", "c")
        await self.finish("b", "found b")
        await self.finish("a", "found a")
        self.assertFalse(any(x.wakes for x in self.inbox.waiting("chat")))
        self.assertEqual(self.shown, [(2, True, "found b"), (1, True, "found a")])
        await self.finish("c", "found c")
        self.assertEqual([x.wakes for x in self.inbox.waiting("chat")], [False, False, True])
        told = self.told()
        self.assertIn("Still running, started together with it: task 1, 3.", told[0])
        self.assertIn("Go on with what the user asked for", told[2])
        self.assertTrue(all("not from the user" in t for t in told))

    async def test_a_later_group_does_not_hold_up_an_earlier_one(self) -> None:
        await self.start("a", turn=1)
        await self.start("b", turn=2)
        await self.finish("a", "found a")
        self.assertTrue(self.inbox.waiting("chat")[0].wakes)

    async def test_a_failed_one_says_why_and_holds_nothing_up(self) -> None:
        await self.start("a", "b")
        await self.finish("a", "no internet", ok=False)
        await self.finish("b", "found b")
        told = self.told()
        self.assertIn("did not finish (error)", told[0])
        self.assertIn("no internet", told[0])
        self.assertIn("Start it again only if a second try can work", told[0])

    async def test_a_long_reply_arrives_without_a_missing_character(self) -> None:
        await self.start("a")
        reply = "x" * 20_000 + "the end"
        await self.finish("a", reply)
        self.assertEqual(self.shown[0][2], reply)
        self.assertIn(reply, self.told()[0])

    async def test_a_very_long_one_is_kept_whole_and_read_in_parts(self) -> None:
        await self.start("a")
        reply = "y" * (WHOLE_CHARS + 1)
        await self.finish("a", reply)
        self.assertEqual(self.store.kept["art_1"], reply)
        self.assertIn('ctx_fetch_artifact("art_1")', self.told()[0])
        self.assertEqual(self.shown[0][2], reply, "the person sees it all")

    async def test_stopping_the_last_one_wakes_for_what_the_others_found(self) -> None:
        await self.start("a", "b")
        await self.finish("a", "found a")
        await self.mirror.set_status("b", "cancelled")
        self.results.stopped(self.launches.get("b"), self.mirror.get("b"))
        waiting = self.inbox.waiting("chat")
        self.assertTrue(waiting[-1].wakes)
        self.assertIn("The user stopped task 2", waiting[-1].message.content)

    async def test_stopping_the_only_one_wakes_nobody(self) -> None:
        await self.start("a")
        await self.mirror.set_status("a", "cancelled")
        self.results.stopped(self.launches.get("a"), self.mirror.get("a"))
        self.assertFalse(self.inbox.waiting("chat")[0].wakes)

    async def test_the_note_is_not_shown_as_something_the_user_wrote(self) -> None:
        await self.start("a")
        await self.finish("a", "found")
        self.assertTrue(is_internal(self.inbox.take("chat")[0].message.additional_kwargs))

    def test_what_it_made_is_named(self) -> None:
        self.assertEqual(
            artifact_ids("Done.\n\nARTIFACTS: art_1, art_2, art_1"), ["art_1", "art_2"]
        )
        self.assertEqual(artifact_ids("no trailer"), [])


class Numbers(unittest.TestCase):
    def test_each_conversation_counts_its_own_and_a_repeat_is_no_new_task(self) -> None:
        index = LaunchIndex()
        for task, chat in (("a", "x"), ("b", "y"), ("c", "x"), ("a", "x")):
            index.record(task, chat)
        self.assertEqual([(r.task_id, r.number) for r in index.of("x")], [("a", 1), ("c", 2)])
        self.assertEqual(index.get("b").number, 1)


class WhatTheModelIsTold(unittest.IsolatedAsyncioTestCase):
    async def test_our_words_replace_deepagents_and_its_roster_stays(self) -> None:
        from deepagents.middleware.async_subagents import ASYNC_TASK_SYSTEM_PROMPT

        theirs = (
            f"{ASYNC_TASK_SYSTEM_PROMPT}\n\nAvailable async subagent types:\n\n- helper-bg: helps"
        )
        call = ModelCall(system_texts=("our prompt", theirs), has_system_prompt=True)
        await BackgroundWorkPolicy().revise_model_call(call)
        self.assertEqual(list(call.rewritten), [1])
        self.assertTrue(call.rewritten[1].startswith(BACKGROUND_WORK))
        self.assertIn("- helper-bg: helps", call.rewritten[1])
        self.assertNotIn("Always show the full task_id", call.rewritten[1])


if __name__ == "__main__":
    unittest.main()
