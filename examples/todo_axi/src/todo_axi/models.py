from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated

from fastaxi import Default, Truncate
from pydantic import BaseModel, Field


class Status(str, Enum):
    """Lifecycle states a todo can be in."""

    open = "open"
    done = "done"


class Todo(BaseModel):
    """A todo as shown in lists."""

    id: Annotated[int, Default]
    title: Annotated[str, Default]
    status: Annotated[Status, Default]
    due: Annotated[date | None, Default] = None
    assignee: str | None = Field(default=None, description="Assignee login")
    priority: int = Field(default=3, ge=1, le=5)


class Comment(BaseModel):
    """A comment left on a todo."""

    author: str
    at: datetime
    text: str


class TodoDetail(Todo):
    """A todo with its full body and comment thread."""

    body: Annotated[str, Truncate(200)] = ""
    comments: list[Comment] = []


class NewTodo(BaseModel):
    """Input for creating a todo."""

    title: str = Field(description="Short summary")
    due: date | None = Field(default=None, description="Due date (YYYY-MM-DD)")
    assignee: str | None = Field(default=None, description="Assignee login")
    priority: int = Field(default=3, ge=1, le=5, description="1 (highest) to 5")


class CloseResult(BaseModel):
    """Confirmation returned after closing a todo."""

    result: str
    id: int
