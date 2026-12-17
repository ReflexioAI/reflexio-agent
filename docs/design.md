# Personal agent MVP

The implementation plan follows four vertical slices.

1. Persist ordered conversation events. Both interfaces use the same session ID and a cross-process run lock.
2. Run personal chat, Docker coding workspaces and browser actions through the agent’s own model and tool loop. Charge every provider attempt to the run budget. Delegated steps share the budget and cancellation token.
3. Discover local skills and memory notes. Memory holds facts about the user and their world, like Reflexio profiles. Skills hold procedures and behavior rules, like Reflexio playbooks. Online extraction and manual consolidation save memory as Markdown and install skills directly, with undo. Installation compares the file hash before replacing it. A user can undo changes and exchange component bundles.
4. Instrument operations and exercise the complete path across clients. Trace export is optional. Conversation contents and tool outputs belong to the local journal.

## Small core and independent lifetimes

A capability describes what the agent can do. For a morning plan, a skill can
describe what matters, a workflow can call task and weather tools, and the result
can be a temporary chat preview. Each part has one owner. Keep the user's tasks
in their chosen task store. Reuse the existing component catalog and permissions.
The runtime Capabilities object describes access for a turn. It creates no folders.

Start with a temporary tool or preview. Promote only what the user chooses to keep
or authorizes through learning. A temporary preview can remain in chat history
without becoming an installed page. The next step for any optional integration
is to check whether a tool or workflow already covers it. Add a native adapter
only for operations that require platform APIs or host enforcement.

The service composes chat from verified page files under interfaces/. Desktop,
web and iPhone use the same response. Each first-party page owns its fragments,
script and styles. Its removal leaves a zero-byte marker so updates respect that
choice. Built-in restore uses the matching distribution. Custom HTML stays in a
separate sandbox and never registers a privileged script. Dashboard endpoints
require its page and import their implementation on demand. Task and preference
operations have independent callers and stay available under their usual checks.
The signed app, Python runtime and recovery commands remain intact.

## Extend an existing capability first

Start with the user’s goal. Check whether an existing capability can express
the behavior through its records, operations and permission checks. Prefer
another view or interaction over a parallel store or execution path. Introduce
a new capability when the behavior needs a genuinely different model,
lifecycle or authority. Keep personal policies, recipes and connectors local
and independently replaceable.

For example, a goal can own child tasks, a habit can repeat with a weekly
target, and a deadline can trigger an alert. Calendar, Board, List and chat
operate on the same tasks. The planner consumes calendar events as evidence of occupied
time. Only a separate host action can write to a connected account.
Keep provider sign-in, event transport and account state outside the
planner. File imports and remote events share the same interval model. A proposed block is a suggestion. Applying it records private timing
metadata and preserves the portable deadline. Delegation has a separate,
explicit owner decision. Removing a view must preserve all of those records.

The Tasks planner checks host-local wall times over at most seven days.
It reserves calendar events and fixed blocks before placing flexible work.
A preview carries a digest of task revisions, placement state and calendar
file contents. Apply rechecks constraints under the task lock, then writes
one atomic state replacement. Undo checks batch membership and revisions.
External apps do not share the lock. A later external change can create a
new conflict, which is surfaced on refresh.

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
| Tool | Exposes an independently callable operation with inputs and an observable result. | Keep a private helper with its caller. One service can expose several tools. |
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

The agent can [search past user passages](chat.md#search) when saved
context falls short. A result links to its source session and message.
Keep any resulting knowledge specific to the subject it came from.

[**Working memory**](context-management.md) is the context needed for the current assignment.
A temporary working note can help agents compare evidence. Keep it in the
workspace and preserve a final document or reusable fact only when authorized.

### Skills, tools, and workflows

For example, a skill can teach the agent how to summarize a week of meetings.
A calendar tool retrieves events. If every cited event must exist, a workflow
can pass the events to the agent, compare the returned IDs with the retrieved
IDs, and stop delivery on a mismatch. That check establishes that the IDs
exist. The summary can still misrepresent what happened.

### Choosing the smallest implementation

- Start with existing operations and temporary code. A numbered procedure
  can stay in `SKILL.md` when the agent may adapt it. A schedule determines
  when to start work and alone requires no workflow.
- Keep a helper used by one skill with that skill, following the
  [Agent Skills scripts convention](https://agentskills.io/skill-creation/using-scripts).
  Give it a separate tool identity only when callers benefit from using it
  independently. A script, native binary, or service can implement a tool.
  One service can expose many operations.
- A workflow can be a simple program, a graph, or a state machine. It can
  call tools and give an agent a skill to follow within a step. Keep mandatory
  checks outside the model's discretion. Define what evidence permits the next
  step and whether failure stops the run, allows a safe retry, or needs review.
  Persist progress only when recovery requires it.

These are design boundaries. The [current storage formats](#feature-code-and-user-files)
and execution paths have specific limits. The shell sandbox receives the
workspace only. To use a self-contained Bash helper, read its text with
`read`, review it, and pass the script text to `shell` under the usual
permissions. A skill-relative path such as `scripts/validate.sh` is unavailable
unless the file has been placed in the workspace.

Text workflows enforce the order of model calls while
the model interprets each instruction. Only saved program workflows support
[verified checkpoints and resume](#program-actions-and-verified-checkpoints).

## Feature code and user files

The Python implementation lives in `src/reflexio_agent/`. The core owns
execution. `components/` manages installed entries, revisions and undo.
`context/` builds the catalog and searches memory and skills. Personal files
are stored on the user's machine under `REFLEXIO_HOME`, which defaults to
`~/.reflexio-agent`, or in the Notes folder selected by the user.

| Feature | Implementation under `src/reflexio_agent/` | User files |
| --- | --- | --- |
| Memory | `memory/` owns extraction and tuning. `components/` saves and versions notes. `context/` indexes them. | `memory/<name>.md` |
| Skills | `skills/` owns extraction, tuning, metadata and resource validation. | `skills/<name>/SKILL.md` and optional resources |
| Subagents | `subagents/` prepares delegated assignments. `core/` runs them. | `subagents/<name>/instructions.md` |
| Workflows | `workflows/` validates workflow steps. `core/` runs them. | `workflows/<name>/workflow.json` |
| Tools | `tools/` implements built-in tools and runs temporary and saved tool definitions. | [Standalone executables](tools-and-memory.md#standalone-tools) in `tools/<name>`, installed scripts in `tools/<name>/tool.sh` and explicitly saved generated definitions in `tools/<name>.json`. |
| Personal data | `tools/personal.py` checks permissions for device context, file collections and approved integrations. File changes reuse Notes revision handling. | `.internal/state/permissions.json`, `personal/`, optional `personal-integrations.json` |
| Notifications | The local Mac desktop polls the service for due alerts. Only local top-level chat can use the notify tool. | Preferences, schedules, watch baselines and the last 30 alerts in `.internal/state/notifications.json`. |
| Tasks | `tools/tasks.py` handles local tasks and delegation. `tools/task_files.py` shares the Personal Data VTODO validator and Notes revision and trash operations. | `tasks/*.ics` stores one VTODO per UID, including dates, categories, priority, status and recurrence. `.internal/state/task-state.json` holds private checklists, conversation links and assignment state by UID. Host and approved workspace connections can delegate work. Changed instructions or interrupted runs require explicit retry. |
| Notes | `tools/vault.py` reads and writes Markdown in the selected folder. | The connected folder, or `notes/` under the agent home if created in Reflexio. |

The [capability pipeline plan](capability-pipelines.md) defines the proposed
handler responsibilities and their starting interfaces.

The [profile layout](configuration.md#profile-storage) keeps app-owned state
under `.internal/`. The path registry in `configuration/storage.py` doubles as
the migration allowlist. The first access in each process serializes migration
with a profile lock, checks destinations and old locks, then renames entries
in place. Sessions, components, Notes and portable task files stay in place.

Each session records JSONL events and PNG artifacts. Workspaces are independent
of session journals. Temporary shell tools and inline assignments work in
disposable workspace copies. Deleting a conversation removes its regular
workspace.

Imports are content candidates; applying a candidate is a user action. Export selects a single named component. The user separately selects any evidence for sharing. Generated scripts run in the coding sandbox.

The first graphical client runs on loopback HTTP. A session has a single active run across processes. API keys are scoped to the configured endpoint. The engine snapshots installed entry contents at the start of a run. Optional skill resources are read from disk on demand. Each actual model request, including a request whose JSON fails to parse, consumes one budget unit. A turn has a separate one-request budget for generating a missing title. Streaming drafts are ephemeral; the completed assistant message is journaled once.

The initial scope covers one local user on Linux, an OpenAI-compatible endpoint, browser interaction on configured origins and code execution in a session workspace. The web UI accepts text and PNG files and displays browser captures. Native desktop packaging, phone control, a connector marketplace and automated release of executable management code are future extensions. Offline tuning uses the selected conversation and validates skill feedback against the revision supplied in a completed turn.

The service resolves host, workspace and paired access on authenticated requests.
The device list associates a random connection key with a public display code and
transport. Only host administrators can change the grant. The key is returned
to the client on registration and kept in session storage. Presence IDs and
display codes confer no access. Eviction and service restart discard grants.
Task and Notes permissions apply to both the HTTP API and new chat runs.
Device permissions, credential management and host approvals remain separate.

The host service owns chat runs and publishes a private loopback launch record. The desktop client verifies the live service using a fresh challenge before opening chat. Without a local service it shows a connection screen with optional DNS-SD discovery. Remote clients exchange the six-digit code printed by the host for a session credential. Loopback clients connect automatically. Optional LAN listeners use a separate key and restrict access to their private IPv4 subnet. Closing or switching the desktop client leaves host execution independent.

The generic JSON connector retrieves forecast data. A presentation adapter recognizes daily Open-Meteo responses and older `weather.forecast.v1` results in the journal. It formats conditions, temperature range, and precipitation for an Adaptive Card in graphical chat or a Rich table in terminal chat. A missing precipitation probability displays as a dash.

The graphical client loads Microsoft's Adaptive Cards browser bundle on the first forecast. The packaged gzip is the npm adaptivecards 3.0.6 distribution compressed with gzip -n. The nine Meteocons SVGs are from @iconify-json/meteocons 1.2.5. Both MIT licenses are included under interfaces/assets/weather.

## Computer access

Routine commands can run inside the isolated Docker workspace. A graphical
chat turn can use that workspace exclusively, ask for each host batch, or have
a separate model request review each proposed batch. Review uses the current
user request, executable arguments, working directory, and recent explicit
approvals from the same conversation. Only an
explicit allow verdict skips manual approval. A block stops the batch, and
missing or invalid verdicts fall back to one-time approval. Review is opt-in
on the host and counts toward the model request budget. The host OS enforces
the service account's permissions on executed commands. The interactive CLI
can scope approval to its own conversation. Mac app launch and paired Chrome have their own saved rules
by application and by HTTP origin respectively. Paired Chrome uses the saved
browsing default when there is no site rule. A block takes precedence over a
temporary turn or conversation approval.

The local Mac chat exposes a computer tool with an on-demand guide. Each turn
owns one bounded accessibility snapshot. Chat and Companion use the host's
permission rules for app launches and computer operations. An explicit
grant covers one session ID or all local sessions and survives restarts.
A branch has its own ID. Deleting a session removes its grant. Changing
the global switch clears individual grants so disabling it restores prompts.
Per-app blocks take priority. Window sharing still limits the tool to the
selected window. Other tools retain their own permissions.
Installed and running apps are resolved by name on this Mac.
The app inventory stays out of the model prompt. A process-wide lock serializes native
actions and fresh observations after local approval. The PyObjC adapter uses
public accessibility APIs and Quartz single-window capture. Tool events record
completion or error only. Replies can include information from the observed
window. Remote clients and delegated runs receive no desktop controls.

### Mac sleep prevention

The local service stores the host preference in `REFLEXIO_HOME/.internal/state/keep-awake`.
It owns at most one `caffeinate -i -s -w <service-pid>` helper. Chat and task
starts apply the policy immediately. The local HTTP server loop reconciles
finished runs, terminal jobs and helper exits independently of client polling.
The helper watches the service PID and requests no display assertion. Paired
clients cannot change this preference.

### Terminal jobs

The host service and each interactive CLI own separate process registries.
The terminal tool is scoped to its conversation and shares host command
resolution and review. A start reserves a per-conversation job ID and command
fingerprint before spawning. Reusing an ID for the same command returns the
existing job or receipt. A different command needs a new ID. A stale running
receipt means unknown. No process is adopted by PID after restart.

Each registry retains up to 16 jobs, evicting completed jobs first. Each job
drains output independently of tool reads and retains 65,536 Unicode characters.
Reads page by character offset. Wait deadlines bound observation independently
of the process deadline. Interactive jobs use a PTY with direct line input.
The agent must ask the host for input approval even when a model reviewed the
start. Terminal output is excluded from tool-result journal entries. Model
replies and ordinary foreground tool results still appear in chat history.

### Delegated work

The parent can issue one delegate call or submit up to eight assignments in a
dependency graph. The coordinator validates the graph and reserves a final
answer before starting up to three workers. Each worker has a disposable
workspace, a limited tool set and its own request limit. Attempts count
against the parent budget. Only declared predecessor answers flow to a
dependent task. Failure skips descendants while unrelated work continues.
The parent synthesizes the results. Single delegates retain the existing
delegated capabilities.

The assignment reviewer records quality and the exact revision used. The shared
learning pass can create, revise or remove a specialist using quoted user evidence.
The next turn can reference the previous assignment when interpreting corrections.
Manual `/tune` requires feedback after use of the current revision. Writes check
the live revision under the change lock and record the previous instructions for
undo. Undoing a removal also restores the saved ratings. Each role lives in
`subagents/<name>/instructions.md`, including any specialist memory.
Adjacent `activity.json` stores bounded ratings and retirement state.
Retirement excludes a role from subsequent catalog snapshots.

### Program actions and verified checkpoints

The model still chooses one reply or action per decision. A Python program
can combine bounded reads without another model turn. The host launches a
fresh offline container using the shell sandbox profile, without workspace
transfer. A request and response stream connects it to an allowlist in
`tools/program.py`. Each allowed call goes through the same environment,
cancellation check, capability gates and activity records as a direct call.
The program receives the raw tool value. The model receives only its final
JSON output or an error. Ordinary tool records for program output expose
success or failure. Nested calls retain their ordinary recording rules.

Saved program workflows use the existing workflow registry. Each step runs
in a new container. The host compares required JSON fields before recording
a checkpoint with the verified result in the local session journal. New
starts reset progress. Explicit resume reads the latest checkpoint for the
name and checks the definition and selected notes path. This preserves a
snapshot across interruptions, including completed runs. A fresh run is
needed to incorporate edits to previously read inputs. No host operation
or note mutation is replayed. Chat clients omit checkpoint data.

Planning, exploring alternatives, review and reflection remain procedures
in skills and workflows. A skill can choose direct tools, programs or the
existing delegation graph. Changing a procedure requires no loop changes.
