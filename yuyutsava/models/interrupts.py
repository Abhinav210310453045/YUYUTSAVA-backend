"""
Typed interrupt payload models passed to LangGraph's interrupt().

Every call to interrupt() in this system uses one of these three models;
surfaces dispatch on the `type` discriminator field.

  UserQuestionInterrupt         — agent asks the user one or more questions (tr_ask_user)
  TaskRunnerPermissionInterrupt — gateway asks user to approve a filesystem operation
  PermissionRequestInterrupt    — PermissionPolicy asks user to approve a raw execute call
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


class TaskRunnerPermissionInterrupt(BaseModel):
    """Payload produced by the TaskRunnerAgent gateway when a PROMPT rule fires."""

    type: Literal["task_runner_permission"] = "task_runner_permission"
    operation: str  # OperationType.value, e.g. "delete"
    paths: list[str]
    zone: str  # FilesystemZone.value, e.g. "workspace"
    reason: str
    requesting_agent: str
    parent_agent: str | None = None
    task_id: str
    task_description: str
    risk_level: str  # "LOW" | "MEDIUM" | "HIGH" | "CRITICAL"
    session_id: str | None = None
    agent_path: str | None = None

    def to_interrupt_dict(self) -> dict:
        return self.model_dump()


class PermissionRequestInterrupt(BaseModel):
    """Payload produced by PermissionPolicy when a raw execute call triggers a check."""

    type: Literal["permission_request"] = "permission_request"
    command: str
    reason: str
    session_id: str | None = None
    agent_path: str | None = None

    def to_interrupt_dict(self) -> dict:
        return self.model_dump()
