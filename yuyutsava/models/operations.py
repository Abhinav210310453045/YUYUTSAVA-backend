"""
Core operation models for the TaskRunnerAgent.

  - OperationType     — what kind of operation is requested
  - OperationRequest  — structured request from a tr_* tool
  - OperationResponse — structured response returned in all cases (success/denied/error)
"""

from __future__ import annotations

import uuid
from enum import Enum
from typing import Any, Literal, Union

from pydantic import BaseModel, Field

from yuyutsava.models.results import (
    BackgroundResult,
    DeleteResult,
    ListResult,
    ReadResult,
    ShellResult,
    WriteResult,
)


class OperationType(str, Enum):
    READ = "read"
    WRITE = "write"
    DELETE = "delete"
    LIST = "list"  # directory listing (tr_ls)
    GLOB = "glob"  # pattern match (tr_glob)
    SEARCH = "search"  # text search (tr_grep)
    FETCH = "fetch"  # download (tr_fetch_url)
    PYTHON = "python"  # a script in the sandbox (tr_run_python)
    EXECUTE = "execute"  # a shell command


# Union of all concrete result types — replaces bare `Any` on OperationResponse.result
OperationResult = Union[
    ShellResult, BackgroundResult, WriteResult, DeleteResult, ReadResult, ListResult, None
]


class OperationRequest(BaseModel):
    """One tr_* call: the tool and arguments as the model gave them, and what to run.

    ``tool`` and ``args`` are what the permission gateway decides about.
    """

    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    requesting_agent: str = "agent"
    operation: OperationType
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    #: The absolute path it is about: a file, a folder, a script, a destination.
    path: str = ""
    #: What the executor needs besides: content, command, timeout, …
    options: dict[str, Any] = Field(default_factory=dict)


class OperationResponse(BaseModel):
    """Standardised response returned by TaskRunnerAgent in all cases."""

    request_id: str
    operation_id: str
    status: Literal["success", "denied", "error"]

    # Populated on success — typed union instead of bare Any
    result: OperationResult = None

    # Populated on denied / error
    error: str | None = None
    error_code: str | None = None  # TR003=user-denied  TR004=not-allowed
    # TR005=execution-error

    operation: str | None = None
