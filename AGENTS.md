# Reflexio Agent

Read README.md and docs/design.md before making changes.
For interface changes, use [UI conventions](docs/ui-conventions.md) as the shared
reference and update it when an improvement changes a reusable pattern.

For new tools, workflows or permission changes, follow the
[Permission Judge contract](docs/permission-judge.md). Verify the resolved
action, inherited restrictions and revocation during approval.

For connection, identity and relay changes, follow
[Local ownership and remote access](docs/design.md#local-ownership-and-remote-access).
Verify that a remote client cannot gain host administration through its transport.

## Developing the agent

Reflexio is a personal agent that improves through use. Keep the shared harness
small. Before adding a built-in, ask what capability the agent needs to solve
this class of requests. Reuse an existing capability when it suffices. Add a
general mechanism to the core only when a local component needs it to work.

Use the [capability guide](docs/design.md#capability-guide) to identify who
owns each record, what the model interprets and what code must enforce.
For each required guarantee, identify the check and
what happens if it fails.

For actions the user can interrupt or redirect, follow the
[evolving intent principle](docs/design.md#follow-the-users-evolving-intent).
Identify what would invalidate a pending action, the last chance to stop it
and how to verify its effect. [Test interruptions before and after that
point](docs/development.md#live-testing).

Use the [engineering questions](docs/design.md#engineering-decisions) and
[capability guide](docs/design.md#extend-an-existing-capability-first) before
adding a mechanism. Look for work the change can eliminate and check whether
it shifts effort to the user or another part of the system.

- Give the model factual runtime context, such as the formats the active client
  can display. A user's preferred card design belongs in their local instructions
  or skills.
- Let the agent create and refine tools, skills, rules and conventions, memories,
  workflows, subagents, connectors, and plugins locally as the user's needs emerge.
  Use the user's requests and feedback to guide changes to content, context, and
  the local harness. Keep each component independently replaceable.
- When a new request exposes a gap, distinguish a shared capability from a
  particular use of it. For example, sandboxed HTML preview belongs in the
  renderer. A recurring evening planner belongs in the user's local components.

## Keep the installation small

Start with the smallest useful lifetime. Solve a one-off request with a temporary
tool or preview. Keep a reusable component when the user asks or has opted in to
learning. A capability can combine existing tools, skills, workflows and subagents.
Use their existing storage, discovery, versioning and undo. Do not create a second
capability tree or duplicate a user's data for a view.

Keep chat, recovery and permission enforcement independent of optional pages.
A removable page owns its markup, scripts and specific styles. Verify the operation
through chat with the page absent. Test removal, restart, replacement and recovery
with real data in a disposable profile. State exactly which files survive removal,
including any factory copies. Never silently remove personal records, credentials,
scheduled work or user-authored components when removing a page.

Keep user-authored content and portable records visible in the profile. Route
app-owned state through `configuration/storage.py`. Create folders on demand.
Test upgrades against existing data and keep the profile storage guide current.

For learning changes, follow the [learning invariants](docs/design.md#invariants).
Consolidate within a kind during extraction. Tune only an existing revision
with new evidence. Reuse component validation and revision checks. Keep
controlled lifecycle tests separate from live provider quality observations.

## Live testing

For every feature or fix that changes Reflexio Agent behavior, draft test
cases with expected outcomes and run them against the changed agent locally
through the affected user interface or CLI. Automated suites alone are
insufficient. Follow the [live testing guide](docs/development.md#live-testing)
and record the results in the PR. If a required case is blocked, report the
blocker and keep the change open until verified.

## Desktop and web UI

- Use the [shared page width](docs/ui-conventions.md#page-width) across pages
  and view modes. Check alignment on desktop and mobile when switching views.
- Before adding or changing a button, identify the states that affect the task
  and the action available in each. Consider empty, configured, loading, and
  error states, along with permissions and unsaved changes where relevant.
- Give the current task one clear primary action with a label that says what
  happens next. Hide actions that do not apply. Disable a visible action when
  it is temporarily blocked, and show the reason if it is unclear. Keep
  infrequent or destructive actions under a labeled menu or disclosure.
- Follow the shared desktop and web patterns. For example, provider settings
  offer setup for an empty provider and activation for a saved inactive
  account. Reconnect and disconnect live under **Manage account**. Verify
  that the actions update when the user moves between states.

## Repository workflow

Start feature branches from an up-to-date `origin/main`. Open pull requests with
`main` as the base. Merge approved changes through those pull requests after
review and verification. Users install from `main`.

During this development stage, feature requests from the repository owner include
authorization to open a PR, run Codex review, address findings, and merge once
review and repository checks pass, unless the request specifies otherwise.

If GitHub cannot assign a hosted runner, retry the job once. If the same
capacity issue persists on a development PR, follow the
[hosted runner fallback](docs/development.md#hosted-runner-capacity).
Record the local test results and explicit maintainer approval for that commit.
General permission to merge does not cover this exception. Test failures,
unresolved review findings and required GitHub checks still block merging.
Releases require full platform verification.

Run the verification commands in docs/development.md for code changes.
