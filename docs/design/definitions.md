# Definitions

[Design guide](../design.md) · [Principles](principles.md) · [Derived guidance](guidance.md) · [Invariants](invariants.md)

## Capability guide

Choose by what each concept owns. A single request can involve several.

| Concept | Responsibility | Boundary |
| --- | --- | --- |
| Session | Records one conversation and its events in order. | A chat may cover several topics. Cite the relevant passage without moving the conversation. |
| Memory | Retains knowledge and experience for future reasoning. | A hotel preference may apply to one trip. Preserve its scope and evidence. Check current records for changing facts. |
| File | Holds a document, image or other item the person can use independently. | A gallery or search result points to the original. |
| Note | A Markdown file people and agents can read, link and edit. | A saved itinerary belongs to the person. Access to one note grants no blanket access to its folder. |
| Task | Tracks an objective, owner, status and completion criteria. | The task owns its deadline. A checklist in a note becomes tracked work only when chosen. |
| Skill | Teaches the agent a procedure it can interpret and adapt. | A private script can support the procedure. Put mandatory checks in code. |
| Tool | Performs an independently callable operation with inputs and an observable result. | Keep its name, inputs and result stable across implementations. A private helper stays with its caller. |
| Workflow | Controls execution through code, including conditions, ordering and recovery. | A model can propose a step. Code enforces required checks. A schedule determines when to start. |
| Subagent | Takes a bounded assignment with its own context and allowed operations. | Pass relevant inputs and return findings to the caller. Delegation grants no extra authority. |
| View | Presents records and lets a person act on them. | List, Board and Calendar can present the same tasks. The records outlive the view. |

## How they work together

A traveler mentions a hotel preference during a work chat. Later they ask
for a comparison in another chat. A quick answer may need only the relevant
preference. A delegated comparison with checked prices could involve more.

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

**Project** describes an undertaking such as the trip. Related passages,
tasks and files can span chats without a project folder, exclusive session
membership or extra permissions.

**Working memory** describes the information selected for the current
decision. Using a passage now and retaining a fact for future use are
separate decisions. See [working context](../configuration.md#working-context)
and [learning](../learning.md).

## Distribution

A **capability** is an outcome the agent can accomplish. A **package** groups
a compatible revision of one or more components for distribution and removal.
A **specialist** accepts a bounded assignment and returns evidence to the
parent. An **extension** provides an alternative operation behind a defined
boundary. A language catalog, a forecast skill with a view and a memory
retriever illustrate different sizes of contribution. They need no separate
record systems.
