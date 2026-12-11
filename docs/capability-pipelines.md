# Personal Agent capability pipelines

A capability folder owns the code that decides how its feature works. It can
contain prompts, extraction or tuning methods, and capability-specific validation.
The user's installed entries remain local data under `REFLEXIO_HOME`.

## Agent boundaries

| Capability folder under `src/reflexio_agent/` | Owns | First evaluation |
| --- | --- | --- |
| `memory/` | Extract durable facts about the user and their world, and tune existing memory | Recall of supported facts, unsupported writes, correction and deletion fidelity, later retrieval |
| `skills/` | Extract reusable procedures and behavior rules, tune installed skills, and load skill bundles | Reuse on later tasks, supported steps, rules followed in later turns, and handling of exceptions |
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

Memory and skills split learning the way Reflexio splits profiles and playbooks.
Memory holds what is true about the user and their world, such as personal
facts, work, goals, relationships, tastes and environment details. Skills hold
what the agent should do: taught procedures and behavior rules from corrections,
rejected approaches and lasting instructions such as "always answer first".
A learning belongs to exactly one of them. Reflexio stores profiles and
playbooks in a database; the Agent keeps memory and skills as local files.

- Clients wrap attached text in a block tagged with a random value, and learning
  replaces each block with a placeholder, so file contents never count as the
  user's own words. Chats saved before this change stored attached text
  untagged, so `/extract` on such a chat cannot tell it apart from typed text.
- Memory accepts only explicit user evidence. Corrections update the existing
  note and leave a recoverable revision. Tuning refines existing notes using
  the current conversation.
- Skill extraction looks for taught or confirmed procedures and for behavior
  rules grounded in the user's own correction or lasting instruction. Like
  Reflexio's playbook evidence, each skill change quotes the user's words
  verbatim, and the quote must appear in a cited user message. When
  the user explicitly changes or revokes an installed skill, extraction
  replaces or removes it. Behavior rules carry `metadata: {type: rule}`; every
  model call, including delegated agents and workflow steps, receives each
  rule's full description, so it applies without a search match. Every turn also
  lists procedure skill descriptions. Learning never moves instructions already stored
  in memory notes; migrate older notes once by hand. Tuning uses the
  current conversation and requires later user feedback on a recorded use of
  the installed revision in a completed turn. Both install changes directly and keep a change record for `/show` and `/undo`.
  A change that matches the installed text is skipped.

Memory corresponds to Reflexio profiles. Skills correspond to both rule and
procedural playbooks. These are local adaptations of the profile and playbook extractor,
consolidator, and tuning concepts. Use `uv run pytest tests/test_learning_pipelines.py`
to replay synthetic extraction, correction, reuse, and rejected-evidence cases.

Subagents, workflows, and tools already have code folders. Define and test
their existing boundaries before changing runtime behavior. Notes remain the
separate Markdown vault feature.
