# How Reflexio Agent works

The service owns conversations, permissions and running work. Desktop, web
and iPhone clients connect to it. Terminal chat can run independently against
the same profile. A cross-process lock allows one active run per conversation.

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
See the [implementation and verification plan](owner-access.md).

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


## A turn and its limits

- **Assemble.** Snapshot installed components, then fit instructions, task,
  history and evidence into the [working context](configuration.md#working-context).
  Skill resources load on demand. A workspace sandbox cannot see the profile
  through a relative path.
- **Decide.** The model returns one reply or action. Every provider attempt
  consumes budget, including malformed responses, retries and delegated
  decisions. A missing title has a separate one-request budget where supported.
- **Act and observe.** The host checks capabilities and approvals before
  dispatch. Tool results feed the next decision. Cancellation cannot reverse
  a completed side effect. Inspect evidence before retrying.
- **Commit.** Streaming drafts are temporary. The session journal records
  the completed reply once. Learning can propose changes with evidence and
  the revision used. Check the current revision under lock before writing.
  Preserve the previous version for undo. Imported candidates require approval.

### Learning and consolidation

Extraction compares new experience with existing entries of the same kind.
Tuning evaluates an existing revision against later feedback. Keep related
capabilities when they serve different responsibilities. Reuse the existing
writers and permission checks. See the [learning design](learning-design.md)
and [feature guide](learning.md) for evidence, replay and recovery rules.

## Ownership and recovery

| Boundary | Invariant |
| --- | --- |
| Profile | Keep portable records visible. Route app-owned files through [storage](../src/reflexio_agent/configuration/storage.py). Its migration allowlist protects unrelated files. [Backup and restore](configuration.md#profile-storage) |
| Pages | Removal of a built-in leaves a marker so updates respect the choice. Keep factory recovery, permissions and chat independent of optional pages. A saved HTML preview cannot register privileged scripts. |
| Devices | A connection credential carries access. Display codes identify clients. Only the host can grant workspace access. Check the grant on each protected request and new turn. Revocation leaves existing work in progress. |
| Planning | Reserve fixed blocks before flexible work. Apply rechecks revisions and calendar inputs under the task lock. Undo checks membership and revisions. External calendar writers can still cause later conflicts. |
| Workspace | The journal and workspace have separate lifetimes. Inline assignments and temporary shell tools use disposable copies. Tested tool definitions stay outside the sandbox with their conversation. Deleting it removes its workspace and unsaved tools. |

## Computer access

Host commands use the service account’s permissions. For AI review, only an
explicit allow verdict skips human approval. A block stops the batch. A missing
or invalid decision requires one-time approval. App launch and website access
use separate rules. Explicit blocks override temporary grants.

Chat and Companion share [Mac app permissions](tools-and-memory.md#computer-use-and-websites).
Grants persist across restarts for one session ID or all local sessions.
Branches get new IDs. Deleting a session removes its grant. Changing the
global switch clears individual grants. App blocks take priority and window
sharing limits control to the selected window.

Local Gmail searches and thread reads share an account-specific read grant.
The host binds the decision to the pending request and the account selected
by gog. The session ID or all local sessions determine where it applies.
Deleting the session removes its grant. Personal data settings can revoke
the account's grants. Only the separate draft card can submit a message.

The host can also authorize one paired HTTPS workspace connection for
Computer Use. Bind it to both bearer and connection, never the client ID.
Capture the grant identity per turn and recheck on each native operation.
Regranting cannot authorize an older turn. This grant confers no host role
and never delegates. Mac app permissions still apply.

Before native dispatch, a locked or switched-out console pauses an ordinary
chat outside native locks. Keep only the wait state in memory. Check Stop,
revocation and the cumulative 30-minute deadline while waiting. Notify the
originating phone if push is enabled. On return discard old app references
and require fresh observations before input. Mid-action guards interrupt
instead of replaying gestures. Shared windows retain their existing expiry.
A new isolated browser checks console availability at launch and runs
headless if locked. Leave the user’s paired Chrome profile unchanged.

Each turn owns its accessibility snapshot and a single-use visual frame.
The computer tool binds the frame to the selected process, window, bounds,
image and keyboard focus. Pointer coordinates use the window image origin.
Check the foreground window and hit target before pointer input. Target
keyboard events to the application process. A shared turn compares against
the latest image supplied to the model. A changed image requires a new
decision. After input, show the resulting image when available. Delivery
alone does not verify that the requested change happened.

After a scroll changes a non-shared window, the next decision can compare
the new view with the previous one from that window. Only the current
view supplies an action token. Discard the comparison on the next operation
and keep both images out of chat history.

Outside window sharing, an approved app can also be selected by mouse
through the Dock. Resolve its installed path before asking for access.
Match a single application icon by file URL and check the target under
the pointer again before clicking. Discard old window references and
verify the result with a fresh observation of the requested app.

Outside a shared window, plain left clicks can tolerate a small animation
away from the pointer. Compare three distinct frames, limit both the area
and the number of changed pixels and keep the target neighborhood unchanged.
Keyboard input, modified clicks, drags and shared windows keep exact matching.

Desktop and web share a voice service in the chat renderer. It opens the
selected microphone, encodes mono PCM, builds per-chat hints and calls the
host recognizer. The host applies the same vocabulary and cleanup for final
dictation and Companion turns. Previews are disposable and never become
recognition hints. The service also splits speech at sentence boundaries,
selects voices and fetches audio for Companion, read-aloud and Settings.
Manual reading owns its pause and resume controls.

On the local Mac, Companion owns the hands-free session, waveform and turn
boundaries. A pause starts transcription
without closing the microphone. Resumed speech invalidates the pending
result and extends the same recording. A longer grace period follows
unfinished phrases. Dialogs and approvals discard pending turns and mute
input until dismissed. Recoverable errors affect only the current utterance
or reply. Failed commands never retry automatically.
Local neural speech is the default for English and Chinese. A system voice
can take over before playback starts, or be selected in Voice settings.
Only playback events indicate that Reflexio is speaking. Focusing the message
box cancels input, pending transcription and playback. Hiding or minimizing
the window also ends voice.
A final utterance uses the chat endpoint with a per-turn restriction to
`computer` and `open_app`. No connected browser or mail workflow handles
those turns. Returning to chat tears down audio independently of the task.
A watched click or drag or a batch can use the shared capture checks for the
approved target for that operation only. It has no share key or heartbeat.

During an explicitly shared window turn, sample the chosen window locally while the
model is busy. Only panel heartbeats extend consent. Reuse a recent sample
for the preview and always recapture before input. During a watch, keep
at most eight changed frames (12 MB) in memory. Send up to four recent
views in chronological order on the next decision only. Label each as
untrusted evidence. Scale earlier views and large read-only views, keeping
the current coordinate frame at native size. Never journal these images.

One shared frame token can authorize a bounded sequence of independent
pointer gestures. Validate all coordinates before starting. Between gestures
wait for a small visible change at the click or drop, outside all pending
target neighborhoods. Stop if the app does not respond. Compare the accepted
surface exactly again before each gesture. Recheck user input, grant, focus
and hit targets throughout.
Interrupt on takeover, release held buttons and never replay a partial batch.

For a drag across windows, a turn can reserve one destination screenshot
before capturing the foreground source. Each endpoint uses its own window
coordinates. Check both app grants, window identities, screenshots and hit
targets. A drag consumes both references. Send motion only in the source
and at the destination. Check the resulting content separately.

Serialize native actions and
refresh observations after approval. Remote clients and delegated runs have
no desktop controls. Tool receipts omit window contents, but replies may
contain observed information.


### Terminal jobs

Reserve the conversation-scoped job ID and command fingerprint before starting.
A repeated ID for the same command returns the existing job or receipt.
Treat stale running receipts as unknown. Never adopt a PID after restart.
Input to an interactive job needs separate approval. Replies can quote output
even when job receipts omit it.

### Delegated work

Reserve capacity for the parent’s answer. Give workers a bounded tool set,
isolated workspaces and only declared predecessor answers. Failure skips
dependent assignments while independent work continues. Keep ratings tied to
the exact specialist revision. Retirement excludes the role from future turns.

### Program actions and verified checkpoints

Text workflows order model calls. Saved program workflows can enforce checks
between steps. Each step runs in a fresh offline container. Nested calls still
pass through host permissions, cancellation and activity recording.

The host checks required JSON fields before writing a checkpoint. Resume
checks the workflow definition and Notes path and uses the saved result,
even after completion. Start a fresh run to pick up changed inputs.
[Program example](tools-and-memory.md#calculations-across-tools)
