# Principles and capability boundaries

Start with the outcome the person needs. Find who owns the information or action,
explain the tradeoff, then identify what would show the change works.

| Read | Question | Topics |
| --- | --- | --- |
| [Definitions](design/definitions.md) | What owns the record or action? | <a name="capability-guide"></a>[Capabilities](design/definitions.md#capability-guide) · <a name="how-they-work-together"></a>[Collaboration](design/definitions.md#how-they-work-together) |
| <a name="engineering-principles"></a>[Principles](design/principles.md) | What matters when goals compete? | User sovereignty · Minimalism · Evidence |
| [Derived guidance](design/guidance.md) | Which conditions justify a choice? | <a name="engineering-decisions"></a>[Tradeoffs](design/guidance.md#engineering-decisions) · <a name="extend-an-existing-capability-first"></a>[Reuse](design/guidance.md#extend-an-existing-capability-first) · <a name="follow-the-users-evolving-intent"></a>[Corrections](design/guidance.md#follow-the-users-evolving-intent) · <a name="sessions-and-durable-knowledge"></a>[Notes](design/guidance.md#sessions-and-durable-knowledge) · <a name="personal-interfaces"></a>[Previews](design/guidance.md#personal-interfaces) |
| <a name="invariants"></a>[Invariants](design/invariants.md) | What must hold even if something fails? | [Actions](design/invariants.md#actions-and-permissions) · [Learning](design/invariants.md#learning-and-revisions) · [Views](design/invariants.md#records-and-interfaces) · <a name="local-ownership-and-remote-access"></a>[Devices](design/invariants.md#local-ownership-and-remote-access) |

## Example decision

Should a calendar view keep its own copy of every task?

1. **Definition.** A task owns its deadline. A view presents it.
2. **Principle.** Minimalism counts the cost of keeping copies in sync and
   the work a person would do to resolve a disagreement.
3. **Derived guidance.** When the calendar shows the same commitment, read
   and edit the existing task. A separate appointment may have its own owner.
4. **Invariant.** Removing the view must leave the task and its schedule
   intact. Remove the page in a disposable profile, restart and check both
   through chat.

## Repository map

- [README.md](../README.md) — installation and user guides
- [AGENTS.md](../AGENTS.md) — instructions for contributors and coding agents
- [docs/](.) — shared references
  - [design.md](design.md) — this guide and the four references in [design/](design/)
  - [development.md](development.md) — setup, [live tests](development.md#live-testing) and releases
  - [ui-conventions.md](ui-conventions.md) — interface patterns
  - [permission-judge.md](permission-judge.md) — checks before an action
- [src/reflexio_agent/](../src/reflexio_agent/) — the host application
  - [cli.py](../src/reflexio_agent/cli.py) and [interfaces/web.py](../src/reflexio_agent/interfaces/web.py) — entry points
  - [core/](../src/reflexio_agent/core/) — sessions, turns and action review
  - [context/](../src/reflexio_agent/context/) and [models/](../src/reflexio_agent/models/) — context selection and model access
  - [memory/](../src/reflexio_agent/memory/), [skills/](../src/reflexio_agent/skills/), [tools/](../src/reflexio_agent/tools/), [workflows/](../src/reflexio_agent/workflows/) and [subagents/](../src/reflexio_agent/subagents/) — individual capabilities
  - [components/](../src/reflexio_agent/components/) — shared revision handling and undo
  - [interfaces/](../src/reflexio_agent/interfaces/) — shared chat, desktop integration and removable [views/](../src/reflexio_agent/interfaces/views/)
  - [configuration/](../src/reflexio_agent/configuration/) — settings and storage paths
- [ios/](../ios/README.md) — iPhone client
- [packaging/macos/](../packaging/macos/) — Mac app packaging and updates
- [cloud/apps/relay/](../cloud/apps/relay/) — remote connection relay
- [tests/](../tests/) — Python and browser tests, [web/](../tests/web/) unit and integration tests, [js/](../tests/js/) desktop tests and coverage tooling

For the user's own files under `~/.reflexio-agent/`, see [profile storage](configuration.md#profile-storage).
