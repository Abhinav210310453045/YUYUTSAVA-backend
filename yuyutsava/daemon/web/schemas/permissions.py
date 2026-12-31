"""Pydantic schemas for the saved permissions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PermissionRuleOut(BaseModel):
    id: str
    decision: str = Field(description='"allow", "ask" or "deny"')
    says: str = Field(description="What it covers, in words")
    created: float


class PermissionFolderOut(BaseModel):
    path: str
    read: bool
    change: bool


class PermissionFileOut(BaseModel):
    scope: str = Field(description='"everywhere", "project" or "chat"')
    about: str = Field(description="The project's folder or the chat's id")
    file: str
    level: str
    rules: list[PermissionRuleOut]
    folders: list[PermissionFolderOut]
    problem: str = Field(description="Why this file is not in use; empty when it is")


class PermissionsOut(BaseModel):
    project: str = Field(description="The folder this daemon works in")
    level: str = Field(description="The level in force there")
    sandboxed: bool = Field(description="Whether commands run in a sandbox")
    sandbox: str = Field(description="Which one, or what is missing and how to get it")
    files: list[PermissionFileOut]


class LevelIn(BaseModel):
    level: Literal["standard", "careful", "read_only"]
