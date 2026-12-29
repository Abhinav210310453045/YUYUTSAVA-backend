"""Pydantic schemas for the tasks endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TaskStatusStr = Literal["queued", "running", "done", "failed", "cancelled"]


class TaskSubmitIn(BaseModel):
    instruction: str = Field(
        ...,
        min_length=1,
        max_length=20_000,
        description="What the orchestrator should do, in plain language",
    )
    mode: Literal["direct", "triage"] = Field(
        "direct",
        description="direct = trusted, runs immediately; "
        "triage = goes through LLM triage + Tier-1 consent",
    )
    origin: str = Field(
        "api",
        max_length=64,
        description="Submitting surface, recorded on the task row",
    )
    complexity: int | None = Field(
        None,
        ge=1,
        le=5,
        description="Optional client override of the 1-5 complexity score; "
        "when omitted, direct tasks are scored by a light-tier "
        "model call (if model routing is enabled)",
    )


class TaskSubmitOut(BaseModel):
    task_id: str
    mode: Literal["direct", "triage"]


class TaskOut(BaseModel):
    task_id: str
    origin: str
    instruction: str
    status: TaskStatusStr
    created_ts: float
    thread_id: str | None = None
    complexity: int | None = None
    model: str | None = None
    started_ts: float | None = None
    finished_ts: float | None = None
    deferred_ms: int = 0
    result_summary: str | None = None
    error: str | None = None


class TaskListOut(BaseModel):
    tasks: list[TaskOut]
    next_cursor: str | None = Field(
        None,
        description="Pass back as ?cursor= for the next page; null at end",
    )


class TaskEventsOut(BaseModel):
    task_id: str
    events: list[dict[str, Any]] = Field(
        description="Replay of the task's StreamItems in wire format "
        "(same envelopes the /stream SSE emits)",
    )


class TaskLogMessage(BaseModel):
    role: str = Field(description="assistant | user | tool_call | tool_result | …")
    text: str = ""
    tool_name: str | None = None
    tool_args: str | None = None
    status: str | None = None


class BackgroundTaskOut(BaseModel):
    task_id: str
    agent_name: str
    instruction: str = Field(description="What it was asked to do; empty if unknown")
    status: str = Field(
        description="queued, running, awaiting_user, interrupted, success, error, "
        "cancelled or timeout"
    )
    started_at: float
    last_update_at: float
    completed_at: float | None = None
    parent_thread_id: str | None = Field(None, description="The chat that started it")
    pending_ask_id: str | None = Field(None, description="The question it is waiting on")
    summary: str | None = None
    error: str | None = None
    origin: str | None = None
    waiting: str = Field("", description="Why its model is being waited for; empty when it isn't")
    model_failed: bool = Field(False, description="It stopped because its model didn't answer")


class ContinueTaskIn(BaseModel):
    model: str = Field("", description="The model to carry on with; empty for the same one")


class BackgroundTasksOut(BaseModel):
    enabled: bool = Field(description="False when background tasks are off or failed to start")
    tasks: list[BackgroundTaskOut] = Field(default_factory=list, description="Newest first")


class TaskLogsOut(BaseModel):
    task_id: str
    messages: list[TaskLogMessage] = Field(
        default_factory=list,
        description="Full transcript of the background subagent's thread "
        "(tool calls, results, and text), fetched on demand.",
    )
