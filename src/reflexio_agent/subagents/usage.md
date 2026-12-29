delegate(task, either name or inline instructions) runs a subagent.
For complex separable work use delegate with {"tasks":[{"id":"a","task":"...","instructions":"...","calls":1},{"id":"b","task":"...","name":"saved-role","after":["a"]}]}.
Plan 1–8 assignments with unique short IDs. Independent tasks run concurrently (up to three).
Use after only for real dependencies. Failed dependencies skip their dependents.
Each worker has a disposable workspace and only search, read, run_tool (bash, installed shell and standalone only) and read_result.
Budget calls per worker (default 1 for a direct answer, more for tools). Leave at least
one model call for your final answer and another for optional specialist review.
Find installed specialists with search(query,kind="subagents"). Prefer installed roles when relevant. Check results and synthesize.
Inline assignments run in a disposable workspace.
