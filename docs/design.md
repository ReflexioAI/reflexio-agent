# Personal agent MVP

The implementation plan follows four vertical slices.

1. Persist ordered conversation events. Both interfaces use the same session ID and a cross-process run lock.
2. Adapt the pinned mini-swe-agent loop to personal chat, Docker coding workspaces and browser actions. Charge every provider attempt to the run budget. Delegated steps share the budget and cancellation token.
3. Discover local skills and profile notes. Online extraction and manual consolidation save memory directly as Markdown and stage skills for review. Installation compares the file hash before replacing it. A user can undo changes and exchange component content with RSI Labs.
4. Instrument operations and exercise the complete path across clients. Trace export is optional. Conversation contents and tool outputs belong to the local journal.

## Feature code and user files

The Python implementation lives in `src/reflexio_agent/`. The core owns
execution. `components/` manages installed entries, revisions and undo.
`context/` builds the catalog and searches memory and skills. Personal files
are stored on the user's machine under `REFLEXIO_HOME`, which defaults to
`~/.reflexio-agent`, or in the Notes folder selected by the user.

| Feature | Implementation under `src/reflexio_agent/` | User files |
| --- | --- | --- |
| Memory | `conversation_learning.py` extracts and consolidates memory. `components/` saves and versions notes. `context/` indexes them. | `memory/<name>.md` |
| Skills | `skills/` validates skill metadata and reads bundled resources. `conversation_learning.py` stages extracted skills for review. | `skills/<name>/SKILL.md` and optional resources |
| Subagents | `subagents/` prepares delegated assignments. `core/` runs them. | `subagents/<name>/instructions.md` |
| Workflows | `workflows/` validates workflow steps. `core/` runs them. | `workflows/<name>/workflow.json` |
| Tools | `tools/` implements built-in tools and runs saved tool definitions. | Installed scripts in `tools/<name>/tool.sh`. Generated JSON definitions in `~/.reflexio/tools/` by default or `$REFLEXIO_HOME/tools/` when configured. |
| Notes | `tools/vault.py` reads and writes Markdown in the selected folder. | The connected folder, or `notes/` under the agent home if created in Reflexio. |

Source names describe what the code owns. Use feature names for focused
packages and a responsibility-based name such as `conversation_learning.py`
when a module serves multiple features.

Each session records JSONL events and PNG artifacts. Workspaces are independent
of session journals.

Policy and evaluation in RSI Labs stay outside task execution. Imports are content candidates; applying a candidate is a user action. Export selects a single named component. The user separately selects any evidence for sharing. Generated scripts run in the coding sandbox.

The first graphical client runs on loopback HTTP. A session has a single active run across processes. API keys are scoped to the configured endpoint. The engine snapshots installed entry contents at the start of a run. Optional skill resources are read from disk on demand. Each actual model request, including a request whose JSON fails to parse, consumes one budget unit. A turn has a separate one-request budget for generating a missing title. Streaming drafts are ephemeral; the completed assistant message is journaled once.

The initial scope covers one local user on Linux, an OpenAI-compatible endpoint, browser interaction on configured origins and code execution in a session workspace. The web UI accepts text and PNG files and displays browser captures. Native desktop packaging, phone control, a connector marketplace and automated release of executable management code are future extensions. Offline consolidation here uses the selected conversation; independent held-out experiments belong to RSI Labs.

The host service owns chat runs and publishes a private loopback launch record. The desktop client verifies the live service using a fresh challenge before opening chat. Without a local service it shows a connection screen with optional DNS-SD discovery. Remote clients exchange the six-digit code printed by the host for a session credential. Loopback clients connect automatically. Optional LAN listeners use a separate key and restrict access to their private IPv4 subnet. Closing or switching the desktop client leaves host execution independent.

The built-in daily forecast tool emits one `weather.forecast.v1` result in the existing tool journal. Its location label and coordinates describe the resolved place. Open-Meteo supplies daily dates in local time, WMO condition codes, low/high temperatures and maximum precipitation probability. The result carries its unit and source. A missing probability is displayed as a dash. Web and desktop replay those values in a locally defined Adaptive Card with a shared temperature scale. Terminal chat and plain-text ask use a Rich table. The model receives the same observation for its summary.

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
