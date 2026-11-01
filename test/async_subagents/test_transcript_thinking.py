"""A background task's transcript keeps what it thought and what that cost."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from yuyutsava.async_subagents.watcher.parsing import transcript_rows


def _reply(**extra) -> dict:
    return {
        "type": "ai",
        "content": [{"type": "thinking", "thinking": "Hm"}, {"type": "text", "text": "Done"}],
        **extra,
    }


def test_a_stored_message_gives_a_thinking_row_before_its_words() -> None:
    usage = {"output_token_details": {"reasoning": 90}}
    rows = transcript_rows({"messages": [_reply(usage_metadata=usage)]})
    assert rows == [
        {"role": "thinking", "text": "Hm", "tokens": 90, "exact": True},
        {"role": "assistant", "text": "Done"},
    ]


def test_a_message_object_reads_the_same() -> None:
    message = AIMessage(content=[{"type": "thinking", "thinking": "Hm"}, "Done"])
    rows = transcript_rows({"messages": [message]})
    assert rows[0]["role"] == "thinking"


def test_no_count_is_marked_as_an_estimate() -> None:
    [thought, _] = transcript_rows({"messages": [_reply()]})
    assert thought["exact"] is False
