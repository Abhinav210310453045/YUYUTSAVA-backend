"""Pydantic schema for the chat home's headline and starters."""

from __future__ import annotations

from pydantic import BaseModel, Field


class StartersOut(BaseModel):
    headline: str = Field(description="One short line for under the greeting")
    starters: list[str] = Field(description="Things to ask, as the person would type them")
    refreshing: bool = Field(
        False, description="A newer version is being written; ask again shortly"
    )
