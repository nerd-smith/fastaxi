from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field

from fastaxi import Default, Truncate


class Status(str, Enum):
    open = "open"
    done = "done"


class Todo(BaseModel):
    id: Annotated[int, Default]
    title: Annotated[str, Default]
    status: Annotated[Status, Default]
    due: Annotated[date | None, Default] = None
    assignee: str | None = Field(default=None, description="Assignee login")
    priority: int = Field(default=3, ge=1, le=5)


class Comment(BaseModel):
    author: str
    at: datetime
    text: str


class TodoDetail(Todo):
    body: Annotated[str, Truncate(200)] = ""
    comments: list[Comment] = []


class NewTodo(BaseModel):
    title: str = Field(description="Short summary")
    due: date | None = Field(default=None, description="Due date (YYYY-MM-DD)")
    assignee: str | None = Field(default=None, description="Assignee login")
    priority: int = Field(default=3, ge=1, le=5, description="1 (highest) to 5")


class CloseResult(BaseModel):
    result: str
    id: int
