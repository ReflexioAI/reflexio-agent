# Personal Agent capability pipelines

A capability folder owns the code that decides how its feature works. It can
contain prompts, extraction or tuning methods, and capability-specific validation.
The user's installed entries remain local data under `REFLEXIO_HOME`.

## Agent boundaries

| Capability folder under `src/reflexio_agent/` | Owns | First evaluation |
| --- | --- | --- |
| `memory/` | Extract durable user facts and tune existing memory | Recall of supported facts, unsupported writes, correction and deletion fidelity, later retrieval |
| `skills/` | Extract reusable procedures, tune installed skills, and load skill bundles | Reuse on later tasks, supported steps, and handling of exceptions and preferences |
| `subagents/` | Build delegated assignments and define what result comes back | Correct delegation, task completion, and cost against direct execution |
| `workflows/` | Interpret and sequence workflow steps | Completion, correct ordering, and behavior after step failure |
| `tools/` | Define, validate, select, and invoke tools | Correct tool choice, argument validity, task outcome, and adherence to permission decisions |

Use explicit Python entry points from the Agent core. A capability accepts
the evidence and current state it needs and returns a result or proposed change.
For memory and skills, include evidence IDs and the expected version of the
entry being changed. The Agent supplies the model request interface and retains
control of request accounting, cancellation, permissions, storage, and commit
timing. Existing storage and tool contracts are the starting point.

Memory and skills supply independent extraction and tuning instructions. The
conversation worker shares a single request between them so both can run with
one request remaining. It selects relevant installed text using catalog search,
bounds the transcript, and checks source IDs before invoking the handlers.

- Memory accepts only explicit user evidence. Corrections update the existing
  note and leave a recoverable revision. Tuning refines existing notes using
  the current conversation.
- Skill extraction looks for taught or confirmed procedures. Tuning uses the
  current conversation and requires later user feedback on a recorded use of
  the installed revision in a completed turn. Both stage reviewable changes.
  Repeated proposals for the same body and revision are suppressed.

These are local adaptations of the profile and playbook extractor,
consolidator, and tuning concepts. Use `uv run pytest tests/test_learning_pipelines.py`
to replay synthetic extraction, correction, reuse, and rejected-evidence cases.

Subagents, workflows, and tools already have code folders. Define and test
their existing boundaries before changing runtime behavior. Notes remain the
separate Markdown vault feature.
