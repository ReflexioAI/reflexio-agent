# Reflexio Agent

A local personal agent with graphical chat and an interactive terminal. Both interfaces can resume the same conversation, use browser and coding tools, and propose reusable skills, profile memories, workflows, tools and subagents.

## Start

Install Python 3.12+ and uv. From this checkout:

```sh
uv sync --locked
uv run reflexio web --demo
```

Open the private launch URL printed by the server. Send a message, then start the terminal in a second shell:

```sh
uv run reflexio terminal --demo
```

Use `/sessions` and `/resume SESSION-UUID` to continue the conversation. Demo mode uses a deterministic reply fixture. It exercises the interface and session storage. For a live streaming model, configure an OpenAI-compatible chat completions endpoint that supports JSON responses. Use a vision-capable model for browser screenshots.

```sh
uv run reflexio key set
uv run reflexio web
uv run reflexio terminal
```

The graphical client also has a Provider key settings dialog. The key command prompts without echoing and stores credentials under the endpoint URL in the OS keychain. Use `reflexio key status` or `reflexio key delete` to manage the entry. On a host without a usable credential store, use `web --session-key` or `terminal --session-key` for a process-only key. Credential setup on this version is local to the machine running the engine.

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

For coding, start Docker and run `docker pull python:3.12-slim`. Ask the agent to write a program and run its tests. Files persist in `workspaces/<session-id>/` inside the data directory. Copy the files you want to work on into that workspace. Each shell command runs in an unprivileged, network-disabled container with one CPU and 256 MiB of memory. The task workspace runs in bounded tmpfs. Up to 8 MiB of regular files and 512 entries are persisted after execution. Linux with Docker is the tested configuration.

For browser tasks, install Chromium with `uv run playwright install chromium` and configure the permitted HTTP(S) origins, including required resource origins. Ask the agent to open a page, fill a field, scroll or click. The ephemeral browser returns an accessibility snapshot and screenshot after each action. The graphical UI displays screenshots and accepts text and PNG attachments. Stop or Ctrl-C requests cancellation at the next execution boundary.

Both interfaces accept the following commands:

| Command | Purpose |
| --- | --- |
| `/library` | List installed personal components |
| `/candidates`, `/show ID` | Inspect proposed changes and their evidence |
| `/apply ID`, `/undo ID` | Install a change or restore the preceding content |
| `/tune` | Propose consolidation using the current conversation and installed learning content |

The online extractor runs after a successful live reply if request budget remains. It can propose profile Markdown or a standard Agent Skills directory entry. Skills can link to local text resources. User edits, installs and rollbacks are visible to subsequent runs. Sessions record the versions of active entries. Avoid storing sensitive task inputs in notes. The local journal and screenshot files contain private task data.

To exchange a named component with RSI Labs, export its entry, evaluate a candidate in Labs, then import a bundle with the same contract, its new SHA-256 digest and optional evidence. Import stages a candidate for inspection. The user applies it. This MVP supports exchanging individual entries; copy optional skill assets separately.

```sh
uv run reflexio export skills weekly-review > weekly-review.json
uv run reflexio import evaluated-weekly-review.json
uv run reflexio apply CANDIDATE-UUID
```

## Development

See [the design and implementation plan](docs/design.md). Verification requires Docker, the sandbox image and Playwright Chromium.

```sh
uv run ruff check .
uv run ruff format --check .
uv run pyright --threads 4
nice -n 10 uv run pytest -q -rs
```
