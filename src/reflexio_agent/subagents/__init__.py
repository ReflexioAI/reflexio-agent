def assignment(instructions, task, *, inline=False):
    if inline and (
        not isinstance(instructions, str) or not 0 < len(instructions.strip()) <= 50_000
    ):
        raise ValueError("A delegated task needs valid assignment instructions.")
    if not isinstance(task, str) or not task.strip():
        raise ValueError("A delegated task needs instructions")
    return instructions, [task]
