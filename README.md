# reflexio agent

A local personal agent with graphical chat and an interactive terminal. Both interfaces can resume the same conversation, use browser and coding tools, and propose reusable skills, profile memories, workflows, tools and subagents.

## Start

On macOS or Linux, clone the `main` branch and run the installer once:

```sh
git clone --branch main https://github.com/ReflexioAI/reflexio-agent.git
cd reflexio-agent
./install.sh
```

The installer sets up Python and the locked dependencies. Keep the checkout in place. Open a new terminal and start chatting from any folder:

```sh
reflexio-agent
```

On your first terminal launch, choose a ChatGPT subscription, OpenAI API key, or Claude API key when prompted. Use `reflexio-agent setup` to change your connection later. Keys are stored in the OS keychain.

Run `reflexio-agent --help` for the command list. Add `--help` after a command to see its arguments.

| After `reflexio-agent` | What it does |
| --- | --- |
| `chat [--session ID]` | Start or resume terminal chat. Running the executable alone starts a new chat. |
| `ask MESSAGE [--session ID] [--json]` | Print one reply. Use `--json` for the session ID and events. |
| `setup` | Choose a subscription or API key |
| `desktop` | Open the desktop app |
| `service start [--local-only] [--port PORT]` | Print local and private-network links plus a pairing code when sharing is available. |
| `chatgpt login`, `chatgpt logout`, `chatgpt models` | Sign in, disconnect, or list subscription models |
| `key set`, `key status`, `key delete` | Manage the configured provider's key |
| `component export KIND NAME`, `component import FILE` | Export a bundle or import one as a candidate |
| `component apply ID`, `component undo TARGET` | Apply or undo a proposal, or undo a named memory change with `memory/NAME` |

`chat`, `ask`, and `service start` also accept `--demo` for offline use and `--session-key` to prompt for a temporary API key.

**Updating scripts from an earlier version.** Use the `reflexio-agent` executable. Replace `web`, `serve`, `--web`, or `--serve` with `service start`. Replace `terminal` with `chat` and move terminal options after it (for example, `chat --demo`). Drop the leading dashes from `--setup`, `--desktop`, and `--ask`. Scripts that parsed JSON from `ask` should add `--json`. Use `chatgpt login` in place of `login chatgpt`, and likewise for `logout` and `models`. Prefix `export`, `import`, `apply`, and `undo` with `component`. Use `key set` for the former bare `key` and `--help` for `commands`.

To update an existing installation, run these commands inside the checkout:

```sh
git fetch origin
git switch main
git pull --ff-only origin main
./install.sh
```

## Read replies aloud

Click the speaker beneath a reply to listen, pause, or resume. Desktop and web default to Kokoro on the connected agent host. The first read downloads and verifies the 132 MB English–Mandarin voice pack. Later reads use the cached model offline.

Choose **Settings → AI provider accounts → Read aloud** to change playback on this device. **Device voice** uses the operating system. For **ElevenLabs**, set `ELEVENLABS_API_KEY` in the host service environment before starting it. Optionally set `ELEVENLABS_VOICE_ID` to a voice available to that account. Selecting ElevenLabs sends the passages you play to that provider and uses its account quota. Paired clients can use this option when the host provides a key.

## Choose how to pay for the model

In desktop or web chat on the host, open **Settings → AI provider accounts** to add named logins, switch the active account, or disconnect an account. Existing credentials appear under **System default**. Paired devices can view the host’s current connections.

Use these advanced commands to manage individual connections. The same provider powers web chat, terminal chat, tool decisions and memory extraction. To keep a selection across launches, set `provider: chatgpt`, `provider: openai` or `provider: anthropic` in `~/.reflexio-agent/config.yaml`. Remove old `model` and `base_url` overrides from that file and your environment when switching providers.

| Use inside reflexio agent | One-time setup | Start chatting |
| --- | --- | --- |
| ChatGPT plan | `reflexio-agent chatgpt login` and approve plan usage in the browser | `REFLEXIO_PROVIDER=chatgpt reflexio-agent service start` |
| OpenAI API key | `REFLEXIO_PROVIDER=openai reflexio-agent key set` | `REFLEXIO_PROVIDER=openai reflexio-agent service start` |
| Claude API key | `REFLEXIO_PROVIDER=anthropic reflexio-agent key set` | `REFLEXIO_PROVIDER=anthropic reflexio-agent service start` |

Replace `service start` with `chat` for terminal chat. ChatGPT sign-in requires a working OS keychain and a plan and workspace that grant the app inference access. Run `reflexio-agent chatgpt models` to list available model IDs, then set `REFLEXIO_MODEL` to an ID from that list. Use `reflexio-agent chatgpt logout` to disconnect. The ChatGPT provider uses the subscription grant exclusively. The plan endpoint does not accept a per-request output-token limit. The request-count budget still applies. [Plan endpoint limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) [OpenAI local app sign-in](https://developers.openai.com/siwc/token-sharing-open-source)

Claude subscription login inside reflexio agent is unavailable. Anthropic reserves subscription OAuth for its own applications and directs third-party chat applications to use API credentials. [Anthropic authentication and credential use](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use)

## Desktop app

Start the service on the machine where you want the agent to work:

```sh
reflexio-agent service start
```

Then open `reflexio-agent desktop` in another terminal. The desktop client connects to the local service automatically. If it cannot find a live local service, **Connect to an agent** lets you find nearby agents or enter the host address and six-digit pairing code. Click the computer icon beside the chat title to see the host and connection status, then choose **Switch agent** to connect elsewhere. The host owns conversations, tools and ongoing tasks. Closing the desktop client leaves the service running. Press Ctrl+C in the service terminal to stop it. Use `reflexio-agent service start --demo` to try offline chat.

On macOS and Linux, the desktop client downloads and verifies Electron on first launch. On Linux it can also open in the system browser.

### Open the same agent on a phone or another laptop

Connect both devices to the same trusted Wi-Fi. On the host laptop, run:

```sh
reflexio-agent service start
```

Both addresses open the same agent. Use **Open on this computer** in a browser on the host laptop. On your phone or another laptop, open the **Same network** URL and enter the six digits shown beside **Pair code**. In the desktop app, open the **Agent URL** dropdown to see agents on the local network. Select one or enter its address manually if multicast is unavailable. If several links appear, choose the one matching the host’s Wi-Fi IPv4 address. Both devices can open the same conversations from Recents. If sharing is unavailable, the service continues locally. Use `--lan` to require network sharing at startup. Keep the host awake and the app running. Stopping the service ends sharing and the next launch generates a new code.

Pairing grants access to your conversations, agent tools, and the usage bar for configured providers. Each provider icon shows its reported quota usage and time until reset. The bar prioritizes the weekly or secondary window, then the highest reported utilization. For ChatGPT, the host also checks the signed-in Codex CLI for a matching account’s plan quota. Sign in to Codex on the host with the same ChatGPT account and workspace to use this source. A signed-in host Codex CLI shares its quota meter automatically with the desktop and paired browsers. Use **Settings → AI provider accounts → Show provider usage bar** to show or hide the footer on this device. The bar shows “Quota unavailable” when there is no verified reading. Click the strip to see all providers, then select one for its quota windows, locally recorded requests, and latest token count. ChatGPT’s account usage link is in its detail panel. Manual refresh also checks the selected ChatGPT account via its model catalog and uses any quota headers it returns. This sends no inference request. ChatGPT may expose plan-wide usage only in its account settings. Local desktop and terminal sessions require no pairing code. For local web chat, open the printed link with its eight-character launch code. The code changes when the service restarts. LAN chat uses unencrypted HTTP, so use it only on a trusted private network. Manage provider credentials and use microphone dictation on the host. If the link will not open, allow incoming connections in the host firewall and check whether guest Wi-Fi isolates devices. Launch with `--local-only` for laptop-only access.

### Model, effort and dictation

In desktop or web chat, choose a model for the active connection beside the message box. For models with adjustable reasoning, the picker shows the level beside the model name. It starts at **Medium**. Choose **Low**, **High**, or **Let the model choose** in the picker. These choices apply to subsequent sends in the open composer. For a custom OpenAI-compatible endpoint, enter its model ID.

Click the microphone icon, allow microphone access, and speak. The voice bar shows the microphone level. Choose **Stop and transcribe** to review the text, or **Cancel dictation** to keep your original draft. reflexio agent adds the transcript to the draft for editing before you send. Recordings stop automatically after two minutes. Transcription runs locally with Whisper. First use downloads the multilingual speech model and caches it for offline use.

## Personal settings

The data directory defaults to `~/.reflexio-agent/`. Override it with the process variable `REFLEXIO_HOME`. Put preferences in `config.yaml` there. For example:

```yaml
model: gpt-4o-mini
base_url: https://api.openai.com/v1
calls: 12
browser_origins:
  - https://example.org
```

Copy the repository's `.env.example` to the data directory as `.env` for nonsecret overrides. Process variables take precedence. Keep provider credentials in the keychain. OTLP export is off by default. To enable it, set `REFLEXIO_OTLP_ENDPOINT` to an OTLP/HTTP traces endpoint. Local history works independently of the exporter.

## Working with the agent

For coding, start Docker. The first coding task downloads the sandbox image automatically. Ask the agent to write a program and run its tests. Files persist in `workspaces/<session-id>/` inside the data directory. Copy the files you want to work on into that workspace. Each shell command runs in an unprivileged, network-disabled container with one CPU and 256 MiB of memory. The task workspace runs in bounded tmpfs. Up to 8 MiB of regular files and 512 entries are persisted after execution. Linux with Docker is the tested configuration.

During chat the agent can build a parameterized shell tool or read-only JSON API connector, run it for the current question, and reuse it in later conversations. Successful definitions are stored in `~/.reflexio/tools/<name>.json` (or `$REFLEXIO_HOME/tools` for an isolated agent). Input values are supplied per call. Shell tools run inside the task sandbox. Connectors support Open-Meteo place search and weather without setup, plus JSON GET endpoints on configured HTTPS browser origins. Each invocation checks current access. Remove a generated definition to forget the tool.

For browser tasks, configure the permitted HTTP(S) origins, including required resource origins. Ask the agent to open a page, fill a field, scroll or click. The ephemeral browser returns an accessibility snapshot and screenshot after each action. In desktop and web chat, paste one file into the composer, drop it onto the conversation, or use **Attach**. Review the attachment, optionally add a message, then send. In terminal chat, drop a local file and look for **Attached**. If your terminal inserts a path as plain text, press Enter on the path alone to stage it. You can also use `/attach PATH`. Add an optional message and press Enter to send. Use `/detach` to remove it. Desktop and web chat accept PNG, JPEG and WebP images up to 20 MB and automatically resize larger files of up to 32 megapixels to fit the 1 MB sending limit. Terminal chat accepts images up to 1 MB. All three accept UTF-8 text files up to 16 KB. Stop or Ctrl-C requests cancellation at the next execution boundary.

Both interfaces accept the following commands:

| Command | Purpose |
| --- | --- |
| `/show memory/NAME`, `/undo memory/NAME` | Read the active note or reverse its latest recorded change |
| `/library` | List installed personal components |
| `/candidates`, `/show ID` | Inspect proposed changes and their evidence |
| `/apply ID`, `/undo ID` | Install a change or restore the preceding content |
| `/extract` | Look for preferences and reusable procedures in the current conversation on demand |
| `/tune` | Propose consolidation using the current conversation and installed learning content |

Type `/` in desktop or web chat to browse commands and installed skills. Hover over a row or move through the menu with the arrow keys to see its description. Invoke an installed skill with `/skill-name` followed by an optional request. If its name matches a built-in command, the menu offers `/skill:name`. Type more to filter, then use the arrow keys and Enter to select.

Desktop, web and interactive terminal chat queue automatic extraction after a successful reply when request budget remains. You can send another message while the worker processes the previous turn. Jobs run in order within each process and drain on graceful shutdown. An abrupt process exit can interrupt pending work. Use `/extract` to process the conversation explicitly. One-shot `ask` waits for extraction before exiting. Automatic extraction failures are recorded in the session journal and service log. It saves extracted memories directly to `~/.reflexio-agent/memory/<name>.md`. Before replacing or removing a note, extraction keeps its previous Markdown in `history/memory/<name>/`. To restore a version, copy it back to the note. For example, `/show memory/food-preferences` displays the active Markdown and `/undo memory/food-preferences` reverses the last recorded write, including creation or deletion. Undo checks for later edits. Search ranks names and full bodies of memory notes and skills using SQLite FTS5 and BM25. Extracted skills are staged for review. Skills can link to local text resources. User edits, installs and rollbacks are visible to subsequent runs. Sessions record the versions of active entries. Avoid storing sensitive task inputs in notes. The local journal and screenshot files contain private task data.

To exchange a named component with RSI Labs, export its entry, evaluate a candidate in Labs, then import a bundle with the same contract, its new SHA-256 digest and optional evidence. Import stages a candidate for inspection. The user applies it. This MVP supports exchanging individual entries; copy optional skill assets separately.

```sh
reflexio-agent component export skills weekly-review > weekly-review.json
reflexio-agent component import evaluated-weekly-review.json
reflexio-agent component apply CANDIDATE-UUID
```

Desktop and web chat can display visual answers composed directly by the model. Try “Compare three study schedules for a four-hour afternoon, and show the time breakdown visually.” Replies can combine Markdown with styled HTML sections, tables, disclosure panels and labeled bars. Terminal clients display the text of these layouts.

## Personal instructions

Reflexio works with its built-in prompt on a fresh install. To add standing instructions,
edit `~/.reflexio-agent/AGENTS.md` or run `reflexio-agent setup --instructions` to create
a starter. With `REFLEXIO_HOME` set, use that directory instead. The starter command
preserves an existing file. Use a regular UTF-8 file up to 16 KiB.

For example, write “Ask before booking a restaurant.” The host reads the file at the
start of each chat turn, including resumed conversations, and shares that snapshot with
delegated agents and workflow steps. Edits take effect on the next turn across desktop,
web and terminal. Personal instructions are sent to your configured chat model. Memory
extraction and tuning use their own prompts.

Automatic chat titles use a short excerpt of the exchange and a separate lightweight model: GPT-6 Luna at low effort for both the OpenAI API and ChatGPT sign-in, or Claude Haiku 5.5 on Anthropic. Naming uses the remaining request budget after reserving a call for extraction. Custom OpenAI-compatible endpoints can set `title_model` in config.yaml to a low-cost model they serve. Without one, or when naming is unavailable, the sidebar uses a local excerpt. Renaming a chat keeps your chosen title in the sidebar and chat header.

## Development

See [the design and implementation plan](docs/design.md). Use Node.js 24, uv, and a running Docker daemon. Install the locked development dependencies and browsers from the repository root. The Python and Node Playwright packages can require different Chromium builds.

```sh
uv sync --locked
npm ci
uv run playwright install chromium
npx playwright install chromium
docker pull python:3.12-slim
```

Run the same quality checks as the pull request workflow.

```sh
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
uv run pytest -q -rs --cov=reflexio_agent
npm run check
npm run coverage
```

| Scope | Python | JavaScript and TypeScript |
| --- | --- | --- |
| Unit | `uv run pytest -m unit` | `npm run test:unit` |
| Integration | `uv run pytest -m integration` | `npm run test:integration` |
| End to end | `uv run pytest -m e2e` | `npm run test:e2e` |
| Agent behavior | `uv run pytest -m evaluation` | |

Tag new pytest cases with one test tier. Add the `evaluation` marker to offline behavioral scenarios such as profile personalization, tool selection, and nested-agent budgets. Evaluations also run in the full suite and use no provider credentials.

ESLint checks browser scripts (including inline HTML), Electron entry points, and test code. TypeScript uses strict type checking. Vitest exercises UI components and their interactions. Playwright drives the shared chat UI against a temporary offline agent.

The Python gate uses pytest-cov and coverage.py to measure statements and branches across the entire agent package, including service subprocesses. The minimum combined score is 91%. Use `uv run coverage html` to inspect the latest Python run.

The JavaScript gate uses Node 24 and Istanbul. It runs the browser suite against a temporary instrumented copy of the application and exercises the Electron entry point with a simulated Electron API. Mark new Playwright tests that exercise the application UI with `pytest.mark.browser` so they contribute to this report. It measures standalone and inline scripts under `src/` and `desktop/`, including files with zero hits. JavaScript and executable TypeScript each require at least 91% statements and 91% lines. The report is written to `coverage-js/coverage-final.json`.
