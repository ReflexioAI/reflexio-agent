# Principles and capability boundaries

## Engineering principles

These guide tradeoffs even if the storage, model or clients change.

- **User sovereignty.** People retain control over their data, permissions and tools, including the freedom to leave.
- **Minimalism.** Keep the smallest solution that serves the user well. Let temporary work disappear and keep what has continuing value.
- **Whole-system optimization.** Count the work of creating, using, maintaining and recovering a solution, including the attention it asks of people.
- **Leverage.** Prefer a change that relieves a shared constraint and makes several problems easier to solve.
- **Resourcefulness.** Use what the person, device and agent already have when it meets the need.
- **Adaptability.** Preserve the freedom to change, replace or remove parts as needs evolve.
- **Evidence.** Match confidence to support. Leave uncertainty visible when the evidence is ambiguous.
- **Continuous improvement.** Judge learning by how well it serves future needs. Removing unnecessary work can be an improvement.
- **Collaboration.** Treat human edits and agent contributions as part of the same work. Give explicit user intent priority.
- **Correctness.** Protect existing knowledge and working behavior while improving a specific part.
- **Recoverability.** Make decisions understandable and mistakes reversible while respecting deliberate erasure.

### Follow the user's evolving intent

**Reflexio should continuously understand the user's evolving intent and
relevant environment, act within granted authority, verify its progress,
and learn from the outcome.**

During an active request or an explicitly authorized watch, use the least
observation needed to decide what to do next. A change on screen can tell
the agent when to look again. It cannot grant permission or set a new goal.

- **Prepare early.** Typing a draft gives no instruction to act. During a
  live request, partial speech can guide a permitted local lookup. Wait for
  clear intent before making a change or disclosing information. Even a
  search can reveal private words to another service.
- **Adapt to corrections.** When the user changes direction, stop pending
  work that no longer fits. Keep useful progress, account for effects already
  committed and recheck the target and [authority](permission-judge.md).
- **Verify the outcome.** Choose evidence that would show the user's goal
  was met. If the result is uncertain, check the destination before retrying
  and tell the user what remains unknown.
- **Learn selectively.** Keep live observations temporary by default. Use
  the existing [learning controls](learning.md) to retain useful lessons
  within their original scope.

For example, a user asks to move a meeting to Friday, then corrects the
day to Thursday while the calendar is loading. Discard the pending Friday
change. If the Friday update is already in flight, confirm it has
finished or been cancelled before applying the correction. If its status
remains unknown, pause and explain the uncertainty. Verify Thursday on the
saved event. Keep this correction specific to the meeting.

## Local ownership and remote access

**The user owns the server. The server owns the trust. The cloud only helps
devices find and reach each other.**

An owner who can administer the host must be able to use the agent locally
and restore remote access without a cloud account. Keep the owner credential
registry, device keys (public halves), revocations and permission decisions on
the host. A relay, a machine name, a matching IP or a remembered client label
cannot grant access. Never forward an external connection to the host admin
listener. Verify the intended server and encrypt traffic to it end to end.

A conversation can move between devices. Resolve a time-sensitive action
using the requesting device and the intended destination. A device name,
time zone or installation identifier grants no workspace rights. A device
must confirm its own schedule. A fresh, explicitly requested alert can use
the submitting device's native scheduling receipt without another tap.
Bind that decision to one send, turn, device and revision. Recheck access
after system permission prompts. Stop, a correction or a policy change
invalidates an unused decision. History and requests from another device
cannot trigger automatic installation. Presence can guide incidental
updates, never silently move an alarm.

Ordinary updates preserve trust. Resetting remote access invalidates remote
credentials and sessions, leaving personal data and tool restrictions intact.
Treat recovery from loss of the host and its data as a separate backup problem.
Revisit the single-owner assumption before adding shared accounts or guests.
See [owner access and recovery](configuration.md#owner-access).

## Engineering decisions

Start with the outcome the person needs. Question the requirements and
eliminate unnecessary work before optimizing or automating what remains.

| Ask | Example |
| --- | --- |
| What can we reuse or combine? | Let chat and Settings manage the same schedules. |
| Where does the decision belong? | Keep input handling in Chat and Companion. Share correction handling in the active turn. Let each operation enforce the last check before acting and verify its own result. |
| What makes several things difficult? | Selecting relevant evidence earlier can reduce latency, cost and context pressure together. |
| Does this need a setting? | Make the useful path work immediately. Reserve preferences for meaningful ongoing choices. Ask for new authority where the person needs it. |
| Where does the complexity go? | A missing button can force someone to remember a command or depend on a working model. |
| What would show an improvement? | Check that the user can still stop a watch after removing Settings, and measure the effort it takes. |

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

### Personal interfaces

Start with a temporary HTML preview. A useful page can become a local
interface through **Keep**. The page owns its presentation. Tasks, Notes,
files and tools retain their records and permission checks. Use the existing
learning process for durable preferences and skills. Apply feedback to a new
preview, let the owner compare it with the original and check the original
revision before replacing it. Learning alone cannot install or share code.

Treat every generated page as untrusted, including pages the owner saved.
Keep the document sandboxed and send only the fields needed for an approved
operation. The host names the actual target in its own confirmation. Expand
the bridge only when a new operation has a clear data owner, permission check
and cancellation path. Route other requests through a reviewable chat draft.

## Capability guide

Choose by **who owns the information or controls the action**. Reuse the
owner's record and permission checks wherever the user encounters it.

| Concept | Responsibility | Boundary |
| --- | --- | --- |
| Session | Records one conversation and its events in order. | A chat may change subjects. Cite the relevant passage, leaving the rest in place. |
| Memory | Retains knowledge and experience for future reasoning. | Keep scope and evidence. A preference for one trip applies to that trip. Check current records for mutable facts. |
| Note | Preserves a readable document for people or agents to consult and edit. | Link to the itinerary and its files. A gallery, task or search result references the original. Access to a note alone gives no blanket access to its folder. |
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
| Authority | Only the owner can expand grants. Retrieval, learning, delegation and restoration confer no extra permissions. Explicit blocks win. Check the intended effect against the request and recheck authority and target after waits. See [Permission Judge](permission-judge.md). |
| Evidence | Attribute outcomes to the version actually used. Keep quotations traceable to original user words. A match, generated summary or successful exit alone cannot justify a correction. |
| Publication | A stale decision must never supersede a newer edit. Preserve unrelated content and offer recovery. Unverified executable changes remain inactive. |
| Incomplete work | Interruption, refusal or insufficient space cannot count as a completed review. Preserve evidence for a future attempt. |
| Separate lifetimes | Deleting a view leaves its records intact. Deleting a conversation revokes its grants. Forgetting a fact and erasing the original conversation are distinct actions. |
| Current intent | Recheck the request, target and authority at the last point where the agent can still prevent an effect. Honor accepted stops and corrections even if a tool has started or an approval arrives late. |
| External effects | Once an action may have reached its destination, check what actually happened before repeating it or applying a conflicting change. Report uncertainty when verification is unavailable. Cancellation cannot recall a sent message. |
| Privacy | Respect recall, account and device boundaries when selecting evidence. Keep credentials, private reasoning and raw screen captures out of diagnostics. |

See [learning and recovery](learning.md), [profile storage](configuration.md#profile-storage)
and [contributing](development.md).

## Sessions and durable knowledge

Conversations are temporary working spaces. Notes are durable, user-owned
knowledge. Selectively turn valuable information into organized documents,
preserve sources and respect the user's edits. A topic can span chats and a
chat can contribute to several topics. Most conversations need no note.
Keep chat history searchable until the user deletes it.

1. Open linked documents in the shared Notes editor. Preserve the draft.
2. Ask whether losing the information would matter. Consider longevity,
   reuse, accumulation, importance and the benefit of organizing it.
3. Adapt the structure to the evidence. Keep original URLs and distinguish
   decisions, hypotheses, outstanding questions and confirmed facts.
4. Search for the same project across chats. Review ambiguous matches.
5. Give saved attachments their own lifetime in the vault.
6. Keep source navigation, protect edits with revisions and offer Undo.
7. Use local decisions to improve subsequent suggestions within that vault.
