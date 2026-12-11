"""A purpose-built sample AXI used as a fixture by the unit tests.

The suite in ``tests/`` must not depend on ``examples/todo_axi``: the example
is a showcase for users, while the tests need a small, stable app whose exact
output they can assert on. This module is that app.

It doubles as a runnable CLI (``python -m sample_app`` with this directory on
``PYTHONPATH``) so the subprocess tests can exercise ``AXI.run`` without the
example.
"""

from __future__ import annotations

from pydantic import BaseModel

from fastaxi import AXI, AxiError, Response


class Task(BaseModel):
    """A task managed by the sample app."""

    id: int
    title: str
    status: str
    assignee: str | None = None


def make_app() -> AXI:
    """Build a fresh sample app with its own in-memory store.

    Returns:
        An ``AXI`` named ``sample-axi`` whose home view and ``list``, ``view``,
        ``add`` and ``close`` commands run over four seeded tasks.
    """
    tasks = {
        1: Task(id=1, title="Fix login bug", status="open", assignee="alice"),
        2: Task(id=2, title="Write docs", status="open", assignee="bob"),
        3: Task(id=3, title="Upgrade deps", status="open", assignee="alice"),
        4: Task(id=4, title="Set up CI", status="done", assignee="bob"),
    }
    sample_axi = AXI(
        "sample-axi",
        description="Track sample tasks",
        version="1.2.3",
    )

    @sample_axi.home(next_steps=["{bin} view <id>"])
    def home() -> dict[str, object]:
        """Overview of the sample tasks."""
        return {
            "open": sum(1 for task in tasks.values() if task.status == "open"),
            "done": sum(1 for task in tasks.values() if task.status == "done"),
        }

    @sample_axi.command(name="list", next_steps=["{bin} view <id>"])
    def list_tasks(
        status: str = "open",
        assignee: str | None = None,
    ) -> tuple[list[Task], Response]:
        """List tasks.

        Args:
            status: Filter by status.
            assignee: Filter by assignee.
        """
        rows = [
            task
            for task in sorted(tasks.values(), key=lambda task: task.id)
            if task.status == status
            and (assignee is None or task.assignee == assignee)
        ]
        who = f" assigned to {assignee}" if assignee else ""
        return rows, Response(total=len(rows), empty=f"no {status} tasks{who}")

    @sample_axi.command()
    def view(id: int) -> Task:
        """Show one task.

        Args:
            id: Task id.
        """
        task = tasks.get(id)
        if task is None:
            raise AxiError(f"task {id} not found", help=["sample-axi list"])
        return task

    @sample_axi.command()
    def add(title: str) -> Task:
        """Create an open task.

        Args:
            title: Task title.
        """
        task = Task(id=max(tasks, default=0) + 1, title=title, status="open")
        tasks[task.id] = task
        return task

    @sample_axi.command()
    def close(id: int) -> dict[str, object]:
        """Mark a task done.

        Args:
            id: Task id.
        """
        task = tasks.get(id)
        if task is None:
            raise AxiError(f"task {id} not found", help=["sample-axi list"])
        tasks[id] = task.model_copy(update={"status": "done"})
        return {"result": "closed", "id": id}

    return sample_axi


def main() -> None:
    """Run the sample app's CLI; the subprocess tests use this entry point."""
    make_app().run()


if __name__ == "__main__":
    main()
