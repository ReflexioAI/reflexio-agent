# Reflexio Agent

Read the [README](README.md), [design guide](docs/design.md) and
[principles](docs/design/principles.md) before making changes. Use the
[repository map](docs/design.md#repository-map) to locate the code and tests.

## Developing the agent

Identify the [owner of the record or action](docs/design/definitions.md#capability-guide).
Distinguish what the model can interpret from what code must enforce.
After drafting a feature design, [review it](docs/design.md#design-review)
before presenting or implementing it. Revise the design where a simpler
option meets the same need. Summarize the deciding tradeoff, the assumption
that could change it and how to test it. For each applicable
[invariant](docs/design/invariants.md), identify the check and what happens
if it fails.

| When changing… | Read and verify |
| --- | --- |
| Interfaces | Follow [UI conventions](docs/ui-conventions.md). Update them when a reusable pattern changes. |
| Tools, workflows or permissions | Follow the [Permission Judge contract](docs/permission-judge.md). Test the resolved action, inherited restrictions and revocation during approval. |
| Connections, identity or relay | Follow [local ownership and remote access](docs/design/invariants.md#local-ownership-and-remote-access). Verify that transport cannot grant host administration. |
| Interruptible actions | Follow [evolving intent](docs/design/guidance.md#follow-the-users-evolving-intent). Identify what invalidates a pending action, the last chance to stop it and how to verify its effect. [Test corrections before and after that point](docs/development.md#live-testing). |
| Learning | Follow [learning and revisions](docs/design/invariants.md#learning-and-revisions). Consolidate within a kind during extraction. Tune only an existing revision with new evidence. Reuse component validation and revision checks. Separate controlled lifecycle tests from live provider observations. |

Apply [user sovereignty](docs/design/principles.md#user-sovereignty) to
both the feature and your own development and testing. Identify what the
user has decided, what they delegated and what remains open. [Check existing
choices](docs/design/guidance.md#respect-existing-choices) in the operating
system and other apps. Explain conflicts and get authorization before
overriding a choice. Verify that the feature follows a changed setting and
that ending the action leaves unrelated settings and grants intact.

## Keep the installation small

Before adding a built-in, [try an existing capability](docs/design/guidance.md#extend-an-existing-capability-first).
Check where the effort goes. Keep the shared harness small and add a general
mechanism only when a local component needs it. For example, the renderer
can support sandboxed HTML previews while an evening planner stays local.

- Give the model factual runtime context, such as the formats the active client
  can display. A user's preferred card design belongs in their local instructions
  or skills.
- Let the agent create and refine tools, skills, rules and conventions, memories,
  workflows, subagents, connectors, and plugins locally as the user's needs emerge.
  Use the user's requests and feedback to guide changes to content, context, and
  the local harness. Keep each component independently replaceable.

Start with the smallest useful lifetime. Solve a one-off request with a temporary
tool or preview. Keep a reusable component when the user asks or has opted in to
learning. A capability can combine existing tools, skills, workflows and subagents.
Use their existing storage, discovery, versioning and undo. Do not create a second
capability tree or duplicate a user's data for a view.

Keep chat, recovery and permission enforcement [independent of optional pages](docs/design/invariants.md#records-and-interfaces).
A removable page owns its markup, scripts and specific styles. Verify the operation
through chat with the page absent. Test removal, restart, replacement and recovery
with real data in a disposable profile. State exactly which files survive removal,
including any factory copies. Never silently remove personal records, credentials,
scheduled work or user-authored components when removing a page.

Keep user-authored content and portable records visible in the profile. Route
app-owned state through [configuration/storage.py](src/reflexio_agent/configuration/storage.py). Create folders on demand.
Test upgrades against existing data and keep the [profile storage guide](docs/configuration.md#profile-storage) current.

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

## Take ownership of outcomes

Before asking someone to do setup, check what the agent can arrange with
existing authority. Clarify consequential choices, prepare the environment,
let the owner authenticate privately, then resume and verify the original
assignment. A specialist receives only the necessary scope. Keep approval of
installation, assignment and publication independent.

Use the [reference scenarios](docs/roadmap/composable-personal-agent.md) for
packages and specialists. Prefer a temporary solution, then a local component,
then an independently distributed package. Explain which failure justifies a
core change. Test refusal, replacement, restart and removal with real records.
