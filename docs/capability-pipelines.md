# Personal Agent capability pipelines

A capability folder owns the code that decides how its feature works. It can
contain prompts, extraction or tuning methods, and capability-specific validation.
The user's installed entries remain local data under `REFLEXIO_HOME`.

## Agent boundaries

| Capability folder under `src/reflexio_agent/` | Owns | First evaluation |
| --- | --- | --- |
| `memory/` | Extract durable user facts and tune existing memory | Recall of supported facts, unsupported writes, correction and deletion fidelity, later retrieval |
| `skills/` | Extract reusable procedures, review proposals, and load installed skills | Reuse on later tasks, supported steps, and handling of exceptions and preferences |
| `subagents/` | Build delegated assignments and define what result comes back | Correct delegation, task completion, and cost against direct execution |
| `workflows/` | Interpret and sequence workflow steps | Completion, correct ordering, and behavior after step failure |
| `tools/` | Define, validate, select, and invoke tools | Correct tool choice, argument validity, task outcome, and adherence to permission decisions |

Use explicit Python entry points from the Agent core. A capability accepts
the evidence and current state it needs and returns a result or proposed change.
For memory and skills, include evidence IDs and the expected version of the
entry being changed. The Agent supplies the model request interface and retains
control of request accounting, cancellation, permissions, storage, and commit
timing. Existing storage and tool contracts are the starting point.

Memory and skills are the first split. Today `conversation_learning.py`
extracts and tunes both in a single provider call. Independent handlers need
their own prompts and typed outputs. Before switching the production scheduler,
verify the case where one request remains, including when the user invokes
`/extract` or `/tune`. Compare separate calls against the cost and behavior
of the combined incumbent. Apply memory changes through the existing evidence
and revision checks. Keep skill proposals subject to user review.

Subagents, workflows, and tools already have code folders. Define and test
their existing boundaries before changing runtime behavior. Notes remain the
separate Markdown vault feature.
