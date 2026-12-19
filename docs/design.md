# Principles and capability boundaries

## Engineering principles

These guide tradeoffs even if the storage, model or clients change.

- **User sovereignty.** People retain control over their data, permissions and tools, including the freedom to leave.
- **Action authority.** Review the intended effect against the user's request. A decision can narrow an existing grant. Only the owner can expand it. Recheck targets and authority after waits. See [Permission Judge](permission-judge.md).
- **Minimalism.** Prefer the smallest solution that serves the user well. Let temporary work disappear and keep what has continuing value.
- **Evidence.** Match confidence to support. Leave uncertainty visible when the evidence is ambiguous.
- **Continuous improvement.** Judge improvement by future usefulness and adapt as circumstances change.
- **Collaboration.** Treat human edits and agent contributions as part of the same work. Give explicit user intent priority.
- **Correctness.** Protect existing knowledge and working behavior while improving a specific part.
- **Recoverability.** Make decisions understandable and mistakes reversible while respecting deliberate erasure.

## Local ownership and remote access

**The user owns the server. The server owns the trust. The cloud only helps
devices find and reach each other.**

An owner who can administer the host must be able to use the agent locally
and restore remote access without a cloud account. Keep the owner credential
registry, device keys (public halves), revocations and permission decisions on
the host. A relay, a machine name, a matching IP or a remembered client label
cannot grant access. Never forward an external connection to the host admin
listener. Verify the intended server and encrypt traffic to it end to end.

Ordinary updates preserve trust. Resetting remote access invalidates remote
credentials and sessions, leaving personal data and tool restrictions intact.
Treat recovery from loss of the host and its data as a separate backup problem.
Revisit the single-owner assumption before adding shared accounts or guests.
See [owner access and recovery](configuration.md#owner-access).

## Extend an existing capability first

1. Find the record that owns the fact or action. List, Calendar, Board and
   chat all use the same tasks. Adding a view should require no data migration.
2. Try an existing operation, a temporary tool or a sandboxed preview.
   Keep a reusable component when the user requests it or enables learning.
3. Add a shared mechanism only for a distinct lifecycle, authority or data
   model. Keep personal preferences in local instructions or skills.
4. Specify the evidence needed to proceed and the failure path. Enforce
   mandatory checks in code. A skill can suggest a meeting summary format.
   A workflow can reject unknown event IDs. Neither proves the wording is true.

## Capability guide

Choose by **who owns the information or controls the action**. Reuse the
owner's record and permission checks wherever the user encounters it.

| Concept | Responsibility | Boundary |
| --- | --- | --- |
| Session | Records one conversation and its events in order. | A chat may change subjects. Cite the relevant passage, leaving the rest in place. |
| Memory | Retains knowledge and experience for future reasoning. | Keep scope and evidence. A preference for one trip applies to that trip. Check current records for mutable facts. |
| Note | Preserves a readable document for people or agents to consult and edit. | Link to the itinerary. Copying it into memory creates a second version to maintain. |
| Task | Tracks an objective, owner, status and completion criteria. | The task owns its deadline. A checklist in a note becomes tracked work only when chosen. |
| Subagent | Takes a bounded assignment with its own context and allowed operations. | Give it the relevant inputs and return its findings to the caller. Delegation grants no extra authority. |
| Skill | Teaches an agent a reusable procedure it can interpret and adapt. | Use judgment for tradeoffs. Put mandatory checks in code. |
| Tool | Exposes an independently callable operation with inputs and an observable result. | Keep a private helper with its caller. Keep the name, inputs and result stable across implementations. [Run by name](tools-and-memory.md#reusable-tools-and-connectors) and enforce restrictions on the resolved implementation. |
| Workflow | Controls execution through code, including conditions, ordering and optional recovery. | Enforce required checks even when an agent skips an instruction. A schedule only determines when to start. |

### How they work together

A traveler mentions a hotel preference during a work chat. Later they ask
for a hotel comparison. This example shows possible interactions. A simple
question may need only a session and one relevant fact.

```mermaid
flowchart LR
    S[Session] -->|user delegates comparison| T[Task]
    T -->|requires verified prices| W[Workflow]
    W -->|assigns research| A[Subagent]
    M[Memory] -->|relevant preference| A
    K[Skill] -->|how to compare| A
    A -->|checks prices| U[Tool]
    A -->|returns options| W
    W -->|saves verified comparison| N[Note]
    W -->|reports outcome| T
```

**Project** describes an undertaking such as the trip. Identify related
passages, tasks and notes across chats as needed. A project requires no
folder, new permissions or exclusive membership for a session.


## Invariants

These are conditions to test whenever an implementation changes.

| Boundary | What must hold |
| --- | --- |
| Authority | Retrieval, learning, a delegated task and a restored revision confer no additional permissions. Explicit blocks win. Check authority when acting and after waits. |
| Evidence | Attribute outcomes to the version actually used. Keep quotations traceable to original user words. A match, generated summary or successful exit alone cannot justify a correction. |
| Publication | A stale decision must never supersede a newer edit. Preserve unrelated content and offer recovery. Unverified executable changes remain inactive. |
| Incomplete work | Interruption, refusal or insufficient space cannot count as a completed review. Preserve evidence for a future attempt. |
| Separate lifetimes | Deleting a view leaves its records intact. Deleting a conversation revokes its grants. Forgetting a fact and erasing the original conversation are distinct actions. |
| External effects | Check the intended target before acting. If completion is uncertain, verify the effect before repeating an action. Cancellation or undo cannot reverse a sent message. |
| Privacy | Respect recall, account and device boundaries when selecting evidence. Keep credentials, private reasoning and raw screen captures out of diagnostics. |

See [learning and recovery](learning.md), [profile storage](configuration.md#profile-storage)
and [contributing](development.md).
