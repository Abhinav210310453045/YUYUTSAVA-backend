"""
Typed interrupt payload models passed to LangGraph's interrupt().

Every call to interrupt() in this system uses one of these two models;
surfaces dispatch on the `type` discriminator field.

  UserQuestionInterrupt — agent asks the user one or more questions (tr_ask_user)
  PermissionInterrupt   — the permission gateway asks whether a tool call may go ahead
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class AskOption(BaseModel):
    """One answer a question offers."""

    label: str = Field(description="The answer, in a few words.")
    description: str = Field(default="", description="What choosing it means, in one line.")


class AskQuestion(BaseModel):
    """One question, as the agent writes it and the app draws it."""

    question: str = Field(description="The question, in plain words.")
    header: str = Field(
        default="", description="One or two words naming it, for a tab: 'Database', 'Port'."
    )
    options: list[AskOption] = Field(
        default_factory=list,
        description="Suggested answers. The user can always type their own instead.",
    )
    multi_select: bool = Field(default=False, description="True when several may be chosen.")

    @field_validator("options", mode="before")
    @classmethod
    def _plain_labels_are_options(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return value
        return [{"label": item} if isinstance(item, str) else item for item in value]


class UserQuestionInterrupt(BaseModel):
    """Payload produced by tr_ask_user.

    ``question`` and ``options`` always describe the first question, for the
    surfaces that show one. ``questions`` is the whole of what was asked.
    """

    type: Literal["user_question"] = "user_question"
    question: str
    options: list[str] = Field(default_factory=list)
    questions: list[AskQuestion] = Field(default_factory=list)
    session_id: str | None = None
    agent_path: str | None = None

    def to_interrupt_dict(self) -> dict:
        return self.model_dump()


class PermissionLine(BaseModel):
    """One fact of a permission question: ``Command`` and the command."""

    label: str
    text: str
    #: Keep its lines and spaces: a command, a file's text.
    block: bool = False


class PermissionChoice(BaseModel):
    """One answer. ``covers`` says exactly what a remembered one allows."""

    answer: str
    label: str
    covers: str = ""


class PermissionInterrupt(BaseModel):
    """The gateway asks whether a tool call may go ahead (``permissions.question``).

    The reply is one of the ``answer`` words, or JSON ``{"answer", "pick", "note"}``
    from a surface where the user picked among ``server_tools`` or ``items``.
    """

    type: Literal["permission"] = "permission"
    title: str
    #: The agent that asks, as the user knows it.
    agent: str = ""
    lines: list[PermissionLine]
    #: The agent's own words. They can say anything, so a surface labels them so.
    reason: str = ""
    choices: list[PermissionChoice]
    tool: str = ""
    #: Outside the sandbox, as administrator, or private: worth a second look.
    serious: bool = False
    #: An MCP server's other tools, when they can be allowed along with this one:
    #: ``{"name", "read_only", "deletes"}``, the last two in the server's words.
    server_tools: list[dict[str, Any]] = Field(default_factory=list)
    #: Several permissions asked for ahead, to tick: ``{"id", "says", "warning"}``.
    #: ``lines`` says the same for a surface that only shows text.
    items: list[dict[str, str]] = Field(default_factory=list)
    session_id: str | None = None
    agent_path: str | None = None

    def to_interrupt_dict(self) -> dict:
        return self.model_dump()
