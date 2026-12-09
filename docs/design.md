# Personal agent MVP

The implementation plan follows four vertical slices.

1. Persist ordered conversation events. Both interfaces use the same session ID and a cross-process run lock.
2. Adapt the pinned mini-swe-agent loop to personal chat, Docker coding workspaces and browser actions. Charge every provider attempt to the run budget. Delegated steps share the budget and cancellation token.
3. Discover local skills and profile notes. Online extraction and manual consolidation save memory directly as Markdown and stage skills for review. Installation compares the file hash before replacing it. A user can undo changes and exchange component content with RSI Labs.
4. Instrument operations and exercise the complete path across clients. Trace export is optional. Conversation contents and tool outputs belong to the local journal.

Application code lives in src/reflexio_agent. The core owns execution. Models, tools, context, learning, components, configuration, secrets, observability and the two interfaces have independent modules. User content lives under REFLEXIO_HOME, which defaults to ~/.reflexio-agent. Markdown files are authoritative for skills and memories. Each session records JSONL events and PNG artifacts. Workspaces are independent of session journals.

Policy and evaluation in RSI Labs stay outside task execution. Imports are content candidates; applying a candidate is a user action. Export selects a single named component. The user separately selects any evidence for sharing. Generated scripts run in the coding sandbox.

The first graphical client runs on loopback HTTP. A session has a single active run across processes. API keys are scoped to the configured endpoint. The engine snapshots installed entry contents at the start of a run. Optional skill resources are read from disk on demand. Each actual model request, including a request whose JSON fails to parse, consumes one budget unit. Streaming drafts are ephemeral; the completed assistant message is journaled once.

The initial scope covers one local user on Linux, an OpenAI-compatible endpoint, browser interaction on configured origins and code execution in a session workspace. The web UI accepts text and PNG files and displays browser captures. Native desktop packaging, phone control, a connector marketplace and automated release of executable management code are future extensions. Offline consolidation here uses the selected conversation; independent held-out experiments belong to RSI Labs.

The host service owns chat runs and publishes a private loopback launch record. The desktop client verifies the live service using a fresh challenge before opening chat. Without a local service it shows a connection screen with optional DNS-SD discovery. Remote clients exchange the six-digit code printed by the host for a session credential. Loopback clients connect automatically. Optional LAN listeners use a separate key and restrict access to their private IPv4 subnet. Closing or switching the desktop client leaves host execution independent.
