def assignment(instructions, task):
    if not isinstance(task, str) or not task.strip():
        raise ValueError("A delegated task needs instructions")
    return instructions, [task]
