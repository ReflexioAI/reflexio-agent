# Derived guidance

[Design guide](../design.md) · [Definitions](definitions.md) · [Principles](principles.md) · [Invariants](invariants.md)

A recommendation depends on a principle **and** an assumption about the
situation. State both. Change the assumption and check whether the conclusion
still follows.

## Engineering decisions

Start with the outcome the person needs. Eliminate unnecessary work before
optimizing or automating what remains.

| Principle | When this is true | Prefer | Reconsider when |
| --- | --- | --- | --- |
| Minimalism | Several features pay for the same bottleneck. | Improve the shared capability. Selecting evidence earlier can reduce latency, cost and context pressure together. | A shared change makes unrelated work slower or less reliable. |
| Minimalism | Existing operations compose with less effort than a dedicated implementation. | Combine them through their existing contracts. | The combination lacks a required check, has a different lifetime or needs broader access. |
| User sovereignty + Minimalism | A useful default fits the user's intent and existing grants. | Make the useful path immediate. | People need an ongoing choice or the action needs new authority. Ask where the choice matters. |
| Minimalism + Evidence | A specialized need is rare and a temporary tool can meet it reliably. | Acquire or create it on demand. | Repeated setup, latency or maintenance costs more than keeping it. |
| User sovereignty + Evidence | Repeated feedback supports a durable preference. | Adapt locally within the user's learning choices. | The evidence is specific to one situation or a newer edit changes the intent. |

For example, a private browser window may suffice for a person working
alongside the agent. A host without a graphical desktop cannot use that
window. Compare the alternatives against the actual task before removing
a capability.

## Extend an existing capability first

1. Identify the [owner](definitions.md#capability-guide) of the record or
   action. Chat and Settings can manage one schedule. Adding a new view of
   the same records should require no migration.
2. Try an existing operation, a temporary tool or a sandboxed preview.
   Keep a reusable component when requested or authorized by the user's
   [learning choices](../learning.md). Keep personal preferences in local
   instructions or skills.
3. Add a shared mechanism only for a distinct lifecycle, authority or data
   model. A renderer can support sandboxed previews for everyone. An evening
   planner can stay local to one person.
4. Identify the evidence required to proceed and the failure path. A skill
   can suggest a meeting summary format. A workflow can reject unknown event
   IDs. Neither establishes that the summary is accurate.

For a simplification, [compare the same task before and after](../development.md#live-testing).
Removing a button might force someone to memorize a command or rely on a
working model. Can the user still stop a scheduled watch without Settings?

## Follow the user's evolving intent

Follow the user's current intent, act within granted authority, verify progress
and learn from the outcome. Keep input handling in Chat and Companion,
handle corrections in the active turn and let each operation perform its
[last check before acting](invariants.md#actions-and-permissions).

- **Prepare early.** During a live request, partial speech can guide a
  permitted local lookup. Even an external search can disclose private words.
- **Adapt to corrections.** Stop obsolete work, keep useful progress and
  account for effects already committed.
- **Verify the outcome.** Check the destination and describe any uncertainty
  before deciding whether to retry.
- **Learn selectively.** Keep live observations temporary by default.
  Retain useful lessons only within their original scope.

A user asks to move a meeting to Friday, then corrects the day to Thursday.
Discard a pending Friday change. If the request is already in flight, establish
its outcome before applying the correction. If that fails, pause and explain.
Verify Thursday on the saved event. Keep the correction specific to the meeting.

## Sessions and durable knowledge

Keep history searchable until the user deletes it. Most conversations need
no note. Consider what would be lost, how long the information matters and
whether organizing it would help reuse it.

- Find related passages across authorized chats. Review ambiguous matches.
  Preserve source links and distinguish decisions, hypotheses and open questions.
- Open linked documents in the shared [Notes editor](../workspace.md#notes).
  Preserve the draft, check revisions and offer Undo. Give saved attachments
  an independent lifetime in the connected folder.
- Use local feedback to improve future suggestions within that folder.

## Personal interfaces

Start with a temporary HTML preview. A useful preview can become a local
interface through **Keep**. Apply feedback to a new preview and let the
owner compare revisions before replacing one. Expand the bridge only for
operations with a clear owner, permission check and cancellation path.
Route other requests through a reviewable chat draft.
See [interface boundaries](invariants.md#records-and-interfaces) and
[UI conventions](../ui-conventions.md#personal-interfaces).
