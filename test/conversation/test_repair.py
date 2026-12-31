"""A conversation cannot be left in a state the model refuses to continue from.

Reconstructed from a real wedged thread (`ui-1789323666-…`, 13 Sep). The user
sent a message while `tr_run_python` was running; LangGraph cancelled the tool
task and fabricated a `status="success"` result whose body said "cancelled".
Every call after that returned `finish_reason: STOP` with `output_tokens: 0`,
empty content and no tool calls — four messages, ~70,000 input tokens each, and
not one word back.

These pin the repair and the contract around it:

* the fabricated result is found and rewritten as an explicit error;
* the message **id is preserved**, because `add_messages` merges by id and a
  fresh id would append a second result for one call;
* a clean history is left completely alone;
* the wording differs by cause — "the user interjected, nothing ran" is not
  the same instruction as "consent was never given";
* the empty-output warnings are `notice`, not `log`, because a `log` is
  droppable and this one was dropped four times.

Run:  .venv/bin/python -m pytest test/conversation/test_repair.py
"""

from __future__ import annotations

import asyncio
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from yuyutsava.conversation.recovery import recover_empty_turn
from yuyutsava.conversation.repair import (
    CANCELLED_TOOL_MARKER,
    Cause,
    diagnose,
    needs_repair,
    repair_orphan_tool_calls,
    rewrite,
)
from yuyutsava.text import is_internal

#: The exact content LangGraph wrote into the wedged thread.
WEDGED_BODY = (
    "Tool call tr_run_python with id e22ccd65-22a8-463a-9c16-bce6e437d2b0 "
    "was cancelled - another message came in before it could be completed."
)


def wedged_history() -> list:
    """The message shape recovered from the real thread, in order."""
    return [
        HumanMessage(content="can we do it through CUA"),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "e22ccd65-22a8-463a-9c16-bce6e437d2b0",
                    "name": "tr_run_python",
                    "args": {"script_path": "/tmp/scrape_all_songs.py"},
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            id="msg-tool-1",
            tool_call_id="e22ccd65-22a8-463a-9c16-bce6e437d2b0",
            name="tr_run_python",
            status="success",
            content=WEDGED_BODY,
        ),
        HumanMessage(content="you have been just opening the app on browser"),
    ]


class Detection(unittest.TestCase):
    def test_the_real_wedged_history_is_detected(self):
        self.assertTrue(needs_repair(wedged_history()))

    def test_the_marker_still_matches_what_the_framework_writes(self):
        # If LangGraph rewords this, detection silently stops working and
        # threads wedge again. Fail loudly here instead.
        self.assertIn(CANCELLED_TOOL_MARKER, WEDGED_BODY)

    def test_a_clean_history_needs_nothing(self):
        clean = [HumanMessage(content="hi"), AIMessage(content="hello")]
        self.assertFalse(needs_repair(clean))
        self.assertEqual(rewrite(clean, Cause.INTERRUPTED_BY_USER), [])

    def test_a_successful_tool_result_is_never_rewritten(self):
        # It IS reported as an unclosed turn — the assistant never got to say
        # what it concluded — but the result itself must not be touched.
        msgs = [
            ToolMessage(
                id="t", tool_call_id="c", name="tr_ls", status="success", content='{"status": "ok"}'
            )
        ]
        found = diagnose(msgs)
        self.assertEqual(found.cancelled, ())
        self.assertEqual(found.dangling, ())
        self.assertTrue(found.unclosed_turn)
        # Nothing to repair if the turn is not ours to close (a resume).
        self.assertFalse(needs_repair(msgs, close_turn=False))

    def test_non_string_content_does_not_crash_detection(self):
        msgs = [
            ToolMessage(
                id="t", tool_call_id="c", name="x", content=[{"type": "text", "text": "hi"}]
            )
        ]
        self.assertEqual(diagnose(msgs).cancelled, ())


class Rewriting(unittest.TestCase):
    def test_the_fabricated_success_becomes_an_explicit_error(self):
        out = rewrite(wedged_history(), Cause.INTERRUPTED_BY_USER)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].status, "error")
        self.assertNotIn(CANCELLED_TOOL_MARKER, out[0].content)

    def test_the_id_is_preserved_so_the_reducer_merges_in_place(self):
        # A new id would append a SECOND result for one tool call, which is a
        # worse history than the one being repaired.
        out = rewrite(wedged_history(), Cause.INTERRUPTED_BY_USER)
        self.assertEqual(out[0].id, "msg-tool-1")
        self.assertEqual(out[0].tool_call_id, "e22ccd65-22a8-463a-9c16-bce6e437d2b0")

    def test_the_tool_name_survives(self):
        out = rewrite(wedged_history(), Cause.INTERRUPTED_BY_USER)
        self.assertEqual(out[0].name, "tr_run_python")

    def test_an_interrupted_call_is_told_as_it_is(self):
        """Told "it did NOT run, call it again if the work is wanted", the model started
        three subagents over again and left the user's question unanswered."""
        body = rewrite(wedged_history(), Cause.INTERRUPTED_BY_USER)[0].content
        self.assertIn("STOPPED", body)
        self.assertIn("may have done part of its work", body)
        self.assertIn("Answer the user's new message first", body)
        self.assertIn("only if that message asks for the work to go on", body)
        # The model must not conclude the work happened.
        self.assertIn("Do NOT report it as done", body)

    def test_a_dead_session_says_consent_was_never_given(self):
        body = rewrite(wedged_history(), Cause.SESSION_ENDED)[0].content
        self.assertIn("DENIED", body)
        self.assertIn("re-propose", body)

    def test_the_two_causes_tell_different_stories(self):
        a = rewrite(wedged_history(), Cause.INTERRUPTED_BY_USER)[0].content
        b = rewrite(wedged_history(), Cause.SESSION_ENDED)[0].content
        self.assertNotEqual(a, b)

    def test_several_cancelled_calls_are_all_repaired(self):
        msgs = wedged_history() + [
            ToolMessage(
                id="msg-tool-2",
                tool_call_id="c2",
                name="tr_ls",
                status="success",
                content=WEDGED_BODY,
            ),
        ]
        out = rewrite(msgs, Cause.INTERRUPTED_BY_USER)
        rewritten = {m.id for m in out if isinstance(m, ToolMessage)}
        self.assertEqual(rewritten, {"msg-tool-1", "msg-tool-2"})


class _FakeAgent:
    """Minimal `aget_state`/`aupdate_state` surface, with failure modes."""

    def __init__(self, messages, *, read_fails=False, write_fails=False):
        self._messages = messages
        self.updates: list = []
        self.as_nodes: list = []
        self._read_fails = read_fails
        self._write_fails = write_fails

    async def aget_state(self, config):
        if self._read_fails:
            raise RuntimeError("checkpoint unreachable")
        return type("S", (), {"values": {"messages": self._messages}})()

    async def aupdate_state(self, config, update, as_node=None):
        if self._write_fails:
            raise RuntimeError("checkpoint read-only")
        self.updates.append(update)
        self.as_nodes.append(as_node)


class RepairingAThread(unittest.TestCase):
    def test_it_writes_the_patched_messages_back(self):
        agent = _FakeAgent(wedged_history())
        n = asyncio.run(repair_orphan_tool_calls(agent, "t1"))
        self.assertEqual(n, 1)
        self.assertEqual(len(agent.updates), 1)
        self.assertEqual(agent.updates[0]["messages"][0].status, "error")

    def test_a_clean_thread_is_not_written_to_at_all(self):
        agent = _FakeAgent([HumanMessage(content="hi")])
        self.assertEqual(asyncio.run(repair_orphan_tool_calls(agent, "t1")), 0)
        self.assertEqual(agent.updates, [])

    def test_an_unreadable_checkpoint_returns_zero_rather_than_raising(self):
        # The caller's next step is to tell the user something went wrong;
        # that must not itself be prevented by an exception here.
        agent = _FakeAgent(wedged_history(), read_fails=True)
        self.assertEqual(asyncio.run(repair_orphan_tool_calls(agent, "t1")), 0)

    def test_a_failed_write_returns_zero_rather_than_raising(self):
        agent = _FakeAgent(wedged_history(), write_fails=True)
        self.assertEqual(asyncio.run(repair_orphan_tool_calls(agent, "t1")), 0)


class EmptyOutputIsANotice(unittest.TestCase):
    """The warnings the app dropped are now an undroppable kind."""

    def test_streaming_emits_notice_not_log_for_an_empty_turn(self):
        import ast
        import inspect

        from yuyutsava.core import streaming

        # Parsed rather than substring-matched, so how a call happens to be
        # line-wrapped can neither break this check nor fake it.
        tree = ast.parse(inspect.getsource(streaming))

        def event_texts(kind: str) -> list[str]:
            """The string literals inside every ``StreamEvent(kind, ...)`` call."""
            texts = []
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "StreamEvent"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == kind
                ):
                    literals = [
                        n.value
                        for n in ast.walk(node)
                        if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    ]
                    texts.append(" ".join(literals))
            return texts

        self.assertTrue(any("Agent produced no output" in text for text in event_texts("notice")))
        # The old droppable form must be gone for this warning.
        self.assertFalse(any("Agent produced no output" in text for text in event_texts("log")))

    def test_the_kind_is_documented_with_the_distinction(self):
        from yuyutsava.core.streaming import StreamEvent

        self.assertIn("notice", StreamEvent.__doc__)
        self.assertIn("may never be", StreamEvent.__doc__)


# ----------------------------------------------------------------------
# 14 Sep: the graceful interrupt left the assistant's turn hanging open
# ----------------------------------------------------------------------


def interrupted_history() -> list:
    """The tail measured from thread ``cli-1789337564-…``, seq 6400-6401.

    The model opened its turn with a tool call, the tool answered — and the
    user's Ctrl+S message was about to be appended straight after the result,
    which is the shape that came back empty twice at ~61k input tokens.
    """
    return [
        HumanMessage(content="where is the turn driven"),
        AIMessage(
            content="",
            id="ai-6400",
            tool_calls=[
                {
                    "id": "2a294c14",
                    "name": "tr_grep",
                    "args": {"pattern": "(class |async def )"},
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            id="tool-6401",
            tool_call_id="2a294c14",
            name="tr_grep",
            status="success",
            content='{"status":"success","result":"167 matching lines"}',
        ),
    ]


class TheUnfinishedTurn(unittest.TestCase):
    """`repaired=0` was honest: neither earlier shape was present."""

    def test_the_old_checks_find_nothing_here(self):
        found = diagnose(interrupted_history())
        self.assertEqual(found.cancelled, ())
        self.assertEqual(found.dangling, ())

    def test_but_the_turn_is_reported_as_unclosed(self):
        self.assertTrue(diagnose(interrupted_history()).unclosed_turn)

    def test_the_repair_closes_it_with_an_assistant_message(self):
        out = rewrite(interrupted_history(), Cause.INTERRUPTED_BY_USER)
        self.assertEqual(len(out), 1)
        self.assertIsInstance(out[-1], AIMessage)
        self.assertIn("interrupted", out[-1].content)

    def test_the_closer_is_the_last_message_so_the_user_follows_a_model_turn(self):
        msgs = interrupted_history()
        msgs[-1] = ToolMessage(
            id="tool-x",
            tool_call_id="2a294c14",
            name="tr_grep",
            status="success",
            content=WEDGED_BODY,
        )
        out = rewrite(msgs, Cause.INTERRUPTED_BY_USER)
        # The rewritten tool result first, the closing turn last.
        self.assertIsInstance(out[0], ToolMessage)
        self.assertIsInstance(out[-1], AIMessage)

    def test_a_resume_does_not_declare_the_turn_interrupted(self):
        # Answering a permission prompt continues the SAME turn; saying it was
        # interrupted would be a lie the model then reasons from.
        out = rewrite(interrupted_history(), Cause.INTERRUPTED_BY_USER, close_turn=False)
        self.assertEqual(out, [])

    def test_a_history_ending_on_the_users_turn_is_already_closed(self):
        msgs = interrupted_history() + [HumanMessage(content="never mind")]
        self.assertFalse(diagnose(msgs).unclosed_turn)

    def test_the_two_causes_close_the_turn_differently(self):
        a = rewrite(interrupted_history(), Cause.INTERRUPTED_BY_USER)[-1].content
        b = rewrite(interrupted_history(), Cause.SESSION_ENDED)[-1].content
        self.assertNotEqual(a, b)
        self.assertIn("user stopped me", a)
        self.assertIn("session ended", b)


class EmptyAssistantMessages(unittest.TestCase):
    """An empty reply is poison, and it accumulates."""

    def test_an_empty_reply_is_removed_by_id(self):
        from langchain_core.messages import RemoveMessage

        msgs = interrupted_history() + [
            HumanMessage(content="no need to study web it is outdated"),
            AIMessage(content="", id="ai-6403"),
        ]
        out = rewrite(msgs, Cause.INTERRUPTED_BY_USER)
        removals = [m for m in out if isinstance(m, RemoveMessage)]
        self.assertEqual([m.id for m in removals], ["ai-6403"])

    def test_both_empty_replies_from_the_real_thread_are_removed(self):
        msgs = interrupted_history() + [
            HumanMessage(content="no need to study web it is outdated"),
            AIMessage(content="", id="ai-6403"),
            HumanMessage(content="get it now?"),
            AIMessage(content="", id="ai-6405"),
        ]
        self.assertEqual(list(diagnose(msgs).empty_assistant), ["ai-6403", "ai-6405"])

    def test_a_tool_calling_reply_with_no_text_is_normal_and_kept(self):
        # Every tool call in the wedged histories looks like this. Removing
        # them would destroy the conversation.
        self.assertEqual(diagnose(interrupted_history()).empty_assistant, ())

    def test_block_list_content_with_text_is_not_empty(self):
        msgs = [AIMessage(content=[{"type": "text", "text": "hello"}], id="a1")]
        self.assertEqual(diagnose(msgs).empty_assistant, ())

    def test_whitespace_only_content_is_empty(self):
        msgs = [AIMessage(content="   \n  ", id="a1")]
        self.assertEqual(list(diagnose(msgs).empty_assistant), ["a1"])

    def test_removals_come_before_anything_appended(self):

        msgs = wedged_history() + [
            AIMessage(content="", id="ai-empty"),
            ToolMessage(id="t9", tool_call_id="c9", name="tr_ls", status="success", content="ok"),
        ]
        out = rewrite(msgs, Cause.INTERRUPTED_BY_USER)
        kinds = [type(m).__name__ for m in out]
        self.assertLess(
            kinds.index("RemoveMessage"),
            kinds.index("AIMessage"),
            f"removals must precede appends, got {kinds}",
        )


class DanglingToolCalls(unittest.TestCase):
    """A hard cancel can leave a call with no result at all."""

    def _dangling(self) -> list:
        return [
            HumanMessage(content="run it"),
            AIMessage(
                content="",
                id="ai-1",
                tool_calls=[
                    {
                        "id": "call-1",
                        "name": "tr_run_python",
                        "args": {"script_path": "/tmp/x.py"},
                        "type": "tool_call",
                    }
                ],
            ),
        ]

    def test_a_call_with_no_result_anywhere_is_found(self):
        self.assertEqual(diagnose(self._dangling()).dangling, (("call-1", "tr_run_python"),))

    def test_a_result_is_synthesised_for_it(self):
        out = rewrite(self._dangling(), Cause.INTERRUPTED_BY_USER)
        tools = [m for m in out if isinstance(m, ToolMessage)]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].tool_call_id, "call-1")
        self.assertEqual(tools[0].status, "error")
        self.assertIn("has no result", tools[0].content)

    def test_the_synthesised_result_takes_a_fresh_id(self):
        # There is no existing message to merge with, so reusing the AI
        # message's id would clobber the call itself.
        out = rewrite(self._dangling(), Cause.INTERRUPTED_BY_USER)
        tools = [m for m in out if isinstance(m, ToolMessage)]
        self.assertNotEqual(tools[0].id, "ai-1")

    def test_an_answered_call_is_not_reported(self):
        self.assertEqual(diagnose(interrupted_history()).dangling, ())

    def test_one_answered_one_not_reports_only_the_orphan(self):
        msgs = [
            AIMessage(
                content="",
                id="ai-1",
                tool_calls=[
                    {"id": "a", "name": "tr_ls", "args": {}, "type": "tool_call"},
                    {"id": "b", "name": "tr_grep", "args": {}, "type": "tool_call"},
                ],
            ),
            ToolMessage(id="t-a", tool_call_id="a", name="tr_ls", status="success", content="ok"),
        ]
        self.assertEqual(diagnose(msgs).dangling, (("b", "tr_grep"),))


class AnEmptyTurnIsAlwaysRetried(unittest.TestCase):
    """The 14 Sep correction: `repaired=0` used to mean "give up".

    The log read ``(repaired=0) — surfaced to the user`` twice in a row, and
    the user's very next message went through untouched. The turn was
    recoverable and nothing tried.
    """

    def _run(self, messages):
        events: list = []
        drives: list = []

        async def drive(user_text, resume):
            drives.append((user_text, resume))
            return "recovered", 3

        final, steps = asyncio.run(
            recover_empty_turn(_FakeAgent(messages), "t-empty", events.append, drive)
        )
        return final, steps, events, drives

    def test_a_clean_history_still_gets_its_one_retry(self):
        final, steps, _events, drives = self._run([HumanMessage(content="hi")])
        self.assertEqual(final, "recovered")
        self.assertEqual(steps, 3)
        self.assertEqual(len(drives), 1, "exactly one retry, never a loop")

    def test_the_retry_sends_no_new_user_message(self):
        # Theirs is already in history; sending it twice makes the model
        # answer itself.
        _final, _steps, _events, drives = self._run([HumanMessage(content="hi")])
        self.assertEqual(drives[0], (None, None))

    def test_the_user_is_told_a_retry_is_happening(self):
        _final, _steps, events, _drives = self._run([HumanMessage(content="hi")])
        self.assertTrue(events, "silence is the one forbidden outcome")
        self.assertEqual(events[0].kind, "notice")
        self.assertIn("Retrying", events[0].data["text"])

    def test_a_repairable_history_says_what_it_repaired(self):
        _final, _steps, events, _drives = self._run(wedged_history())
        self.assertEqual(events[0].kind, "notice")
        self.assertIn("cancelled tool call", events[0].data["text"])

    def test_a_retry_ladder_that_stays_empty_ends_in_a_visible_error(self):
        events: list = []
        drives: list = []

        async def drive(user_text, resume):
            drives.append(user_text)
            return "", 1

        final, _steps = asyncio.run(
            recover_empty_turn(
                _FakeAgent([HumanMessage(content="hi")]), "t-empty", events.append, drive
            )
        )
        self.assertEqual(final, "")
        self.assertEqual(len(drives), 2, "a re-run and one nudge, never a loop")
        self.assertIsNone(drives[0])
        self.assertTrue(is_internal(drives[1].additional_kwargs))
        self.assertEqual(events[-1].data["level"], "error")
        self.assertIn("could not answer", events[-1].data["text"])
        self.assertNotIn("/new", events[-1].data["text"], "the app has no slash commands")

    def test_a_new_turn_closes_an_interrupted_one_but_a_resume_does_not(self):
        import inspect

        from yuyutsava.conversation.service import ConversationService

        src = inspect.getsource(ConversationService.run_turn)
        self.assertIn("close_turn=resume_value is None", src)


class AParkedCallIsNotBroken(unittest.TestCase):
    """Answering a question after a daemon restart resumes the graph on the call
    that asked it. Repaired as "dangling", it was marked cancelled, the answer
    went nowhere and the agent simply asked again."""

    def _parked(self) -> list:
        ask = {"id": "ask-1", "name": "tr_ask_user", "args": {}, "type": "tool_call"}
        return [HumanMessage(content="go"), AIMessage(content="", tool_calls=[ask])]

    def test_a_resume_leaves_it_alone(self):
        self.assertFalse(needs_repair(self._parked(), close_turn=False))
        self.assertEqual(rewrite(self._parked(), Cause.INTERRUPTED_BY_USER, close_turn=False), [])

    def test_a_new_message_still_repairs_it(self):
        self.assertTrue(needs_repair(self._parked()))
        patched = rewrite(self._parked(), Cause.INTERRUPTED_BY_USER)
        self.assertEqual(patched[0].tool_call_id, "ask-1")

    def test_a_resume_still_repairs_an_older_call(self):
        old = {"id": "old", "name": "tr_ls", "args": {}, "type": "tool_call"}
        history = [AIMessage(content="", tool_calls=[old]), *self._parked()]
        patched = rewrite(history, Cause.INTERRUPTED_BY_USER, close_turn=False)
        self.assertEqual([m.tool_call_id for m in patched], ["old"])


class TheResumePathStillWorks(unittest.TestCase):
    def test_the_cli_resume_helper_delegates_with_the_session_cause(self):
        import inspect

        from yuyutsava.cli import session_run

        src = inspect.getsource(session_run._patch_orphan_cancellations)
        self.assertIn("SESSION_ENDED", src)
        self.assertIn("repair_orphan_tool_calls", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
