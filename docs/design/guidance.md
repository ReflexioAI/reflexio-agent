# Derived guidance

[Design guide](../design.md) · [Definitions](definitions.md) · [Principles](principles.md) · [Invariants](invariants.md)

## Derived principles

Each deduction starts from one or more [fundamental principles](principles.md)
and an assumption about the situation. Check whether the assumption holds.
The examples under [Engineering decisions](#engineering-decisions) show how
to apply the reasoning. [Invariants](invariants.md) apply in every case.

### Whole-system optimization

*From [Minimalism].* Count the work of building, setting up, using,
maintaining and recovering a solution across the whole system, including
the attention it asks of people. When removing a control shifts repeated
work to the user, keeping it can be the simpler design.

### Resourcefulness

*From [Minimalism].* Use what the person, device and agent already have when
it meets the need. A private browser window may suffice while a person works
alongside the agent. A host without a graphical desktop cannot use it.

### Data locality

*From [User sovereignty] and [Minimalism].* Move computation to the data
whenever practical. Invoke or combine existing local tools and workflows
to process and deliver information the model does not need to see. If they
fall short, create the missing tool or workflow on demand. Give the model
rich context when it improves reasoning. Preserve the user's choice to
share more.

A local search can return a document directly to the user. Explaining
why two documents disagree may require the model to see both passages.

### Leverage

*From [Minimalism].* When several features share a bottleneck, fix it once
at the source. Selecting relevant evidence earlier can reduce latency, cost
and context pressure together. Keep the change local if it harms other uses.

### Composability

*From [Minimalism].* Give components useful operations that work independently
and together. Combine them through existing contracts when that costs less
overall. Reconsider if the combination loses a required check, needs broader
access or ties together operations with different lifetimes.

### Adaptability

*From [Minimalism] and [User sovereignty].* Let people replace or remove
parts that change independently. Switching task views should preserve the
same records. If only the colors vary, a shared theme may give people
the same choice with less upkeep.

For replaceable services, support a documented protocol and accept unfamiliar
identifiers. Check the resolved destination at the point of use, including
background work. A catalog entry establishes availability only. Adapt to an
explicit rejection within the original budget and validate the result before
acting. A timeout cannot establish incompatibility. Keep evidence for the
shortest useful lifetime. Consider a longer-lived record only if repeated
negotiation measurably hurts real tasks and stale results can be invalidated.

### Present the outcome first

*From [Minimalism] and [User sovereignty].* Choose the simplest form that
lets the person understand, decide or act on their current device. A fare
comparison can lead with the cheaper option and show the totals together.
If the person wants to try different trip counts, an inline control can
save repeated questions. One fixed calculation usually needs only a sentence.

Respect the requested format. Keep uncertainty and decisive evidence visible.
Leave presentation preferences with the person's [local rules](../learning.md).
Keep deliberate steps that protect a private result or authorize an action.
See [chat answers](../ui-conventions.md#chat-answers).

### On-demand capabilities

*From [Minimalism] and [Evidence].* Create or acquire a capability when a
rare need arises and a temporary solution can meet it reliably. If repeated
setup costs more than keeping it, retain it when the user requests it or
their [learning choices](../learning.md) allow it.

### Personal evolution

*From [User sovereignty] and [Evidence].* Let a person's requests and
feedback shape their local tools, skills, routines and interfaces over time.
A repeated preference can justify a local change within the user's grants.
Keep a one-time exception specific to that occasion.

### Continuous improvement

*From [Evidence] and [Minimalism].* Judge a change by how well it serves
future needs. Retiring a redundant step can save work on every later run.
If removing it brings back mistakes or creates more corrections, the shorter
procedure has failed that test.

### Collaboration

*From [User sovereignty] and [Evidence].* Treat human edits and agent
contributions as shared work. Give explicit user intent priority over
inferences. When someone edits a draft during a rewrite, preserve their
edit and reconcile compatible changes. Ask about conflicting intent.

### Correctness

*From [Evidence] and [User sovereignty].* Verify the intended improvement
and protect existing knowledge and working behavior outside its scope.
“Book downtown this time” should leave the usual hotel preference intact.
“From now on, stay downtown” calls for checking the next trip too.

### Recoverability

*From [User sovereignty] and [Evidence].* Make decisions understandable
and mistakes reversible where possible. Offer undo for a revision. Respect
deliberate erasure. For irreversible actions such as sending a message,
check before acting and [verify the outcome](invariants.md#actions-and-permissions)
before retrying.

### Proactive assistance

*From [User sovereignty], [Evidence] and [Minimalism].* When a person
authorizes continuing help, five decisions remain separate.

1. **What to watch.** Name the sources, scope, timing and destination. Use
   changes, upcoming times or periodic review to reconsider the situation.
   Connecting an account alone gives no instruction to monitor it.
2. **When to interrupt.** Importance is the consequence for this person.
   Urgency is the cost of waiting until the next useful opportunity. Alert
   for both, batch important items, keep low-impact time pressure quiet,
   and omit the rest. Weak evidence calls for a smaller intervention.
3. **How to help.** Prepare the smallest useful next step with the source,
   reason and relevant time. A reported outage warrants a check. An
   invitation can wait for a brief with the RSVP date when known.
4. **What still needs attention.** Recheck authority, current intent and
   the occurrence before handoff. Retire resolved suggestions. Keep
   explicit reminders, personal commitments and delegated work with their
   existing owners. Delivery, acknowledgement and completion are distinct.
5. **What to learn.** Let the person inspect skipped items and correct one
   decision. Show the scope before changing future behavior and provide
   a way to reverse it. Measure missed, stale and duplicate prompts as
   well as timely help and the effort of reviewing it.

Check sources independently. Make incomplete coverage visible and show
the last success without saving source content. Send independent work once
and reserve a follow-up for unseen work after recovery. An opt-in relevance
model may suggest a possible match for review. Keep interruptions, explicit
corrections, access checks and delivery decisions in code. A remembered
phone destination requires separate consent and conveys no session rights.

For example, a recovery can cancel a pending incident alert while a task
to write the postmortem stays open. Muting a staging test must leave an
independent production failure eligible to interrupt. Reconsider a
separate tracker only when source references and minimal delivery state
cannot support an observed need for continuity or recovery.

### Continuity of knowledge

Carry forward relevant decisions and verified work across turns. Link to the
original evidence so deletion, correction and changed access still matter.
Recheck the current record. Preserve the option of independent review.

### Replaceable intelligence

Keep responsibilities and learned guidance with the role. Give each runtime
only the inputs its contract supports. Switching clients should cost a fresh
review and any needed setup, without requiring the person to retell the work.

### Context proportionality

Start with the assignment. Add the smallest useful evidence within the
available budget. Prefer a specific follow-up over copying a conversation.
Show what will cross a provider boundary and allow the person to decline.

### Accountability through delegation

The parent remains responsible for authority, cancellation, verification and
the final report. Distinguish a passing check from an accepted outcome.
Compare the total effort, including setup, approvals and recovery. A simpler
route that meets the same checks is usually preferable.

## Engineering decisions

Start with the outcome the person needs. Eliminate unnecessary work before
optimizing or automating what remains. Apply [Minimalism] and [User sovereignty]
to defaults. Make a useful path immediate when it fits the user's intent
and existing grants. Ask where the user needs a choice or the action needs
new authority.

### Respect existing choices

Before adding a default or taking an action, ask who owns the decision and
what the person has already chosen. Follow the applicable setting in the
operating system or other app. Leave enforcement with its owner so later
changes take effect too. A shadow preference or an extra action can defeat
a choice even when the original setting stays untouched.

- **Act** when the request and current authority cover the outcome. Carry
  out delegated work without asking the person to repeat a decision.
- **Advise** when a choice carries a material risk. Explain who could be
  affected and offer an alternative. Disagreement alone gives Reflexio
  no authority to override the choice or demand another confirmation.
- **Ask** when conflicting instructions or a gap in authority leave a
  consequential decision open. Ask only for the missing decision. Keep
  a one-time exception limited to that task. If a required permission is
  missing, stop the affected action until it is granted.

A preference can guide how to act. Only an [applicable grant](invariants.md#actions-and-permissions)
can authorize the action. For example, letting an app capture the screen
does not give a new device permission to view it.

When remote control ends, end the connection and discard pending input.
Leave screen locking to the operating system unless the user requests a lock.
If the screen could stay unlocked, tell the user before they sign in.
If the system itself locks on disconnect, explain that behavior. Changing
a system setting for every client is a separate decision from ending one
session.

### Resolve personal data access

Respect existing permissions, infer intent, request access when needed,
and remember the decisions the person asks to keep. This is an engineering
application of [user sovereignty](principles.md#user-sovereignty).

1. The operating system or connected service enforces access to the
   resource. Read its current decision on the device that owns the data.
2. The agent identifies the minimum information relevant to the current
   request. It can discover an available capability before reading any records.
3. The [Permission Judge](../permission-judge.md#authority) and the source
   check the resolved action. Verify who asked, which device or account
   supplies the result, which provider receives it and how long permission
   lasts. A model decision can narrow authority. Only the owner can grant it.

For example, a weather question on a phone can use a nearby city. Respect a
named destination first. Resolve the city on the phone. Ask before sharing
it with the AI provider unless a current grant covers that use. Offer a
typed city if location is unavailable. A chat decision grants no background
tracking or access to the computer's location.

After an OS prompt or other wait, check that the same turn, permission,
source and recipient are still valid. Drop a stale result before disclosure.
Test a second request, a denial, a provider switch and revocation while
waiting. Verify what reached the recipient, including when Settings is absent.

### Extend an existing capability first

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

### Consolidate within a capability

Choose between reuse, extension and a separate entry during extraction.
Compare facts within their time and scope, skills within their trigger and
rule type, specialists within their responsibility, and workflows within
their execution guarantees. Keep different permissions separate. Tuning
needs fresh evidence about a particular revision. Similar names or low
usage alone do not justify rewriting or retiring entries.

Prefer grouping at discovery when existing calls can supply every behavior.
For saved GET tools, require a shared destination, related names and common
inputs. Reconstruct every supported input set and check that each selects
the original operation. If names collide or routing is ambiguous, keep the
separate listings. Resolve the actual definition before permission review.
Never replay live effects to evaluate a proposed change.

Compare successful first calls, retries, search results and context size
on the same requests. Revisit grouping if it costs more effort to select
a variant or obscures a previously reachable action.

### Follow the user's evolving intent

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

### Sessions and durable knowledge

Keep history searchable until the user deletes it. Most conversations need
no note. Consider what would be lost, how long the information matters and
whether organizing it would help reuse it.

- Give each fact one owner. Memory owns durable personal facts. Profile
  groups current revisions for the person to inspect and correct. Keep only
  presentation choices such as visibility and a photo in the view. Use the
  existing learning pass for summarization and the existing revision check
  for corrections. Opening a page should never start another learning pass.
- Find related passages across authorized chats. Review ambiguous matches.
  Preserve source links and distinguish decisions, hypotheses and open questions.
- Open linked documents in the shared [Notes editor](../workspace.md#notes).
  Preserve the draft, check revisions and offer Undo. Give saved attachments
  an independent lifetime in the connected folder.
- Use local feedback to improve future suggestions within that folder.

### Personal interfaces

Start with a temporary HTML preview. A useful preview can become a local
interface through **Keep**. Apply feedback to a new preview and let the
owner compare revisions before replacing one. Expand the bridge only for
operations with a clear owner, permission check and cancellation path.
Route other requests through a reviewable chat draft.
See [interface boundaries](invariants.md#records-and-interfaces) and
[UI conventions](../ui-conventions.md#personal-interfaces).

[User sovereignty]: principles.md#user-sovereignty
[Minimalism]: principles.md#minimalism
[Evidence]: principles.md#evidence

### Do, learn or delegate

Use existing operations for straightforward work. Acquire or create a component
when the missing method will recur. Delegate when expertise, isolation or
independent verification justify the cost and disclosure. A short calculation
rarely justifies provisioning an external agent. A large refactor might.

Before handing setup back to the person, check installed resources and saved
choices. Ask about material alternatives, expense, access and private sign-in.
Prepare what is missing, verify readiness and resume the original assignment.
Keep the parent responsible for verifying the destination and reporting gaps.
See [reference cases](../roadmap/composable-personal-agent.md).
