"""A scripted mean-function fixture; no provider calls or claimed scientific gain."""

from .models import Case, Task


def demo_tasks() -> tuple[Task, ...]:
    return (
        Task(
            id="mean",
            instruction=(
                "Implement the arithmetic mean of a JSON array of numbers. "
                "For an empty array return 0. Read stdin and print only JSON to stdout."
            ),
            source="import json, sys\nprint(json.dumps(None))\n",
            probe=(
                Case(input=[2, 4], expected=3),
                Case(input=[-2, -4], expected=-3),
                Case(input=[], expected=0),
            ),
            selection=(Case(input=[-1, -3, -5], expected=-3), Case(input=[0], expected=0)),
            sealed=(Case(input=[-2, 0, 2], expected=0), Case(input=[2.5, 7.5], expected=5)),
        ),
    )
