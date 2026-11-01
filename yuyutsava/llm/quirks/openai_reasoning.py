"""An OpenAI-compatible host's reasoning, which ``ChatOpenAI`` throws away.

``ChatOpenAI`` reads ``content`` and ``tool_calls`` and nothing else, so every host's
reasoning is lost in both directions: ``reasoning``, ``reasoning_content`` and
``reasoning_details`` never reach a message, and never go back. On OpenRouter that
also loses what a model needs to carry on through a tool loop.

## Keeping it

Each chunk's fields go on the message exactly as they arrived, as a list of raw
deltas, because LangChain's chunk merge corrupts them otherwise: it concatenates
``format`` with itself, joins ``data`` into a block of another type, and raises on
``reasoning`` when one chunk has a string and the next a dict. A list simply grows.

## Sending it back

Only the fields the map allows for this host (:attr:`Style.echo`), because some
hosts refuse fields they did not ask for. The deltas are joined back into what the
model sent, by ``(index, type)``, in order: the docs are firm that the sequence
must match. Another model's turns go through
:func:`~yuyutsava.llm.quirks.history_portable.portable`, which drops all of this,
so nothing crosses from one provider to another.

Inert on the Responses API, which keeps reasoning itself.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any

from yuyutsava.text import HOST_REASONING

_FIELDS = ("reasoning", "reasoning_content", "reasoning_details", "thinking")
#: Fields of a ``reasoning_details`` item that arrive in pieces. The rest repeat.
_JOINED = ("text", "summary", "data", "signature")


def _host_fields(delta: Mapping[str, Any]) -> dict[str, Any]:
    """The reasoning fields a host put on one delta or message."""
    return {name: delta[name] for name in _FIELDS if delta.get(name)}


def _joined_details(items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Streamed ``reasoning_details`` back into the blocks the model wrote."""
    blocks: dict[tuple[Any, Any], dict[str, Any]] = {}
    for item in items:
        block = blocks.setdefault((item.get("index"), item.get("type")), {})
        for name, value in item.items():
            if name in _JOINED and isinstance(value, str):
                block[name] = block.get(name, "") + value
            else:
                block.setdefault(name, value)
    return list(blocks.values())


def echoed(deltas: Iterable[Mapping[str, Any]], allowed: tuple[str, ...]) -> dict[str, Any]:
    """What goes back on an assistant message: the *allowed* fields of *deltas*, whole."""
    deltas = list(deltas)
    fields: dict[str, Any] = {}
    for name in allowed:
        if name == "reasoning_details":
            items = [item for delta in deltas for item in delta.get(name) or ()]
            if items:
                fields[name] = _joined_details(items)
        else:
            text = "".join(str(delta.get(name) or "") for delta in deltas)
            if text:
                fields[name] = text
    return fields


class _ReasoningMixin:
    """Keeps a host's reasoning on the message, and sends back what the map allows."""

    def _yy_echo(self) -> tuple[str, ...]:
        return ()

    def _convert_chunk_to_generation_chunk(
        self, chunk: dict, default_chunk_class: type, base_generation_info: dict | None
    ) -> Any:
        generation = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info
        )
        choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices") or ()
        delta = (choices[0].get("delta") if choices else None) or {}
        fields = _host_fields(delta)
        if generation is not None and fields:
            generation.message.additional_kwargs[HOST_REASONING] = [fields]
        return generation

    def _create_chat_result(self, response: Any, generation_info: dict | None = None) -> Any:
        result = super()._create_chat_result(response, generation_info)
        raw = response if isinstance(response, dict) else response.model_dump()
        for generation, choice in zip(result.generations, raw.get("choices") or (), strict=False):
            fields = _host_fields(choice.get("message") or {})
            if fields:
                generation.message.additional_kwargs[HOST_REASONING] = [fields]
        return result

    def _get_request_payload(self, input_: Any, *, stop: Any = None, **kwargs: Any) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        allowed = self._yy_echo()
        if not allowed or "messages" not in payload:
            return payload
        messages = self._convert_input(input_).to_messages()
        if len(messages) != len(payload["messages"]):
            return payload
        for message, sent in zip(messages, payload["messages"], strict=True):
            deltas = message.additional_kwargs.get(HOST_REASONING)
            if deltas and sent.get("role") == "assistant":
                sent.update(echoed(deltas, allowed))
        return payload


@lru_cache(maxsize=None)
def reasoning_safe(base: type, echo: tuple[str, ...] = ()) -> type:
    """``base`` re-based to keep a host's reasoning, and send back the *echo* fields.

    Cached for the same reason as the sibling quirks: one stable class per base
    keeps ``isinstance``, pickling and identity intact.
    """
    return type(
        f"ReasoningSafe{base.__name__}",
        (_ReasoningMixin, base),
        {"_yy_echo": lambda self: echo},
    )


__all__ = ["echoed", "reasoning_safe"]
