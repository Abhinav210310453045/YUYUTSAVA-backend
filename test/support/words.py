"""A stand-in for the small model that writes search words."""

from __future__ import annotations

from collections.abc import Sequence


class FakeWords:
    """Answers from *known* (a word in the text -> its search words), and keeps
    every batch it was asked."""

    def __init__(self, known: dict[str, str] | None = None, *, fail: Exception | None = None):
        self.known = known or {}
        self.fail = fail
        self.asked: list[list[str]] = []

    async def __call__(self, texts: Sequence[str]) -> list[str]:
        self.asked.append(list(texts))
        if self.fail is not None:
            raise self.fail
        return [next((w for key, w in self.known.items() if key in text), "") for text in texts]
