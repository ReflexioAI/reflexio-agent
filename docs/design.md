# Principles and capability boundaries

Start with the outcome the person needs. Find who owns the information or action,
explain the tradeoff, then identify what would show the change works.

| Read | Question | Topics |
| --- | --- | --- |
| [Definitions](design/definitions.md) | What owns the record or action? | <a name="capability-guide"></a>[Capabilities](design/definitions.md#capability-guide) · <a name="how-they-work-together"></a>[How capabilities work together](design/definitions.md#how-they-work-together) |
| <a name="engineering-principles"></a>[Fundamental principles](design/principles.md) | What matters when goals compete? | [User sovereignty](design/principles.md#user-sovereignty) · [Minimalism](design/principles.md#minimalism) · [Evidence](design/principles.md#evidence) |
| [Derived principles](design/guidance.md#derived-principles) | Which conditions justify a choice? | [Design review questions](#design-review) · [Proactive assistance](design/guidance.md#proactive-assistance) |
| <a name="engineering-decisions"></a>[Engineering decisions](design/guidance.md#engineering-decisions) | How does the reasoning apply in practice? | <a name="extend-an-existing-capability-first"></a>[Reuse](design/guidance.md#extend-an-existing-capability-first) · <a name="follow-the-users-evolving-intent"></a>[Corrections](design/guidance.md#follow-the-users-evolving-intent) · <a name="sessions-and-durable-knowledge"></a>[Notes](design/guidance.md#sessions-and-durable-knowledge) · <a name="personal-interfaces"></a>[Previews](design/guidance.md#personal-interfaces) |
| <a name="invariants"></a>[Invariants](design/invariants.md) | What must hold even if something fails? | [Actions](design/invariants.md#actions-and-permissions) · [Learning](design/invariants.md#learning-and-revisions) · [Views](design/invariants.md#records-and-interfaces) · <a name="local-ownership-and-remote-access"></a>[Devices](design/invariants.md#local-ownership-and-remote-access) |

## Design review

Ask a coding agent to review a proposal, or use the same prompt on your own draft.

> Compare this design with the simplest way to meet the same need.
> Would you keep, simplify or drop the proposal? Explain the deciding
> tradeoff and give a test that could change your mind.

### Derived principles

Use the questions that could change the decision. Distinguish what you
observed from what you expect. A short answer can cover several questions.

| Ask about the design | Principles to consult |
| --- | --- |
| **What gets better?** Walk through one real task today and with the feature. What problem remains if we ship nothing? | [Continuous improvement](design/guidance.md#continuous-improvement) |
| **What can we leave out?** How far can we get by combining what the person, device and agent already have? Where does that fall short? | [Minimalism](design/principles.md#minimalism) · [Resourcefulness](design/guidance.md#resourcefulness) · [Composability](design/guidance.md#composability) |
| **Where does the work go?** What can run locally, and what context helps the model reason? Could one change remove several workarounds? Who spends more time on setup, daily use, upkeep or recovery? | [Whole-system optimization](design/guidance.md#whole-system-optimization) · [Leverage](design/guidance.md#leverage) · [Data locality](design/guidance.md#data-locality) |
| **Why keep it?** What evidence justifies making this permanent for everyone? Could it start on demand, stay personal or be replaced later? | [On-demand capabilities](design/guidance.md#on-demand-capabilities) · [Personal evolution](design/guidance.md#personal-evolution) · [Adaptability](design/guidance.md#adaptability) |
| **Who stays in control?** What has the person already decided or delegated? Which decisions remain theirs? What happens if they edit, stop or revoke access mid-action? | [User sovereignty](design/principles.md#user-sovereignty) · [Collaboration](design/guidance.md#collaboration) |
| **What must survive?** How can the person recover if an operation fails halfway or runs twice? Which records and actions must remain available after removing the feature? | [Correctness](design/guidance.md#correctness) · [Recoverability](design/guidance.md#recoverability) |
| **What would change your mind?** Which assumption matters most? What result on the same task would make you choose the alternative? | [Evidence](design/principles.md#evidence) |

### Example decision

Should a calendar view keep its own copy of every task?

1. **[Definition](design/definitions.md#capability-guide).** A task owns its
   deadline. A view presents it.
2. **Fundamental principle.** [Minimalism](design/principles.md#minimalism)
   asks which design takes less work over time.
3. **Derived principle.** [Whole-system optimization](design/guidance.md#whole-system-optimization)
   counts both the cost of keeping copies in sync and the work a person
   would do to resolve a disagreement.
4. **Decision.** Drop the calendar's copy. Read and edit the existing task.
   Try moving its deadline in chat while the calendar is open. The person
   should see one updated deadline without reconciling conflicting dates.
   Reconsider if they need a meeting that can move independently of the
   deadline. That meeting can have its own record.
5. **[Invariant](design/invariants.md#records-and-interfaces).** Removing
   the view must leave the task and its schedule intact. Remove the page
   in a disposable profile, restart and check both through chat.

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

See the [composable agent roadmap and acceptance cases](roadmap/composable-personal-agent.md).
